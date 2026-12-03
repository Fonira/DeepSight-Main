/**
 * DEEP SIGHT v8.0 — Premium Login Page
 * Minimalist split-screen auth with gradient mesh background
 */

import React, { useState, useEffect } from "react";
import {
  Link,
  useNavigate,
  useLocation,
  useSearchParams,
} from "react-router-dom";
import { motion, AnimatePresence } from "framer-motion";
import { useAuth } from "../hooks/useAuth";
import { useAnalytics } from "../hooks/useAnalytics";
import { useTranslation } from "../hooks/useTranslation";
import { SEO } from "../components/SEO";
import DoodleBackground from "../components/DoodleBackground";
import { applyStaySignedIn, authApi, getMfaToken } from "../services/api";
import { TwoFactorChallenge } from "../components/auth/TwoFactorChallenge";

import {
  Mail,
  Lock,
  AlertCircle,
  Eye,
  EyeOff,
  ArrowLeft,
  Info,
} from "lucide-react";
import { DeepSightSpinnerMicro } from "../components/ui/DeepSightSpinner";

// === Google Icon ===
const GoogleIcon: React.FC<{ className?: string }> = ({ className }) => (
  <svg className={className} viewBox="0 0 24 24">
    <path
      fill="#4285F4"
      d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"
    />
    <path
      fill="#34A853"
      d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"
    />
    <path
      fill="#FBBC05"
      d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z"
    />
    <path
      fill="#EA4335"
      d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z"
    />
  </svg>
);

// === Apple Icon (logo officiel monochrome) ===
const AppleIcon: React.FC<{ className?: string }> = ({ className }) => (
  <svg className={className} viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
    <path d="M17.05 12.04c-.03-2.93 2.4-4.34 2.51-4.4-1.37-2-3.5-2.28-4.25-2.31-1.81-.18-3.53 1.06-4.45 1.06-.92 0-2.34-1.04-3.85-1.01-1.98.03-3.81 1.15-4.83 2.91-2.06 3.58-.53 8.87 1.48 11.78.98 1.43 2.15 3.02 3.68 2.96 1.48-.06 2.04-.96 3.83-.96 1.79 0 2.29.96 3.86.93 1.59-.03 2.6-1.45 3.57-2.88 1.13-1.66 1.59-3.27 1.62-3.35-.04-.02-3.11-1.19-3.17-4.73zM14.13 3.6c.82-.99 1.36-2.37 1.21-3.74-1.17.05-2.59.78-3.43 1.77-.75.87-1.41 2.27-1.23 3.62 1.31.1 2.63-.66 3.45-1.65z" />
  </svg>
);

// === Facebook Icon ===
const FacebookIcon: React.FC<{ className?: string }> = ({ className }) => (
  <svg className={className} viewBox="0 0 24 24" aria-hidden="true">
    <path
      fill="#1877F2"
      d="M24 12.07C24 5.4 18.63 0 12 0S0 5.4 0 12.07C0 18.1 4.39 23.1 10.13 24v-8.44H7.08v-3.49h3.04V9.41c0-3.02 1.8-4.7 4.54-4.7 1.31 0 2.68.24 2.68.24v2.97h-1.5c-1.5 0-1.96.93-1.96 1.89v2.26h3.33l-.53 3.49h-2.8V24C19.61 23.1 24 18.1 24 12.07z"
    />
  </svg>
);

// === Logo ===
const Logo: React.FC = () => {
  return (
    <div className="flex items-center gap-2.5">
      <div className="relative w-10 h-10 rounded-full overflow-hidden">
        <img
          src="/deepsight-logo-cosmic.png"
          alt="Deep Sight"
          className="w-full h-full object-cover"
        />
      </div>
      <span className="font-semibold text-base tracking-tight text-text-primary">
        Deep Sight
      </span>
    </div>
  );
};

