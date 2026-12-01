import React, { useState, useEffect, useCallback } from "react";
import type { User, PlanInfo, MessageResponse } from "../types";
import Browser from "../utils/browser-polyfill";
import { swMessage } from "../utils/swMessage";
import { LoginView } from "./views/LoginView";
import { MainView } from "./views/MainView";
import { ConversationView } from "./views/ConversationView";
import {
  VisualPanelView,
  type VisualPanelContext,
} from "./views/VisualPanelView";
import type { VoicePanelContext, PendingVoiceCall } from "./types";
import { DeepSightSpinner } from "./shared/DeepSightSpinner";
import MicroDoodleBackground from "./shared/MicroDoodleBackground";
import DoodleBackground from "./components/DoodleBackground";
import { useTranslation } from "../i18n/useTranslation";
import { localizeError } from "../i18n/errorMessages";
import { FEATURES } from "../utils/features";

type ViewName = "loading" | "login" | "main";

interface SessionStorage {
  get: (key: string) => Promise<Record<string, unknown>>;
  remove?: (key: string) => Promise<void>;
}

interface StorageOnChanged {
  addListener: (
    cb: (
      changes: Record<string, { newValue?: unknown; oldValue?: unknown }>,
      area: string,
    ) => void,
  ) => void;
  removeListener?: (
    cb: (
      changes: Record<string, { newValue?: unknown; oldValue?: unknown }>,
      area: string,
    ) => void,
  ) => void;
}

function getSessionStorage(): SessionStorage | null {
  const storage = (Browser as unknown as { storage?: Record<string, unknown> })
    .storage;
  if (!storage) return null;
  const session = storage.session as SessionStorage | undefined;
  if (!session || typeof session.get !== "function") return null;
  return session;
}

function getStorageOnChanged(): StorageOnChanged | null {
  const storage = (Browser as unknown as { storage?: Record<string, unknown> })
    .storage;
  if (!storage) return null;
  const onChanged = storage.onChanged as StorageOnChanged | undefined;
  if (!onChanged?.addListener) return null;
  return onChanged;
}

