import React, {
  createContext,
  useContext,
  useState,
  useEffect,
  useCallback,
  useRef,
  ReactNode,
} from "react";
import { Platform } from "react-native";
import Constants from "expo-constants";
import { authApi, notificationsApi, ApiError } from "../services/api";
import { mfaTokenFromError } from "../services/apiErrors";
import { tokenStorage, userStorage } from "../utils/storage";
import {
  initializeNotifications,
  getPushToken,
} from "../services/notifications";
import { analytics } from "../services/analytics";
import {
  OAUTH_PROVIDER_LABELS,
  runOAuthSession,
  type OAuthProvider,
} from "../services/oauth";
import {
  GOOGLE_CLIENT_ID,
  GOOGLE_IOS_CLIENT_ID,
  GOOGLE_ANDROID_CLIENT_ID,
} from "../constants/config";
import type { User } from "../types";

// Check if we're running in Expo Go (native modules not available)
const isExpoGo = Constants.appOwnership === "expo";

// Conditionally import Google Sign-In (only works in development builds, not Expo Go)
let GoogleSignin: any = null;
let statusCodes: any = {};
let isSuccessResponse: any = () => false;

if (!isExpoGo) {
  try {
    const googleSignIn = require("@react-native-google-signin/google-signin");
    GoogleSignin = googleSignIn.GoogleSignin;
    statusCodes = googleSignIn.statusCodes;
    isSuccessResponse = googleSignIn.isSuccessResponse;

    // Configure Google Sign-In on app start
    GoogleSignin.configure({
      webClientId: GOOGLE_CLIENT_ID,
      iosClientId: Platform.OS === "ios" ? GOOGLE_IOS_CLIENT_ID : undefined,
      offlineAccess: true,
      scopes: ["profile", "email"],
    });
  } catch (e) {
    // Google Sign-In not available (running in Expo Go)
  }
}