export const Login: React.FC = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const [searchParams] = useSearchParams();
  const {
    login,
    loginWithGoogle,
    loginWithApple,
    register,
    verifyEmail,
    refreshUser,
    isAuthenticated,
    isLoading: authLoading,
  } = useAuth();
  const { t, language } = useTranslation();
  const { trackSignup, trackLogin } = useAnalytics();

  const [isRegister, setIsRegister] = useState(false);
  const [showVerification, setShowVerification] = useState(false);
  const [verificationEmail, setVerificationEmail] = useState("");
  const [verificationCode, setVerificationCode] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  // Double authentification : jeton de la 1re étape (mot de passe, ou retour
  // Google/Facebook via ?mfa_token=) en attente du code.
  const [mfaToken, setMfaToken] = useState<string | null>(null);
  // Mode privé : inscription fermée (null = inconnu, formulaire laissé actif).
  const [registrationOpen, setRegistrationOpen] = useState<boolean | null>(
    null,
  );
  // Auth V2 Step 3 — Toggle "Rester connecté" au login. Coché par défaut
  // (30j refresh sliding côté backend). Si décoché → hard cap 24h côté
  // client appliqué via applyStaySignedIn(false) → localStorage
  // `auth_session_expiry`. Le hook useAuth force logout dès la deadline.
  const [staySignedIn, setStaySignedIn] = useState(true);

  // Boutons OAuth affichés seulement si le fournisseur est configuré au build
  // (sinon un clic renvoie sur /login?error=oauth_disabled).
  const googleOAuthEnabled = Boolean(import.meta.env.VITE_GOOGLE_CLIENT_ID);
  const appleOAuthEnabled = Boolean(import.meta.env.VITE_APPLE_CLIENT_ID);
  const facebookOAuthEnabled = Boolean(import.meta.env.VITE_FACEBOOK_APP_ID);
  const oauthAvailable =
    googleOAuthEnabled || appleOAuthEnabled || facebookOAuthEnabled;

  // Retour Google/Facebook sur un compte avec 2FA : /login?mfa_token=…
  // (paramètre retiré de l'URL et de l'historique dès sa lecture).
  const [oauthTwoFactor, setOauthTwoFactor] = useState(false);
  useEffect(() => {
    const pending = searchParams.get("mfa_token");
    if (pending) {
      setMfaToken(pending);
      setOauthTwoFactor(true);
      navigate(location.pathname, { replace: true });
    }
  }, [searchParams, navigate, location.pathname]);

  useEffect(() => {
    let cancelled = false;
    authApi
      .getAccessMode()
      .then((mode) => {
        if (!cancelled) setRegistrationOpen(mode.registration_open);
      })
      .catch(() => {
        /* inconnu : le serveur refusera l'inscription si elle est fermée */
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const registrationClosed = isRegister && registrationOpen === false;

  // Support ?tab=register from landing page CTA
  useEffect(() => {
    if (searchParams.get("tab") === "register") {
      setIsRegister(true);
    }
  }, [searchParams]);

  // OAuth error from URL
  useEffect(() => {
    const oauthError = searchParams.get("error");
    if (oauthError) {
      const errorMessages: Record<string, string> = {
        database_error:
          language === "fr"
            ? "Service temporairement indisponible."
            : "Service temporarily unavailable.",
        access_denied: language === "fr" ? "Accès refusé." : "Access denied.",
        token_exchange_failed:
          language === "fr"
            ? "Échec de l'authentification. Réessayez."
            : "Authentication failed. Please try again.",
        invalid_state:
          language === "fr"
            ? "La connexion a expiré ou a été lancée ailleurs. Réessayez depuis cette page."
            : "The sign-in expired or was started elsewhere. Please try again from this page.",
        account_exists:
          language === "fr"
            ? "Un compte DeepSight existe déjà avec cette adresse e-mail. Connectez-vous avec votre mot de passe ou avec Google."
            : "A DeepSight account already uses this email. Sign in with your password or with Google.",
        facebook_email_required:
          language === "fr"
            ? "Facebook n'a pas partagé votre adresse e-mail : autorisez l'accès à l'e-mail ou créez un compte avec votre adresse."
            : "Facebook did not share your email: allow email access or sign up with your address.",
        disposable_email:
          language === "fr"
            ? "Les adresses e-mail jetables ne sont pas acceptées."
            : "Disposable email addresses are not accepted.",
        userinfo_failed:
          language === "fr"
            ? "Impossible de récupérer vos informations."
            : "Could not retrieve your info.",
        auth_failed:
          language === "fr" ? "Échec de la connexion." : "Login failed.",
        no_code:
          language === "fr" ? "Paramètres manquants." : "Missing parameters.",
        oauth_disabled:
          language === "fr"
            ? "Cette méthode de connexion n'est pas disponible pour le moment."
            : "This sign-in method is not available right now.",
        private_mode:
          language === "fr"
            ? "DeepSight est temporairement en accès privé (maintenance)."
            : "DeepSight is temporarily private (maintenance).",
      };
      setError(
        errorMessages[oauthError] ||
          (language === "fr"
            ? "La connexion a échoué. Réessayez."
            : "Sign-in failed. Please try again."),
      );
      navigate(location.pathname, { replace: true });
    }
  }, [searchParams, language, navigate, location.pathname]);

  useEffect(() => {
    if (isAuthenticated && !authLoading) {
      const from =
        (location.state as { from?: { pathname?: string } } | null)?.from
          ?.pathname || "/dashboard";
      navigate(from, { replace: true });
    }
  }, [isAuthenticated, authLoading, navigate, location]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSuccess(null);

    if (!email || !password) {
      setError(
        language === "fr"
          ? "Veuillez remplir tous les champs"
          : "Please fill all fields",
      );
      return;
    }
    if (isRegister && password !== confirmPassword) {
      setError(
        language === "fr"
          ? "Les mots de passe ne correspondent pas"
          : "Passwords do not match",
      );
      return;
    }
    if (isRegister && password.length < 6) {
      setError(
        language === "fr" ? "Minimum 6 caractères" : "Minimum 6 characters",
      );
      return;
    }

    setLoading(true);
    try {
      if (isRegister) {
        await register(email.split("@")[0], email, password);
        // 🚀 Launch J0 — track `user_signup` côté frontend (best-effort).
        // Le backend fire `signup_completed` au verify_email pour la fiabilité.
        trackSignup("email");
        setVerificationEmail(email);
        setShowVerification(true);
        setSuccess(
          language === "fr"
            ? "Code envoyé ! Vérifiez votre email."
            : "Code sent! Check your email.",
        );
      } else {
        await login(email, password);
        // Auth V2 Step 3 — Applique le toggle "Rester connecté" APRÈS le
        // succès du login (sinon clearTokens du flow d'erreur effacerait
        // la clé qu'on vient de poser). staySignedIn=true → clear la clé,
        // staySignedIn=false → set deadline 24h dans localStorage.
        applyStaySignedIn(staySignedIn);
        // `trackLogin` ne peut pas accéder au user qui vient d'être chargé
        // dans le state useAuth — useEffect ci-dessus gère la redirection ;
        // l'identify se fait au prochain mount via trackLogin si appelé,
        // mais user state hydrate après login() return. Best-effort identify
        // via le storage `cached_user` (useAuth set localStorage).
        try {
          const cached = localStorage.getItem("cached_user");
          if (cached) {
            const parsed = JSON.parse(cached);
            const u = parsed?.user;
            if (u?.id) trackLogin(u.id, u.plan ?? "free", "email");
          }
        } catch {
          /* identify best-effort — silent fail OK */
        }
      }
    } catch (err: unknown) {
      const pending = getMfaToken(err);
      if (pending) {
        setMfaToken(pending);
        return;
      }
      const e = err as { message?: string; detail?: string } | null;
      setError(e?.message || e?.detail || t.errors.generic);
    } finally {
      setLoading(false);
    }
  };

  const handleTwoFactorVerified = async () => {
    // Même règle « Rester connecté » qu'une connexion par mot de passe ; pour
    // Google/Facebook, le choix a été posé avant la redirection.
    if (!oauthTwoFactor) applyStaySignedIn(staySignedIn);
    setMfaToken(null);
    setOauthTwoFactor(false);
    await refreshUser(true);
  };

  const handleVerifyCode = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSuccess(null);
    if (!verificationCode || verificationCode.length !== 6) {
      setError(
        language === "fr"
          ? "Code à 6 chiffres requis"
          : "6-digit code required",
      );
      return;
    }
    setLoading(true);
    try {
      await verifyEmail(verificationEmail, verificationCode);
      setSuccess(
        language === "fr"
          ? "Email vérifié ! Connectez-vous."
          : "Email verified! Sign in now.",
      );
      setShowVerification(false);
      setIsRegister(false);
      setVerificationCode("");
    } catch (err: unknown) {
      const msg = (err as { message?: string } | null)?.message;
      setError(msg || (language === "fr" ? "Code invalide" : "Invalid code"));
    } finally {
      setLoading(false);
    }
  };

  const handleGoogleLogin = async () => {
    setError(null);
    setLoading(true);
    // Auth V2 Step 3 — OAuth redirige hors-page : on persiste le choix
    // "Rester connecté" AVANT le redirect. AuthCallback ne réinitialise
    // pas cette clé, donc la deadline 24h (si décochée) survit au flow.
    applyStaySignedIn(staySignedIn);
    try {
      await loginWithGoogle();
    } catch (err: unknown) {
      const msg = (err as { message?: string } | null)?.message;
      setError(msg || t.errors.generic);
      setLoading(false);
    }
  };

  const handleFacebookLogin = () => {
    setError(null);
    setLoading(true);
    // Redirection hors-page : même règle "Rester connecté" que Google.
    applyStaySignedIn(staySignedIn);
    authApi.loginWithFacebook();
  };

  const handleAppleLogin = async () => {
    setError(null);
    setLoading(true);
    // Auth V2 Step 3 — idem Google : poser le hard cap avant redirect.
    applyStaySignedIn(staySignedIn);
    try {
      await loginWithApple();
    } catch (err: unknown) {
      const msg = (err as { message?: string } | null)?.message;
      setError(msg || t.errors.generic);
    } finally {
      setLoading(false);
    }
  };

  if (authLoading) {
    return (
      <div className="min-h-screen bg-bg-primary flex items-center justify-center">
        <motion.div
          className="w-8 h-8 border-2 border-accent-primary border-t-transparent rounded-full"
          animate={{ rotate: 360 }}
          transition={{ duration: 0.8, repeat: Infinity, ease: "linear" }}
        />
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-bg-primary flex">
      <DoodleBackground variant="default" />
      <SEO
        title="Connexion"
        description="Connectez-vous à Deep Sight pour analyser vos vidéos YouTube et TikTok avec l'IA."
        path="/login"
      />
      {/* Left Panel — Branding (desktop) */}
      <div className="hidden lg:flex lg:w-[45%] relative overflow-hidden">
        {/* Gradient mesh background */}
        <div className="absolute inset-0 bg-gradient-mesh" />
        <div
          className="absolute inset-0"
          style={{
            background: `
              radial-gradient(circle at 20% 30%, rgba(99, 102, 241, 0.15) 0%, transparent 50%),
              radial-gradient(circle at 80% 70%, rgba(139, 92, 246, 0.1) 0%, transparent 50%),
              radial-gradient(circle at 50% 50%, rgba(6, 182, 212, 0.08) 0%, transparent 60%)
            `,
          }}
        />

        <div className="relative z-10 flex flex-col justify-between p-10 w-full">
          <Logo />

          <motion.div
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.6, delay: 0.2 }}
            className="space-y-5"
          >
            <h1 className="text-display-sm font-bold tracking-tight">
              {t.landing.hero.title}{" "}
              <span className="text-gradient">
                {t.landing.hero.titleHighlight}
              </span>
            </h1>
            <p className="text-text-secondary text-body-lg leading-relaxed max-w-md">
              {t.auth.subtitle}
            </p>

            {/* Feature pills */}
            <div className="flex flex-wrap gap-2 pt-2">
              {[
                t.auth.featureAnalysis,
                t.auth.featureFactCheck,
                t.auth.featureStudyTools,
                t.auth.featureChat,
              ].map((feat) => (
                <span
                  key={feat}
                  className="px-3 py-1 rounded-full text-xs font-medium bg-bg-tertiary/60 text-text-secondary border border-border-subtle backdrop-blur-sm"
                >
                  {feat}
                </span>
              ))}
            </div>
          </motion.div>

          {/* Platform Logos — Big & Eye-catching */}
          <motion.div
            initial={{ opacity: 0, y: 15 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.6, delay: 0.5 }}
            className="space-y-4"
          >
            <p className="text-text-muted text-xs uppercase tracking-widest font-medium">
              {language === "fr"
                ? "Plateformes compatibles"
                : "Compatible platforms"}
            </p>
            <div className="flex items-center gap-5">
              <div className="group flex items-center gap-2.5 opacity-80 hover:opacity-100 transition-all duration-300 hover:scale-105">
                <img
                  src="/platforms/youtube-logo-white.png"
                  alt="YouTube"
                  className="h-7 drop-shadow-lg"
                />
              </div>
              <div className="w-px h-8 bg-white/10" />
              <div className="group flex items-center gap-2.5 opacity-80 hover:opacity-100 transition-all duration-300 hover:scale-105">
                <img
                  src="/platforms/tiktok-logo-white.png"
                  alt="TikTok"
                  className="h-7 drop-shadow-lg"
                />
              </div>
              <div className="w-px h-8 bg-white/10" />
              <a
                href="https://tournesol.app"
                target="_blank"
                rel="noreferrer"
                className="group flex items-center gap-2.5 opacity-80 hover:opacity-100 transition-all duration-300 hover:scale-105"
              >
                <img
                  src="/platforms/tournesol-logo.png"
                  alt="Tournesol"
                  className="h-7 drop-shadow-lg"
                />
              </a>
            </div>
            <div className="flex items-center gap-2 mt-3">
              <span className="text-text-muted text-[10px] uppercase tracking-wider">
                {language === "fr" ? "Propulsé par" : "Powered by"}
              </span>
              <img
                src="/platforms/mistral-logo-white.svg"
                alt="Mistral AI"
                className="h-5 opacity-70"
              />
              <span className="text-text-muted text-[10px]">&</span>
              <img
                src="/platforms/tournesol-logo.png"
                alt="Tournesol"
                className="h-5 opacity-70"
              />
            </div>
          </motion.div>

          <p className="text-text-muted text-xs">{t.footer.copyright}</p>
        </div>
      </div>

      {/* Right Panel — Auth Form */}
      <div className="flex-1 flex items-center justify-center p-6 sm:p-8 relative">
        <motion.div
          initial={{ opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.4 }}
          className="w-full max-w-[380px]"
        >
          {/* Mobile Logo */}
          <div className="lg:hidden mb-4 flex justify-center">
            <Logo />
          </div>

          {/* Logo above form */}
          <div className="flex justify-center mb-4">
            <img
              src="/deepsight-logo-cosmic.png"
              alt="Deep Sight"
              className="h-20 w-20 rounded-full object-cover mx-auto shadow-lg shadow-purple-500/30"
            />
          </div>

          {/* Platform logos under DeepSight logo */}
          <div className="flex items-center justify-center gap-4 mb-5">
            <img
              src="/platforms/youtube-icon-red.svg"
              alt="YouTube"
              className="h-7 opacity-80 hover:opacity-100 transition-opacity"
            />
            <div className="w-px h-5 bg-border-subtle" />
            <img
              src="/platforms/tiktok-note-white.png"
              alt="TikTok"
              className="h-7 opacity-80 hover:opacity-100 transition-opacity"
            />
            <div className="w-px h-5 bg-border-subtle" />
            <img
              src="/platforms/tournesol-logo.png"
              alt="Tournesol"
              className="h-6 opacity-70 hover:opacity-100 transition-opacity"
            />
            <div className="w-px h-5 bg-border-subtle" />
            <img
              src="/platforms/mistral-logo-white.svg"
              alt="Mistral AI"
              className="h-5 opacity-60 hover:opacity-90 transition-opacity"
            />
          </div>

          {/* Title */}
          <div className="text-center mb-7">
            <h2 className="text-xl font-bold tracking-tight mb-1.5">
              {isRegister ? t.auth.createAccount : t.auth.welcomeBack}
            </h2>
            <p className="text-text-tertiary text-sm">
              {isRegister
                ? language === "fr"
                  ? "Créez votre compte"
                  : "Create your account"
                : language === "fr"
                  ? "Connectez-vous"
                  : "Sign in to continue"}
            </p>
          </div>

          {/* Google + Apple OAuth — masqués tant que leur client ID n'est pas
              configuré (sinon clic → redirection « oauth_disabled »). */}
          {!showVerification && !mfaToken && oauthAvailable && (
            <>
              {googleOAuthEnabled && (
                <motion.button
                  onClick={handleGoogleLogin}
                  disabled={loading}
                  className="w-full flex items-center justify-center gap-2.5 py-2.5 px-4 rounded-md border border-border-default bg-bg-secondary text-text-primary text-sm font-medium hover:bg-bg-hover hover:border-border-strong transition-all disabled:opacity-40"
                  whileTap={{ scale: 0.98 }}
                >
                  <GoogleIcon className="w-4.5 h-4.5" />
                  {t.auth.loginWithGoogle}
                </motion.button>
              )}

              {facebookOAuthEnabled && (
                <motion.button
                  onClick={handleFacebookLogin}
                  disabled={loading}
                  className={`${googleOAuthEnabled ? "mt-2.5 " : ""}w-full flex items-center justify-center gap-2.5 py-2.5 px-4 rounded-md border border-border-default bg-bg-secondary text-text-primary text-sm font-medium hover:bg-bg-hover hover:border-border-strong transition-all disabled:opacity-40`}
                  whileTap={{ scale: 0.98 }}
                >
                  <FacebookIcon className="w-4.5 h-4.5" />
                  {t.auth.loginWithFacebook}
                </motion.button>
              )}

              {/* Bouton Apple masque tant que VITE_APPLE_CLIENT_ID n'est pas
                  configure cote Vercel — evite d'afficher un bouton casse en
                  prod le temps que la config Apple Developer Console soit faite. */}
              {appleOAuthEnabled && (
                <motion.button
                  onClick={handleAppleLogin}
                  disabled={loading}
                  className="mt-2.5 w-full flex items-center justify-center gap-2.5 py-2.5 px-4 rounded-md border border-border-default bg-bg-secondary text-text-primary text-sm font-medium hover:bg-bg-hover hover:border-border-strong transition-all disabled:opacity-40"
                  whileTap={{ scale: 0.98 }}
                  aria-label={t.auth.loginWithApple}
                >
                  <AppleIcon className="w-4.5 h-4.5" />
                  {t.auth.loginWithApple}
                </motion.button>
              )}

              <div className="relative my-6">
                <div className="absolute inset-0 flex items-center">
                  <div className="w-full border-t border-border-subtle" />
                </div>
                <div className="relative flex justify-center">
                  <span className="bg-bg-primary px-3 text-xs text-text-muted">
                    {language === "fr" ? "ou" : "or"}
                  </span>
                </div>
              </div>
            </>
          )}

          {/* Error / Success */}
          <AnimatePresence>
            {error && (
              <motion.div
                initial={{ opacity: 0, height: 0 }}
                animate={{ opacity: 1, height: "auto" }}
                exit={{ opacity: 0, height: 0 }}
                className="mb-4"
              >
                <div className="p-3 rounded-md bg-error-muted border border-error/20 flex items-start gap-2.5">
                  <AlertCircle className="w-4 h-4 text-error flex-shrink-0 mt-0.5" />
                  <p className="text-sm text-text-primary">{error}</p>
                </div>
              </motion.div>
            )}
            {success && (
              <motion.div
                initial={{ opacity: 0, height: 0 }}
                animate={{ opacity: 1, height: "auto" }}
                exit={{ opacity: 0, height: 0 }}
                className="mb-4"
              >
                <div className="p-3 rounded-md bg-accent-success-muted border border-accent-success/20">
                  <p className="text-sm text-text-primary">{success}</p>
                </div>
              </motion.div>
            )}
          </AnimatePresence>

          {/* Verification Form */}
          <AnimatePresence mode="wait">
            {mfaToken ? (
              <motion.div
                key="mfa"
                initial={{ opacity: 0, x: 20 }}
                animate={{ opacity: 1, x: 0 }}
                exit={{ opacity: 0, x: -20 }}
              >
                <TwoFactorChallenge
                  mfaToken={mfaToken}
                  language={language}
                  onVerified={handleTwoFactorVerified}
                  onCancel={() => {
                    setMfaToken(null);
                    setOauthTwoFactor(false);
                    setPassword("");
                    setError(null);
                  }}
                />
              </motion.div>
            ) : showVerification ? (
              <motion.div
                key="verify"
                initial={{ opacity: 0, x: 20 }}
                animate={{ opacity: 1, x: 0 }}
                exit={{ opacity: 0, x: -20 }}
                className="space-y-5"
              >
                <div className="text-center p-5 bg-bg-secondary rounded-lg border border-border-subtle">
                  <div className="w-10 h-10 rounded-full bg-accent-primary-muted flex items-center justify-center mx-auto mb-3">
                    <Mail className="w-5 h-5 text-accent-primary" />
                  </div>
                  <h3 className="font-semibold text-sm mb-1">
                    {language === "fr"
                      ? "Vérifiez votre email"
                      : "Check your email"}
                  </h3>
                  <p className="text-text-tertiary text-xs">
                    {language === "fr"
                      ? `Code envoyé à ${verificationEmail}`
                      : `Code sent to ${verificationEmail}`}
                  </p>
                </div>

                <form onSubmit={handleVerifyCode} className="space-y-4">
                  <input
                    type="text"
                    value={verificationCode}
                    onChange={(e) =>
                      setVerificationCode(
                        e.target.value.replace(/\D/g, "").slice(0, 6),
                      )
                    }
                    placeholder="000000"
                    className="input text-center text-lg tracking-[0.3em] font-mono"
                    disabled={loading}
                    autoFocus
                    maxLength={6}
                  />
                  <button
                    type="submit"
                    disabled={loading || verificationCode.length !== 6}
                    className="w-full btn btn-primary py-2.5"
                  >
                    {loading ? (
                      <DeepSightSpinnerMicro onLight />
                    ) : (
                      t.common.confirm
                    )}
                  </button>
                </form>

                <button
                  onClick={() => {
                    setShowVerification(false);
                    setVerificationCode("");
                    setError(null);
                    setSuccess(null);
                  }}
                  className="w-full flex items-center justify-center gap-1.5 text-xs text-text-tertiary hover:text-text-primary transition-colors"
                >
                  <ArrowLeft className="w-3.5 h-3.5" />
                  {t.common.back}
                </button>
              </motion.div>
            ) : (
              <motion.div
                key="auth"
                initial={{ opacity: 0, x: -20 }}
                animate={{ opacity: 1, x: 0 }}
                exit={{ opacity: 0, x: 20 }}
              >
                <form onSubmit={handleSubmit} className="space-y-3.5">
                  {/* Email */}
                  <div>
                    <label className="block text-xs font-medium text-text-secondary mb-1.5">
                      {t.auth.email}
                    </label>
                    <div className="relative">
                      <Mail className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-text-muted" />
                      <input
                        type="email"
                        value={email}
                        onChange={(e) => setEmail(e.target.value)}
                        placeholder="you@example.com"
                        className="input pl-10"
                        disabled={loading}
                      />
                    </div>
                  </div>

                  {/* Password */}
                  <div>
                    <label className="block text-xs font-medium text-text-secondary mb-1.5">
                      {t.auth.password}
                    </label>
                    <div className="relative">
                      <Lock className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-text-muted" />
                      <input
                        type={showPassword ? "text" : "password"}
                        value={password}
                        onChange={(e) => setPassword(e.target.value)}
                        placeholder="••••••••"
                        className="input pl-10 pr-10"
                        disabled={loading}
                      />
                      <button
                        type="button"
                        onClick={() => setShowPassword(!showPassword)}
                        className="absolute right-3 top-1/2 -translate-y-1/2 text-text-muted hover:text-text-secondary transition-colors"
                        tabIndex={-1}
                      >
                        {showPassword ? (
                          <EyeOff className="w-4 h-4" />
                        ) : (
                          <Eye className="w-4 h-4" />
                        )}
                      </button>
                    </div>
                  </div>

                  {/* Auth V2 Step 3 — "Rester connecté" toggle (login only) */}
                  {!isRegister && (
                    <label className="flex items-center gap-2 cursor-pointer select-none group pt-0.5">
                      <input
                        type="checkbox"
                        checked={staySignedIn}
                        onChange={(e) => setStaySignedIn(e.target.checked)}
                        disabled={loading}
                        className="w-4 h-4 rounded border-border-default bg-bg-secondary text-accent-primary focus:ring-2 focus:ring-accent-primary focus:ring-offset-0 cursor-pointer accent-indigo-500"
                        aria-label={t.auth.staySignedIn}
                      />
                      <span className="text-xs text-text-secondary group-hover:text-text-primary transition-colors">
                        {t.auth.staySignedIn}
                      </span>
                      <span
                        className="text-text-muted hover:text-text-secondary transition-colors"
                        title={t.auth.staySignedInHint}
                        aria-label={t.auth.staySignedInHint}
                      >
                        <Info className="w-3.5 h-3.5" />
                      </span>
                    </label>
                  )}

                  {/* Confirm Password (register) */}
                  <AnimatePresence>
                    {isRegister && (
                      <motion.div
                        initial={{ opacity: 0, height: 0 }}
                        animate={{ opacity: 1, height: "auto" }}
                        exit={{ opacity: 0, height: 0 }}
                      >
                        <label className="block text-xs font-medium text-text-secondary mb-1.5">
                          {language === "fr" ? "Confirmer" : "Confirm password"}
                        </label>
                        <div className="relative">
                          <Lock className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-text-muted" />
                          <input
                            type="password"
                            value={confirmPassword}
                            onChange={(e) => setConfirmPassword(e.target.value)}
                            placeholder="••••••••"
                            className="input pl-10"
                            disabled={loading}
                          />
                        </div>
                      </motion.div>
                    )}
                  </AnimatePresence>

                  {/* Mode privé : inscriptions fermées avant le lancement */}
                  {registrationClosed && (
                    <div
                      role="status"
                      className="p-3 rounded-md bg-bg-secondary border border-border-subtle flex items-start gap-2.5"
                    >
                      <Info className="w-4 h-4 text-accent-primary flex-shrink-0 mt-0.5" />
                      <p className="text-sm text-text-secondary">
                        {language === "fr"
                          ? "Les inscriptions ouvriront au lancement : DeepSight est pour l'instant en accès privé."
                          : "Sign-ups open at launch: DeepSight is private for now."}
                      </p>
                    </div>
                  )}

                  {/* Submit */}
                  <motion.button
                    type="submit"
                    disabled={loading || registrationClosed}
                    className="w-full btn btn-primary py-2.5 mt-1"
                    whileTap={{ scale: 0.98 }}
                  >
                    {loading ? (
                      <DeepSightSpinnerMicro onLight />
                    ) : isRegister ? (
                      t.auth.createAccount
                    ) : (
                      t.auth.signIn
                    )}
                  </motion.button>
                </form>

                {/* Forgot password link (sign-in only) */}
                {!isRegister && (
                  <div className="text-center mt-3">
                    <Link
                      to="/forgot-password"
                      className="text-xs text-text-tertiary hover:text-accent-primary transition-colors"
                    >
                      {t.auth.passwordFlow.forgotLinkLabel}
                    </Link>
                  </div>
                )}

                {/* Toggle auth mode */}
                <p className="text-center text-xs text-text-tertiary mt-5">
                  {isRegister ? (
                    <>
                      {t.auth.hasAccount}{" "}
                      <button
                        onClick={() => {
                          setIsRegister(false);
                          setError(null);
                        }}
                        className="text-accent-primary hover:text-accent-primary-hover font-medium transition-colors"
                      >
                        {t.auth.signIn}
                      </button>
                    </>
                  ) : (
                    <>
                      {t.auth.noAccount}{" "}
                      <button
                        onClick={() => {
                          setIsRegister(true);
                          setError(null);
                        }}
                        className="text-accent-primary hover:text-accent-primary-hover font-medium transition-colors"
                      >
                        {t.auth.createAccount}
                      </button>
                    </>
                  )}
                </p>
              </motion.div>
            )}
          </AnimatePresence>
        </motion.div>
      </div>
    </div>
  );
};

export default Login;