export const App: React.FC = () => {
  const { t } = useTranslation();
  // Voice flow integration (Spec #4 + Quick Voice Call Task 16) :
  // - `voicePanelContext` (legacy)         → ouvre VoiceView avec context
  // - `pendingVoiceCall` (Quick Voice Call) → centralisé ici (B4) :
  //     1. Lecture initiale au mount + suppression immédiate de la clé.
  //     2. Listener chrome.storage.onChanged pour réagir si le SW set
  //        la clé après le mount (cas user qui a déjà le sidepanel ouvert
  //        et clique 🎙️ depuis YouTube — finding I6).
  //     3. Le payload est passé en prop à VoiceView (qui ne lit plus
  //        session storage lui-même → fini la race condition StrictMode
  //        et le bug "double mount = clé déjà supprimée").
  const [voiceContext, setVoiceContext] = useState<VoicePanelContext | null>(
    null,
  );
  const [pendingVoiceCall, setPendingVoiceCall] =
    useState<PendingVoiceCall | null>(null);
  const [voiceChecked, setVoiceChecked] = useState(false);

  // Visual panel flow (Phase 2 visual analysis) — symétrique du voice flow.
  // Le badge YouTube `OPEN_SIDEPANEL_VISUAL` set `visualPanelContext` en
  // session storage avant d'ouvrir le sidepanel. On lit ce contexte au mount
  // et on short-circuit la vue Visual si présent.
  const [visualContext, setVisualContext] =
    useState<VisualPanelContext | null>(null);
  const [visualChecked, setVisualChecked] = useState(false);

  const [view, setView] = useState<ViewName>("loading");
  const [user, setUser] = useState<User | null>(null);
  const [planInfo, setPlanInfo] = useState<PlanInfo | null>(null);
  const [isGuest, setIsGuest] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Double authentification : jeton de la 1re étape en attente du code.
  const [mfaToken, setMfaToken] = useState<string | null>(null);
  const [toast, setToast] = useState<{
    message: string;
    type: "error" | "success";
  } | null>(null);

  // Initial read at mount + cleanup of the consumed key (B4 centralisation).
  useEffect(() => {
    const session = getSessionStorage();
    if (!session) {
      setVoiceChecked(true);
      return;
    }
    if (!FEATURES.voice) {
      // Voix absente de ce build (zip du Store, utils/features) : un
      // contexte d'appel resté en session (ancien clic 🎙️, ouverture via
      // l'icône) ouvrirait le side panel sur une conversation vocale. On le
      // purge et on suit le flux normal (vérification de la connexion).
      // Avec la voix compilée, le background ne pose un contexte d'appel
      // qu'après avoir vérifié voice_available (OPEN_VOICE_CALL).
      void session.remove?.("voicePanelContext").catch(() => {});
      void session.remove?.("pendingVoiceCall").catch(() => {});
      setVoiceChecked(true);
      return;
    }
    Promise.all([
      session
        .get("voicePanelContext")
        .then(
          (data) =>
            (data?.voicePanelContext as VoicePanelContext | null) ?? null,
        )
        .catch(() => null),
      session
        .get("pendingVoiceCall")
        .then(
          (data) =>
            (data?.pendingVoiceCall as PendingVoiceCall | undefined) ?? null,
        )
        .catch(() => null),
    ])
      .then(([ctx, pending]) => {
        setVoiceContext(ctx);
        if (pending?.videoId) {
          setPendingVoiceCall(pending);
          // Suppression best-effort — l'idempotence repose sur la prop
          // passée à VoiceView, pas sur la présence de la clé en storage.
          void session.remove?.("pendingVoiceCall").catch(() => {});
        }
      })
      .finally(() => setVoiceChecked(true));
  }, []);

  // Listener live (I6) — réagit si le SW set pendingVoiceCall après mount.
  useEffect(() => {
    if (!FEATURES.voice) return;
    const onChanged = getStorageOnChanged();
    const session = getSessionStorage();
    if (!onChanged || !session) return;
    const listener = (
      changes: Record<string, { newValue?: unknown; oldValue?: unknown }>,
      area: string,
    ) => {
      if (area !== "session") return;
      const change = changes["pendingVoiceCall"];
      if (!change) return;
      const pending = change.newValue as PendingVoiceCall | undefined;
      if (pending?.videoId) {
        setPendingVoiceCall(pending);
        void session.remove?.("pendingVoiceCall").catch(() => {});
      }
    };
    onChanged.addListener(listener);
    return () => {
      onChanged.removeListener?.(listener);
    };
  }, []);

  // Lecture du visualPanelContext au mount + cleanup de la clé consommée.
  useEffect(() => {
    const session = getSessionStorage();
    if (!session) {
      setVisualChecked(true);
      return;
    }
    session
      .get("visualPanelContext")
      .then((data) => {
        const ctx =
          (data?.visualPanelContext as VisualPanelContext | null) ?? null;
        setVisualContext(ctx);
        if (ctx) {
          // Best-effort cleanup pour éviter de re-trigger au prochain mount.
          void session.remove?.("visualPanelContext").catch(() => {});
        }
      })
      .catch(() => {})
      .finally(() => setVisualChecked(true));
  }, []);

  useEffect(() => {
    if (
      voiceChecked &&
      visualChecked &&
      !voiceContext &&
      !pendingVoiceCall &&
      !visualContext
    ) {
      checkAuth();
    }
  }, [
    voiceChecked,
    visualChecked,
    voiceContext,
    pendingVoiceCall,
    visualContext,
  ]);

  // Auto-dismiss toast
  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(null), 3000);
    return () => clearTimeout(timer);
  }, [toast]);

  async function checkAuth(): Promise<void> {
    try {
      // Step 2 SW resilience: swMessage timeout+retry réveille le SW si Chrome
      // l'a killed (memory pressure / 30s idle). Sans ça, checkAuth pouvait
      // hanger indéfiniment et bloquer le mount du sidepanel.
      const response = await swMessage<unknown, MessageResponse>({
        action: "CHECK_AUTH",
      });
      if (response.authenticated && response.user) {
        setUser(response.user);
        setIsGuest(false);
        await loadPlanInfo();
        setView("main");
        void refreshUser();
      } else {
        setView("login");
      }
    } catch {
      setView("login");
    }
  }

  // Le user stocké date du dernier login ou refresh de token : on le relit
  // sur l'API pour que ses champs calculés côté serveur (voice_available,
  // visual_analysis_available) suivent la configuration actuelle.
  async function refreshUser(): Promise<void> {
    try {
      const response = await swMessage<unknown, MessageResponse>({
        action: "GET_USER",
      });
      if (response.success && response.user) {
        setUser(response.user);
      }
    } catch {
      // Hors ligne ou SW_TIMEOUT : on garde le user stocké.
    }
  }

  async function loadPlanInfo(): Promise<void> {
    try {
      const response = await swMessage<unknown, MessageResponse>({
        action: "GET_PLAN",
      });
      if (response.success && response.plan) {
        setPlanInfo(response.plan);
      }
    } catch {
      // Plan info load failed — continue without it (incl. SW_TIMEOUT).
    }
  }

  /**
   * Compte avec double authentification : LOGIN / GOOGLE_LOGIN répondent
   * errorCode "mfa_required" + mfa_token. On passe alors à l'étape « code ».
   */
  const startTwoFactorIfRequired = useCallback(
    (response: MessageResponse): boolean => {
      const token = response.errorDetail?.mfa_token;
      if (response.errorCode === "mfa_required" && typeof token === "string") {
        setMfaToken(token);
        return true;
      }
      return false;
    },
    [],
  );

  const handleLogin = useCallback(
    async (email: string, password: string): Promise<void> => {
      setError(null);
      const response = await Browser.runtime.sendMessage<
        unknown,
        MessageResponse
      >({
        action: "LOGIN",
        data: { email, password },
      });

      if (response.success && response.user) {
        setUser(response.user);
        setIsGuest(false);
        await loadPlanInfo();
        setView("main");
      } else if (!startTwoFactorIfRequired(response)) {
        throw new Error(localizeError(t.errors, response));
      }
    },
    [t, startTwoFactorIfRequired],
  );

  const handleGoogleLogin = useCallback(async (): Promise<void> => {
    setError(null);
    const response = await Browser.runtime.sendMessage<
      unknown,
      MessageResponse
    >({
      action: "GOOGLE_LOGIN",
    });

    if (response.success && response.user) {
      setUser(response.user);
      setIsGuest(false);
      await loadPlanInfo();
      setView("main");
    } else if (!startTwoFactorIfRequired(response)) {
      throw new Error(localizeError(t.errors, response));
    }
  }, [t, startTwoFactorIfRequired]);

  const handleVerifyTwoFactor = useCallback(
    async (code: string): Promise<void> => {
      if (!mfaToken) return;
      const response = await Browser.runtime.sendMessage<
        unknown,
        MessageResponse
      >({
        action: "VERIFY_2FA",
        data: { mfaToken, code },
      });

      if (response.success && response.user) {
        setMfaToken(null);
        setUser(response.user);
        setIsGuest(false);
        await loadPlanInfo();
        setView("main");
        return;
      }
      // Étape expirée : retour au formulaire de connexion
      if (response.errorCode === "mfa_expired") setMfaToken(null);
      throw new Error(localizeError(t.errors, response));
    },
    [mfaToken, t],
  );

  const handleCancelTwoFactor = useCallback(() => {
    setMfaToken(null);
  }, []);

  const handleGuestMode = useCallback(() => {
    setIsGuest(true);
    setUser(null);
    setPlanInfo(null);
    setView("main");
  }, []);

  const handleLogout = useCallback(async (): Promise<void> => {
    await Browser.runtime.sendMessage({ action: "LOGOUT" });
    setUser(null);
    setPlanInfo(null);
    setIsGuest(false);
    setView("login");
  }, []);

  const handleLoginRedirect = useCallback(() => {
    setIsGuest(false);
    setView("login");
  }, []);

  // Voice flow — retour à la main view après hangup.
  // Clear les deux states qui font court-circuiter App.tsx vers VoiceView,
  // puis force un re-check auth (le useEffect [voiceChecked, voiceContext,
  // pendingVoiceCall] ne re-déclenche checkAuth() que si voiceChecked est
  // déjà true et que les deux states deviennent falsy — c'est notre cas).
  const handleReturnFromVoice = useCallback(() => {
    setVoiceContext(null);
    setPendingVoiceCall(null);
    // Best-effort cleanup du legacy `voicePanelContext` en session storage
    // pour éviter qu'un re-mount du sidepanel rebascule en VoiceView.
    const session = getSessionStorage();
    void session?.remove?.("voicePanelContext").catch(() => {});
    void session?.remove?.("pendingVoiceCall").catch(() => {});
    // Si user est déjà authentifié on peut directement aller en main,
    // sinon le useEffect ci-dessus rebasculera vers login via checkAuth().
    if (user) {
      setView("main");
    } else {
      void checkAuth();
    }
  }, [user]);

  const showError = useCallback((msg: string) => {
    setToast({ message: msg, type: "error" });
  }, []);

  function getCurrentVariant() {
    if (view === "loading") return "default";
    if (view === "login") return "default";
    if (view === "main") return "AI";
    return "default";
  }

  // Visual flow short-circuit: when SW set visualPanelContext, render VisualPanelView.
  if (visualContext) {
    return (
      <div className="ds-app-root">
        <DoodleBackground />
        <VisualPanelView
          context={visualContext}
          onClose={() => {
            setVisualContext(null);
          }}
          onSessionExpired={handleLogout}
        />
      </div>
    );
  }

  // Voice flow short-circuit: when SW set voicePanelContext, render VoiceView only.
  if (!voiceChecked || !visualChecked) {
    return (
      <div className="ds-app-root">
        <DoodleBackground />
        <div className="app-container">
          <div className="loading-view">
            <DeepSightSpinner size="md" speed="normal" />
          </div>
        </div>
      </div>
    );
  }
  if (voiceContext || pendingVoiceCall) {
    // Quick Voice Call (B4) — déclenché depuis le widget YouTube. La
    // ConversationView s'ouvre directement en mode 'call' avec le videoId
    // du payload session storage. Le hook useConversation gère :
    //   - auto-start de la session ElevenLabs (initialMode='call')
    //   - création backend du Summary placeholder (explorer_streaming)
    //   - bascule mute/end et toast post-hangup
    // L'utilisateur peut taper du texte pendant le call (envoyé à l'agent
    // qui répond à l'oral) et hangup retombe en mode chat dans la même UI.
    const ctxVideoId =
      pendingVoiceCall?.videoId ?? voiceContext?.videoId ?? null;
    const ctxVideoTitle =
      pendingVoiceCall?.videoTitle ?? voiceContext?.videoTitle ?? "Live";
    const ctxSummaryId =
      typeof voiceContext?.summaryId === "number"
        ? voiceContext.summaryId
        : null;
    const ctxPlatform = voiceContext?.platform ?? null;
    return (
      <div className="ds-app-root">
        <DoodleBackground />
        <ConversationView
          summaryId={ctxSummaryId}
          videoTitle={ctxVideoTitle}
          videoId={ctxVideoId}
          platform={ctxPlatform}
          initialMode="call"
          userPlan={planInfo?.plan_id || user?.plan || "free"}
          // Ce contexte n'existe que si le background a validé la voix
          // (OPEN_VOICE_CALL) ; le user, lui, n'est chargé qu'après.
          voiceAvailable={FEATURES.voice}
          onClose={handleReturnFromVoice}
          onSessionExpired={handleLogout}
        />
      </div>
    );
  }

  return (
    <div className="ds-app-root">
      <DoodleBackground />
      <div className="app-container noise-overlay">
        <MicroDoodleBackground variant={getCurrentVariant()} />
        <div className="app-content">
          {/* Toast notification */}
          {toast && (
            <div
              className={`ds-toast ds-toast-${toast.type}`}
              onClick={() => setToast(null)}
            >
              {toast.message}
            </div>
          )}

          {view === "loading" && (
            <div className="loading-view">
              <DeepSightSpinner
                size="md"
                speed="normal"
                showLabel
                label="DeepSight"
              />
            </div>
          )}

          {view === "login" && (
            <LoginView
              onLogin={handleLogin}
              onGoogleLogin={handleGoogleLogin}
              onGuestMode={handleGuestMode}
              error={error}
              twoFactorPending={mfaToken !== null}
              onVerifyTwoFactor={handleVerifyTwoFactor}
              onCancelTwoFactor={handleCancelTwoFactor}
            />
          )}

          {view === "main" && (
            <MainView
              user={user}
              planInfo={planInfo}
              isGuest={isGuest}
              onLogout={handleLogout}
              onLoginRedirect={handleLoginRedirect}
              onError={showError}
            />
          )}
        </div>
      </div>
    </div>
  );
};