interface AuthContextType {
  user: User | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  error: string | null;
  pendingVerificationEmail: string | null; // Email awaiting verification
  /**
   * Double authentification : jeton de la 1re étape en attente du code.
   * Non null → l'écran de connexion affiche la saisie du code.
   */
  pendingMfaToken: string | null;
  completeTwoFactor: (code: string) => Promise<void>;
  cancelTwoFactor: () => void;
  login: (email: string, password: string) => Promise<void>;
  loginWithGoogle: () => Promise<void>;
  loginWithGoogleToken: (accessToken: string) => Promise<void>;
  loginWithApple: (payload: {
    identityToken: string;
    email?: string | null;
    fullName?: string | null;
  }) => Promise<void>;
  /**
   * Google / Facebook via le flux OAuth du serveur (navigateur sécurisé + PKCE).
   * Retourne false si l'utilisateur ferme la fenêtre, lève une erreur sinon.
   */
  loginWithOAuth: (provider: OAuthProvider) => Promise<boolean>;
  register: (
    username: string,
    email: string,
    password: string,
  ) => Promise<{ requiresVerification: boolean }>;
  verifyEmail: (email: string, code: string) => Promise<void>;
  logout: () => Promise<void>;
  /**
   * Local cleanup uniquement (clear tokens + user state). N'appelle PAS
   * `/api/auth/logout` côté serveur — utilisé quand le serveur a déjà
   * invalidé la session (401 sur /me au resume, refresh expiré, etc.).
   * La redirection vers /(auth) se fait automatiquement via RootNavigator.
   */
  forceLogout: () => Promise<void>;
  forgotPassword: (email: string) => Promise<void>;
  refreshUser: (force?: boolean) => Promise<void>;
  clearError: () => void;
  clearPendingVerification: () => void;
  resendVerificationCode: (email: string) => Promise<void>;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export const AuthProvider: React.FC<{ children: ReactNode }> = ({
  children,
}) => {
  const [user, setUser] = useState<User | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [pendingVerificationEmail, setPendingVerificationEmail] = useState<
    string | null
  >(null);
  const [pendingMfaToken, setPendingMfaToken] = useState<string | null>(null);
  const pushTokenRef = useRef<string | null>(null);

  const isAuthenticated = user !== null;

  // Register push token with backend (non-blocking)
  const registerPushToken = useCallback(async () => {
    // Push tokens not supported in Expo Go (SDK 53+)
    if (isExpoGo) return;
    try {
      const { permissionGranted, pushToken } = await initializeNotifications();
      if (permissionGranted && pushToken) {
        pushTokenRef.current = pushToken;
        await notificationsApi.registerPushToken(pushToken, Platform.OS);
        if (__DEV__) {
          console.log(
            "[Auth] Push token registered:",
            pushToken.slice(0, 30) + "...",
          );
        }
      }
    } catch (err) {
      if (__DEV__) {
        console.warn("[Auth] Push token registration failed:", err);
      }
    }
  }, []);

  // Exchange Google token with backend (also exposed as loginWithGoogleToken)
  const loginWithGoogleToken = useCallback(
    async (googleAccessToken: string) => {
      setIsLoading(true);
      setError(null);

      try {
        const response = await authApi.googleTokenLogin(googleAccessToken);
        setUser(response.user);
        await userStorage.setUser(response.user);
        // Analytics: identify user + track google login
        analytics.identify(String(response.user.id), response.user.plan);
        analytics.track("login", { method: "google" });
        // Register push token (non-blocking)
        registerPushToken();
      } catch (err) {
        const mfaToken = mfaTokenFromError(err);
        if (mfaToken) {
          setPendingMfaToken(mfaToken);
          return;
        }
        if (__DEV__) {
          console.error("Google token exchange failed:", err);
        }
        if (err instanceof ApiError && err.status === 404) {
          setError(
            "Connexion Google non disponible. Utilisez email/mot de passe.",
          );
        } else {
          setError(
            err instanceof ApiError
              ? err.message
              : "Échec de la connexion Google",
          );
        }
      } finally {
        setIsLoading(false);
      }
    },
    [registerPushToken],
  );

  // Sign in with Apple (iOS only — appele depuis (auth)/login.tsx avec les
  // claims retournes par expo-apple-authentication). Le caller doit passer
  // email + fullName sur le PREMIER sign-in (Apple ne les renvoie pas apres).
  const loginWithApple = useCallback(
    async (payload: {
      identityToken: string;
      email?: string | null;
      fullName?: string | null;
    }) => {
      setIsLoading(true);
      setError(null);

      try {
        const response = await authApi.appleTokenLogin(payload);
        setUser(response.user);
        await userStorage.setUser(response.user);
        analytics.identify(String(response.user.id), response.user.plan);
        analytics.track("login", { method: "apple" });
        registerPushToken();
      } catch (err) {
        const mfaToken = mfaTokenFromError(err);
        if (mfaToken) {
          setPendingMfaToken(mfaToken);
          return;
        }
        if (__DEV__) {
          console.error("Apple token exchange failed:", err);
        }
        setError(
          err instanceof ApiError
            ? err.message
            : "Échec de la connexion Apple",
        );
        throw err;
      } finally {
        setIsLoading(false);
      }
    },
    [registerPushToken],
  );

  // Google / Facebook — navigateur d'authentification puis échange du login
  // code. Le chargement global ne démarre qu'au retour du navigateur.
  const loginWithOAuth = useCallback(
    async (provider: OAuthProvider): Promise<boolean> => {
      setError(null);
      let session: Awaited<ReturnType<typeof runOAuthSession>>;
      try {
        session = await runOAuthSession(provider);
      } catch (err) {
        setError(
          err instanceof Error
            ? err.message
            : `Échec de la connexion ${OAUTH_PROVIDER_LABELS[provider]}`,
        );
        throw err;
      }
      if (!session) return false;

      setIsLoading(true);
      try {
        const response = await authApi.oauthExchange(
          session.loginCode,
          session.codeVerifier,
        );
        setUser(response.user);
        await userStorage.setUser(response.user);
        analytics.identify(String(response.user.id), response.user.plan);
        analytics.track("login", { method: provider });
        registerPushToken();
        return true;
      } catch (err) {
        // Compte avec double authentification : étape 2 (code) sur l'écran de connexion
        const mfaToken = mfaTokenFromError(err);
        if (mfaToken) {
          setPendingMfaToken(mfaToken);
          return true;
        }
        if (__DEV__) {
          console.error(`${provider} login code exchange failed:`, err);
        }
        setError(
          err instanceof ApiError
            ? err.message
            : `Échec de la connexion ${OAUTH_PROVIDER_LABELS[provider]}`,
        );
        throw err;
      } finally {
        setIsLoading(false);
      }
    },
    [registerPushToken],
  );

  // Initialize auth state - restore session from stored tokens
  useEffect(() => {
    let cancelled = false;
    let timeoutId: ReturnType<typeof setTimeout>;

    const init = async () => {
      try {
        const hasTokens = await tokenStorage.hasTokens();

        if (cancelled) return;

        if (!hasTokens) {
          setIsLoading(false);
          return;
        }

        const userData = await authApi.getMe();

        if (!cancelled) {
          setUser(userData);
          await userStorage.setUser(userData).catch(() => {});
          // Analytics: re-identify on session restore
          analytics.identify(String(userData.id), userData.plan);
          // Register push token on session restore (non-blocking)
          registerPushToken();
        }
      } catch (error) {
        if (__DEV__) {
          console.warn("[Auth] Init error:", error);
        }
        if (!cancelled) {
          // Only clear tokens on explicit 401 (server confirmed tokens are invalid)
          // Network errors, timeouts, etc. should NOT log the user out
          const isAuthError = error instanceof ApiError && error.status === 401;
          if (isAuthError) {
            await tokenStorage.clearTokens().catch(() => {});
            await userStorage.clearUser().catch(() => {});
          }
        }
      } finally {
        if (!cancelled) {
          clearTimeout(timeoutId);
          setIsLoading(false);
        }
      }
    };

    // Safety timeout: ensure loading ends after 15 seconds max
    timeoutId = setTimeout(() => {
      if (!cancelled) {
        if (__DEV__) {
          console.warn("[Auth] Init timeout (15s) - forcing loading complete");
        }
        cancelled = true;
        setIsLoading(false);
      }
    }, 15000);

    init().catch((error) => {
      if (__DEV__) {
        console.error("[Auth] Init fatal error:", error);
      }
      if (!cancelled) {
        setIsLoading(false);
      }
    });

    return () => {
      cancelled = true; // Prevent stale async ops from clearing tokens (StrictMode safe)
      clearTimeout(timeoutId);
    };
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    setIsLoading(true);
    setError(null);
    setPendingVerificationEmail(null);
    try {
      const response = await authApi.login(email, password);

      // Validate response before setting user
      if (!response.user) {
        if (__DEV__) {
          console.error("[Auth] Login response missing user object");
        }
        throw new Error("Réponse serveur invalide: utilisateur manquant");
      }

      setUser(response.user);

      // Save user to storage (non-blocking, errors logged but not thrown)
      try {
        await userStorage.setUser(response.user);
      } catch (storageError) {
        if (__DEV__) {
          console.warn("[Auth] Failed to save user to storage:", storageError);
        }
        // Continue anyway - user is already in state
      }

      // Analytics: identify user + track login
      analytics.identify(String(response.user.id), response.user.plan);
      analytics.track("login", { method: "email" });

      // Register push token (non-blocking)
      registerPushToken();
    } catch (err) {
      // Compte avec double authentification : étape 2 (code), pas une erreur
      const mfaToken = mfaTokenFromError(err);
      if (mfaToken) {
        setPendingMfaToken(mfaToken);
        return;
      }
      if (__DEV__) {
        console.error("[Auth] Login failed:", err);
      }
      // Check for email verification required error
      if (err instanceof ApiError && err.isEmailNotVerified) {
        setPendingVerificationEmail(email);
        setError(
          "Votre email n'est pas encore vérifié. Veuillez vérifier votre boîte mail.",
        );
        throw err;
      }
      const message =
        err instanceof ApiError ? err.message : "Échec de la connexion";
      setError(message);
      throw err;
    } finally {
      setIsLoading(false);
    }
  }, []);

  // 2e étape de connexion (double authentification). Lève l'ApiError en cas
  // de code faux / expiré : l'écran l'affiche et laisse ressaisir.
  const completeTwoFactor = useCallback(
    async (code: string) => {
      if (!pendingMfaToken) {
        throw new Error("Aucune vérification en cours. Reconnectez-vous.");
      }
      try {
        const response = await authApi.verifyTwoFactor(pendingMfaToken, code);
        setPendingMfaToken(null);
        setUser(response.user);
        try {
          await userStorage.setUser(response.user);
        } catch (storageError) {
          if (__DEV__) {
            console.warn("[Auth] Failed to save user to storage:", storageError);
          }
        }
        analytics.identify(String(response.user.id), response.user.plan);
        analytics.track("login", { method: "two_factor" });
        registerPushToken();
      } catch (err) {
        // Vérification expirée : retour au formulaire de connexion
        if (err instanceof ApiError && err.code === "mfa_expired") {
          setPendingMfaToken(null);
        }
        throw err;
      }
    },
    [pendingMfaToken, registerPushToken],
  );

  const cancelTwoFactor = useCallback(() => {
    setPendingMfaToken(null);
  }, []);

  const loginWithGoogle = useCallback(async () => {
    setError(null);
    setIsLoading(true);

    // Check if Google Sign-In is available (not in Expo Go)
    if (!GoogleSignin || isExpoGo) {
      setError(
        "Connexion Google non disponible dans Expo Go. Utilisez un build de développement ou connectez-vous avec email/mot de passe.",
      );
      setIsLoading(false);
      return;
    }

    try {
      // Check if device has Play Services (Android) or is configured properly
      await GoogleSignin.hasPlayServices({
        showPlayServicesUpdateDialog: true,
      });

      // Sign in with Google
      const response = await GoogleSignin.signIn();

      if (isSuccessResponse(response)) {
        // Backend expects id_token (signed Google JWT), not access_token
        let idToken: string | undefined =
          response?.data?.idToken ?? (response as any)?.idToken;

        if (!idToken) {
          try {
            const tokens = await GoogleSignin.getTokens();
            idToken = tokens?.idToken;
          } catch (e) {
            if (__DEV__) console.error("getTokens() failed:", e);
          }
        }

        if (idToken) {
          await loginWithGoogleToken(idToken);
        } else {
          throw new Error("Impossible de récupérer l'id_token Google.");
        }
      } else {
        // User cancelled
        setIsLoading(false);
      }
    } catch (err: any) {
      if (__DEV__) {
        console.error("Google login error:", err);
      }

      if (err.code === statusCodes.SIGN_IN_CANCELLED) {
        // User cancelled - don't show error
        setIsLoading(false);
      } else if (err.code === statusCodes.IN_PROGRESS) {
        setError("Connexion Google déjà en cours...");
        setIsLoading(false);
      } else if (err.code === statusCodes.PLAY_SERVICES_NOT_AVAILABLE) {
        setError(
          "Google Play Services non disponible. Mettez à jour votre appareil.",
        );
        setIsLoading(false);
      } else {
        setError("Impossible de se connecter avec Google. Veuillez réessayer.");
        setIsLoading(false);
      }
    }
  }, [loginWithGoogleToken]);

  const register = useCallback(
    async (username: string, email: string, password: string) => {
      setIsLoading(true);
      setError(null);
      try {
        await authApi.register(username, email, password);
        return { requiresVerification: true };
      } catch (err) {
        const message =
          err instanceof ApiError ? err.message : "Échec de l'inscription";
        setError(message);
        throw err;
      } finally {
        setIsLoading(false);
      }
    },
    [],
  );

  const verifyEmail = useCallback(async (email: string, code: string) => {
    setIsLoading(true);
    setError(null);
    try {
      const response = await authApi.verifyEmail(email, code);
      setUser(response.user);
      await userStorage.setUser(response.user);
    } catch (err) {
      const message =
        err instanceof ApiError ? err.message : "Échec de la vérification";
      setError(message);
      throw err;
    } finally {
      setIsLoading(false);
    }
  }, []);

  const logout = useCallback(async () => {
    setIsLoading(true);
    // Unregister push token before logging out
    if (pushTokenRef.current) {
      try {
        await notificationsApi.unregisterPushToken(
          pushTokenRef.current,
          Platform.OS,
        );
      } catch {
        // Ignore — best effort cleanup
      }
      pushTokenRef.current = null;
    }
    try {
      await authApi.logout();
    } catch {
      // Server logout may fail (expired token, network), continue with local cleanup
    }
    try {
      setUser(null);
      await tokenStorage.clearTokens();
      await userStorage.clearUser();

      // Analytics: track logout + reset identity
      analytics.track("logout");
      analytics.reset();
    } catch (cleanupError) {
      if (__DEV__) {
        console.warn("[Auth] Logout cleanup error:", cleanupError);
      }
      // Ensure user is still cleared even if storage fails
      setUser(null);
    } finally {
      setIsLoading(false);
    }
  }, []);

  // Force logout local-only — utilisé par useAuthResumeHandler quand /me
  // renvoie 401 au resume. Skip l'appel `/api/auth/logout` (le serveur a
  // déjà invalidé) et nettoie tokens + state. La redirection vers /(auth)
  // est gérée par RootNavigator via le `useEffect` segments-based.
  const forceLogout = useCallback(async () => {
    pushTokenRef.current = null;
    try {
      setUser(null);
      await tokenStorage.clearTokens();
      await userStorage.clearUser();
      analytics.track("logout");
      analytics.reset();
    } catch (cleanupError) {
      if (__DEV__) {
        console.warn("[Auth] Force logout cleanup error:", cleanupError);
      }
      setUser(null);
    }
  }, []);

  const forgotPassword = useCallback(async (email: string) => {
    setIsLoading(true);
    setError(null);
    try {
      await authApi.forgotPassword(email);
    } catch (err) {
      const message =
        err instanceof ApiError ? err.message : "Échec de la réinitialisation";
      setError(message);
      throw err;
    } finally {
      setIsLoading(false);
    }
  }, []);

  const refreshUser = useCallback(
    async (force = false) => {
      if (!isAuthenticated && !force) return;
      try {
        const userData = await authApi.getMe();
        setUser(userData);
        await userStorage.setUser(userData);
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          setUser(null);
          await tokenStorage.clearTokens();
          await userStorage.clearUser();
        }
      }
    },
    [isAuthenticated],
  );

  const clearError = useCallback(() => setError(null), []);

  const clearPendingVerification = useCallback(() => {
    setPendingVerificationEmail(null);
  }, []);

  const resendVerificationCode = useCallback(async (email: string) => {
    setIsLoading(true);
    setError(null);
    try {
      await authApi.resendVerification(email);
    } catch (err) {
      const message = err instanceof ApiError ? err.message : "Échec du renvoi";
      setError(message);
      throw err;
    } finally {
      setIsLoading(false);
    }
  }, []);

  return (
    <AuthContext.Provider
      value={{
        user,
        isAuthenticated,
        isLoading,
        error,
        pendingVerificationEmail,
        pendingMfaToken,
        completeTwoFactor,
        cancelTwoFactor,
        login,
        loginWithGoogle,
        loginWithGoogleToken,
        loginWithApple,
        loginWithOAuth,
        register,
        verifyEmail,
        logout,
        forceLogout,
        forgotPassword,
        refreshUser,
        clearError,
        clearPendingVerification,
        resendVerificationCode,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = (): AuthContextType => {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used within AuthProvider");
  return context;
};

export default AuthContext;
