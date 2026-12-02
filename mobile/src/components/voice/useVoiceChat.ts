/**
 * useVoiceChat — Hook d'orchestration de conversation vocale (React Native)
 * Gère le cycle complet : permissions micro → API session → ElevenLabs RN SDK → timer → cleanup
 *
 * Utilise @elevenlabs/react-native (useConversation) pour la gestion native audio.
 * Le SDK gère automatiquement : WebSocket, audio input/output, VAD, etc.
 *
 * Spec #3 (Mobile Library + Study chat) :
 *   - `summaryId` optionnel : si absent → mode `companion` (chat libre).
 *   - `agentType` paramétrable : explorer (default si summaryId présent) /
 *     companion (default sinon) / debate_moderator.
 *   - `onMessage` callback étendu : capture les transcripts et les persiste
 *     via `voiceApi.appendTranscript` pour la timeline unifiée chat ↔ voix.
 *   - `sendUserMessage(text)` : injection texte → voix (l'utilisateur tape
 *     pendant que la conversation vocale tourne, l'agent répond à l'oral).
 */

import { useState, useCallback, useRef, useEffect } from "react";
import { AppState, type AppStateStatus } from "react-native";
import { Audio, InterruptionModeIOS, InterruptionModeAndroid } from "expo-av";
import * as Haptics from "expo-haptics";
// Via ./elevenlabs : SDK réel dans les builds EAS, hook inerte dans Expo Go
import { useConversation, VOICE_SDK_AVAILABLE } from "./elevenlabs";
import { voiceApi } from "../../services/api";

// ═══════════════════════════════════════════════════════════════════════════════
// Types
// ═══════════════════════════════════════════════════════════════════════════════

type VoiceAgentType =
  | "explorer"
  | "companion"
  | "debate_moderator"
  | "explorer_streaming"
  /** Tuteur d'une vidéo : fait réviser à partir de son analyse. */
  | "tutor";

interface UseVoiceChatOptions {
  /**
   * ID de l'analyse vidéo (string car typé via expo-router params).
   * Optionnel : si absent, l'agent passe en mode `companion` (chat libre).
   */
  summaryId?: string;
  /**
   * Type d'agent backend. Default :
   *   - `explorer_streaming` si videoUrl fourni à start()
   *   - `explorer` si summaryId présent
   *   - `companion` sinon
   */
  agentType?: VoiceAgentType;
  /** `code` permet à l'UI d'afficher un message traduit (FR/EN). */
  onError?: (error: string, code?: VoiceErrorCode) => void;
}

type VoiceChatStatus =
  | "idle"
  | "connecting"
  | "listening"
  | "thinking"
  | "speaking"
  | "error"
  | "quota_exceeded"
  /** Service vocal non configuré côté serveur (503 voice_service_unavailable). */
  | "unavailable";

export interface VoiceChatMessage {
  text: string;
  source: "user" | "ai";
  /** Réception côté app (ms epoch) : place la réplique dans le fil du chat. */
  timestamp: number;
  /** Session vocale au moment de la réplique : sert à la retrouver une fois persistée. */
  voiceSessionId: string | null;
}

interface SessionResponse {
  session_id: string;
  signed_url: string;
  agent_id: string;
  /** LiveKit JWT fourni par le backend pour le SDK @elevenlabs/react-native. */
  conversation_token?: string | null;
  expires_at: string;
  quota_remaining_minutes: number;
  max_session_minutes: number;
  /** ID du Summary placeholder (mode explorer_streaming, mobile V3). */
  summary_id?: number | null;
}

interface UseVoiceChatReturn {
  /**
   * Démarrer la conversation.
   * `videoUrl` (optionnel) déclenche le mode `explorer_streaming` Quick Voice
   * Call mobile V3 — backend valide l'URL, crée un Summary placeholder, lance
   * l'analyse en background et stream le contexte via SSE pendant l'appel.
   */
  start: (opts?: { videoUrl?: string }) => Promise<void>;
  /** Arrêter la conversation */
  stop: () => Promise<void>;
  /** Toggle mute micro */
  toggleMute: () => void;
  /** Coupe ou rouvre le micro (push-to-talk). */
  setMuted: (muted: boolean) => void;
  /**
   * Spec #3 — Injecte un message texte dans la conversation vocale en cours.
   * L'agent répond à l'oral. No-op si pas de session active.
   */
  sendUserMessage: (text: string) => void;
  /** Efface l'erreur affichée (l'appel reste dans son état). */
  clearError: () => void;
  /** Status de la connexion */
  status: VoiceChatStatus;
  /** L'IA est en train de parler */
  isSpeaking: boolean;
  /** Le micro est muted */
  isMuted: boolean;
  /** Messages de la conversation */
  messages: VoiceChatMessage[];
  /** Secondes écoulées dans la session */
  elapsedSeconds: number;
  /** Minutes restantes dans le quota */
  remainingMinutes: number;
  /** Erreur */
  error: string | null;
  /** Session ID backend (null avant start, set après ack). Utilisé par useStreamingVideoContext. */
  sessionId: string | null;
  /** ID Summary créé par backend en mode explorer_streaming (V3). Null sinon. */
  summaryId: number | null;
  /** Objet SDK ElevenLabs RN (`useConversation`) — exposé pour useStreamingVideoContext. */
  conversation: ReturnType<typeof useConversation>;
}

// ═══════════════════════════════════════════════════════════════════════════════
// Erreurs françaises (adaptées mobile)
// ═══════════════════════════════════════════════════════════════════════════════

const ERROR_MESSAGES = {
  MICROPHONE_DENIED:
    "Autorisez l'accès au micro dans les réglages de votre appareil.",
  MICROPHONE_GENERIC:
    "Impossible d'accéder au microphone. Vérifiez vos permissions.",
  NETWORK: "Vérifiez votre connexion internet et réessayez.",
  QUOTA_EXCEEDED:
    "Quota vocal épuisé. Passez à un plan supérieur pour continuer.",
  PLAN_REQUIRED: "Les appels vocaux ne sont pas inclus dans votre plan.",
  TRIAL_USED:
    "Votre appel d'essai est déjà utilisé. Passez à un plan supérieur pour continuer.",
  SESSION_FAILED: "Impossible de démarrer la session vocale. Réessayez.",
  SESSION_EXPIRED: "Votre session a expiré. Reconnectez-vous puis réessayez.",
  SUMMARY_NOT_FOUND: "Analyse introuvable pour cet appel.",
  SERVER_TIMEOUT: "Le serveur vocal met trop de temps à répondre. Réessayez.",
  VOICE_DISABLED: "Les appels vocaux sont coupés pour le moment.",
  SERVICE_ERROR:
    "Le service vocal est indisponible pour le moment. Réessayez dans quelques minutes.",
  TOKEN_MISSING:
    "Impossible de démarrer la session vocale. Réessayez. (jeton LiveKit absent)",
  SDK_INIT_FAILED: "Impossible d'initialiser le module vocal.",
  CONNECTION_FAILED: "Connexion à l'appel impossible.",
  CALL_INTERRUPTED: "L'appel a été interrompu.",
  SESSION_TIMEOUT: "Session terminée : durée maximale atteinte.",
  APP_BACKGROUNDED:
    "Session arrêtée car l'application est passée en arrière-plan.",
  SERVICE_UNAVAILABLE:
    "Le chat vocal est momentanément indisponible. Le chat écrit reste disponible.",
  UNKNOWN: "Une erreur inattendue est survenue. Réessayez.",
} as const;

export type VoiceErrorCode = keyof typeof ERROR_MESSAGES;

// ═══════════════════════════════════════════════════════════════════════════════
// Disponibilité du service vocal
// ═══════════════════════════════════════════════════════════════════════════════

/** Codes de POST /api/voice/session quand le service vocal n'est pas utilisable. */
const VOICE_UNAVAILABLE_CODES: ReadonlySet<string> = new Set([
  "voice_service_unavailable",
  "voice_call_disabled",
]);

/** Après un 503, on ne réessaie pas (ni micro ni requête) pendant 10 minutes. */
const VOICE_UNAVAILABLE_MEMO_MS = 10 * 60 * 1000;
let voiceUnavailableUntil = 0;

/** Objet `detail` de l'API : dans `detail` (ancien ApiError) ou `data.detail`. */
function apiErrorDetail(error: unknown): Record<string, unknown> | null {
  if (typeof error !== "object" || error === null) return null;
  const { detail, data } = error as { detail?: unknown; data?: unknown };
  const candidate =
    detail && typeof detail === "object"
      ? detail
      : data && typeof data === "object"
        ? (data as { detail?: unknown }).detail
        : undefined;
  return candidate && typeof candidate === "object" && !Array.isArray(candidate)
    ? (candidate as Record<string, unknown>)
    : null;
}

/** Code d'erreur de l'API (`code` d'ApiError, sinon `detail.code`). */
function apiErrorCode(error: unknown): string | undefined {
  if (typeof error !== "object" || error === null) return undefined;
  const { code } = error as { code?: unknown };
  if (typeof code === "string" && code) return code;
  const nested = apiErrorDetail(error)?.code;
  return typeof nested === "string" && nested ? nested : undefined;
}

/** Service vocal non configuré ou coupé : inutile de réessayer tout de suite. */
export function isVoiceServiceUnavailableError(error: unknown): boolean {
  if (typeof error !== "object" || error === null) return false;
  // Raison ElevenLabs envoyée à un admin : on l'affiche (diagnostic), sans mémoriser.
  if (apiErrorDetail(error)?.provider_error) return false;
  const code = apiErrorCode(error);
  if (code) return VOICE_UNAVAILABLE_CODES.has(code);
  return (error as { status?: unknown }).status === 503;
}

export function isVoiceKnownUnavailable(now: number = Date.now()): boolean {
  return now < voiceUnavailableUntil;
}

/** Pour les tests : oublie l'indisponibilité mémorisée. */
export function resetVoiceAvailabilityMemo(): void {
  voiceUnavailableUntil = 0;
}

// ═══════════════════════════════════════════════════════════════════════════════
// Refus de POST /api/voice/session
// ═══════════════════════════════════════════════════════════════════════════════

interface ProviderError {
  status?: number;
  code?: string | null;
  message?: string;
}

interface SessionRefusal {
  status: "error" | "quota_exceeded";
  message: string;
  /** Code pour le message FR/EN de l'alerte (voiceErrorMessages). */
  code: VoiceErrorCode;
}

/**
 * Traduit un refus de POST /api/voice/session. ApiError garde le `detail`
 * de l'API tel quel ({ code, message, provider_error? }) ; `provider_error`
 * (raison ElevenLabs) n'est envoyé qu'à un admin.
 */
function describeSessionError(err: unknown): SessionRefusal {
  const apiError = (err ?? {}) as {
    status?: number;
    code?: unknown;
    message?: unknown;
    detail?: unknown;
    data?: unknown;
  };
  // ApiError (services/apiErrors.ts) ne garde `detail` que s'il est une chaîne ;
  // l'objet { code, reason, provider_error } reste dans le corps complet (`data`).
  const detail = apiErrorDetail(err) as {
    code?: unknown;
    reason?: unknown;
    provider_error?: ProviderError;
  } | null;
  const code = apiErrorCode(err);
  const httpStatus = apiError.status;
  const refuse = (
    key: VoiceErrorCode,
    message: string = ERROR_MESSAGES[key],
  ): SessionRefusal => ({ status: "error", message, code: key });
  const block = (key: VoiceErrorCode): SessionRefusal => ({
    status: "quota_exceeded",
    message: ERROR_MESSAGES[key],
    code: key,
  });

  if (code === "voice_call_disabled") {
    return refuse("VOICE_DISABLED");
  }

  const provider = detail?.provider_error;
  if (provider?.message) {
    const label = [provider.status, provider.code].filter(Boolean).join(" ");
    const reason = label ? `${label} - ${provider.message}` : provider.message;
    return refuse(
      "SESSION_FAILED",
      `${ERROR_MESSAGES.SESSION_FAILED} (ElevenLabs : ${reason})`,
    );
  }

  if (code === "voice_not_available" || code === "agent_plan_required") {
    return block("PLAN_REQUIRED");
  }
  if (code === "voice_quota_blocked") {
    if (detail?.reason === "trial_used") {
      return block("TRIAL_USED");
    }
    if (detail?.reason === "pro_no_voice") {
      return block("PLAN_REQUIRED");
    }
    return block("QUOTA_EXCEEDED");
  }
  if (
    code === "voice_quota_exceeded" ||
    httpStatus === 402 ||
    httpStatus === 403 ||
    httpStatus === 429
  ) {
    return block("QUOTA_EXCEEDED");
  }

  if (httpStatus === 401) return refuse("SESSION_EXPIRED");
  if (code === "summary_not_found" || code === "debate_not_found") {
    return refuse("SUMMARY_NOT_FOUND");
  }
  if (httpStatus === 408 || code === "TIMEOUT") {
    return refuse("SERVER_TIMEOUT");
  }
  if (
    httpStatus === 503 ||
    code === "voice_service_unavailable" ||
    code === "voice_service_error"
  ) {
    return refuse("SERVICE_ERROR");
  }

  const message = typeof apiError.message === "string" ? apiError.message : "";
  if (
    err instanceof TypeError ||
    httpStatus === 0 ||
    code === "OFFLINE" ||
    code === "NETWORK_ERROR" ||
    message.toLowerCase().includes("network")
  ) {
    return refuse("NETWORK");
  }
  return refuse("SESSION_FAILED");
}

/** Texte d'une erreur du SDK, qui passe une string, une Error ou autre. */
function sdkErrorText(err: unknown): string {
  if (typeof err === "string") return err;
  if (err instanceof Error) return err.message;
  const message = (err as { message?: unknown } | null)?.message;
  return typeof message === "string" ? message : "";
}

// ═══════════════════════════════════════════════════════════════════════════════
// Relais des événements du SDK
// ═══════════════════════════════════════════════════════════════════════════════

interface SdkHandlers {
  onConnect: () => void;
  /** `details.reason` : "user" (on a raccroché), "agent", ou autre. */
  onDisconnect: (details?: unknown) => void;
  onMessage: (message: { message: string; source: "user" | "ai" }) => void;
  onError: (err: unknown) => void;
  onStatusChange: (statusInfo: { status: string }) => void;
}

/**
 * L'app n'a qu'un ElevenLabsProvider (app/_layout.tsx) et son useConversation
 * ne garde que les callbacks du dernier composant rendu. Avec l'onglet Hub
 * monté et la modale d'une analyse ouverte, l'un recevait les événements de
 * l'appel de l'autre : l'écran de l'appel restait sur « connexion ». Toutes les
 * instances passent donc ces mêmes relais, qui ne servent que l'instance qui a
 * lancé l'appel.
 */
let activeCall: { current: SdkHandlers } | null = null;

const SDK_RELAYS = {
  onConnect: () => activeCall?.current.onConnect(),
  onDisconnect: (details?: unknown) =>
    activeCall?.current.onDisconnect(details),
  onMessage: (message: { message: string; source: "user" | "ai" }) =>
    activeCall?.current.onMessage(message),
  onError: (err: unknown) => activeCall?.current.onError(err),
  onStatusChange: (statusInfo: { status: string }) =>
    activeCall?.current.onStatusChange(statusInfo),
};

/** Prend l'appel ; l'instance qui l'avait le perd (son écran passe au repos). */
function claimCall(handlers: { current: SdkHandlers }): void {
  const previous = activeCall;
  activeCall = handlers;
  // « replaced » : l'écran précédent repasse au repos, sans message d'erreur.
  if (previous && previous !== handlers)
    previous.current.onDisconnect({ reason: "replaced" });
}

function releaseCall(handlers: { current: SdkHandlers }): boolean {
  if (activeCall !== handlers) return false;
  activeCall = null;
  return true;
}

// ═══════════════════════════════════════════════════════════════════════════════
// Hook
// ═══════════════════════════════════════════════════════════════════════════════

export function useVoiceChat(
  options: UseVoiceChatOptions = {},
): UseVoiceChatReturn {
  const { summaryId, agentType, onError } = options;
  const [status, setStatus] = useState<VoiceChatStatus>("idle");
  const [isMuted, setIsMuted] = useState(false);
  const [messages, setMessages] = useState<VoiceChatMessage[]>([]);
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [remainingMinutes, setRemainingMinutes] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [voiceSummaryId, setVoiceSummaryId] = useState<number | null>(null);

  // Refs pour le cleanup
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const maxSecondsRef = useRef<number>(0);
  const isMountedRef = useRef(true);
  const isActiveRef = useRef(false);
  const isConnectedRef = useRef(false);

  // Spec #3 — refs pour la persistence des transcripts
  const sessionIdRef = useRef<string | null>(null);
  const sessionStartedAtRef = useRef<number>(0);

  // ─────────────────────────────────────────────────────────────────────────
  // Helpers
  // ─────────────────────────────────────────────────────────────────────────

  const reportError = useCallback(
    (msg: string, code?: VoiceErrorCode) => {
      if (!isMountedRef.current) return;
      setError(msg);
      setStatus("error");
      onError?.(msg, code);
    },
    [onError],
  );

  const reportUnavailable = useCallback(
    (code: "SERVICE_UNAVAILABLE" | "VOICE_DISABLED" = "SERVICE_UNAVAILABLE") => {
      if (!isMountedRef.current) return;
      setError(ERROR_MESSAGES[code]);
      setStatus("unavailable");
      onError?.(ERROR_MESSAGES[code], code);
    },
    [onError],
  );

  const stopTimer = useCallback(() => {
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  // ─────────────────────────────────────────────────────────────────────────
  // ElevenLabs React Native SDK — useConversation
  // ─────────────────────────────────────────────────────────────────────────

  const handlersRef = useRef<SdkHandlers>(null as unknown as SdkHandlers);
  handlersRef.current = {
    onConnect: () => {
      isConnectedRef.current = true;
      if (isMountedRef.current) {
        setStatus("listening");
      }
    },
    onDisconnect: (details?: unknown) => {
      // Raccroché sans que l'utilisateur le demande (stop() remet
      // isActiveRef à false avant endSession) : on dit qui a coupé et quand,
      // au lieu d'un retour silencieux à l'écran de chat.
      const droppedUnexpectedly = isActiveRef.current;
      const reason =
        details && typeof details === "object" && "reason" in details
          ? String((details as { reason?: unknown }).reason ?? "")
          : "";
      const startedAt = sessionStartedAtRef.current;
      stopTimer();
      isActiveRef.current = false;
      isConnectedRef.current = false;
      releaseCall(handlersRef);
      if (
        droppedUnexpectedly &&
        reason !== "user" &&
        reason !== "replaced" &&
        isMountedRef.current
      ) {
        const seconds = startedAt
          ? Math.max(1, Math.round((Date.now() - startedAt) / 1000))
          : 0;
        const who =
          reason === "agent"
            ? "L'agent a raccroché"
            : "La connexion a été coupée";
        reportError(
          seconds
            ? `${who} au bout de ${seconds} s. Relance l'appel ; si ça recommence, signale-le.`
            : `${who}. Relance l'appel ; si ça recommence, signale-le.`,
        );
      }
      if (isMountedRef.current) {
        // Une coupure qui suit une erreur garde l'erreur à l'écran.
        setStatus((prev) =>
          prev === "error" || prev === "quota_exceeded" ? prev : "idle",
        );
      }
    },
    onMessage: (message) => {
      if (isMountedRef.current) {
        setMessages((prev) => [
          ...prev,
          {
            text: message.message,
            source: message.source,
            timestamp: Date.now(),
            voiceSessionId: sessionIdRef.current,
          },
        ]);
      }

      // Spec #3 — persiste le transcript pour la timeline unifiée chat ↔ voix.
      // Best-effort : fire-and-forget, on ne bloque pas la conversation si
      // l'API hoquette. Ne s'exécute que si une session est active.
      const currentSessionId = sessionIdRef.current;
      const startedAt = sessionStartedAtRef.current;
      if (currentSessionId && startedAt) {
        const timeInCallSecs = (Date.now() - startedAt) / 1000;
        voiceApi
          .appendTranscript({
            voice_session_id: currentSessionId,
            speaker: message.source === "user" ? "user" : "agent",
            content: message.message,
            time_in_call_secs: timeInCallSecs,
          })
          .catch(() => {
            // Silent fail — le webhook reconciliation backend récupérera
            // les transcripts manqués post-call (cf. Spec #1f).
          });
      }
    },
    onError: (err) => {
      if (!isMountedRef.current) return;
      // Pendant l'appel, une erreur du SDK (outil client, message mal formé…)
      // ne coupe pas la conversation : l'écran restait bloqué sur « erreur »
      // alors que l'agent parlait encore. Une vraie coupure passe par
      // onDisconnect.
      if (isConnectedRef.current) {
        if (__DEV__) console.warn("[voice] SDK error during call:", err);
        return;
      }
      const reason = sdkErrorText(err);
      const base = isConnectedRef.current
        ? ERROR_MESSAGES.CALL_INTERRUPTED
        : ERROR_MESSAGES.CONNECTION_FAILED;
      reportError(reason ? `${base} (${reason})` : base);
    },
    onStatusChange: (statusInfo) => {
      if (!isMountedRef.current) return;
      switch (statusInfo.status) {
        case "speaking":
          setStatus("speaking");
          break;
        case "listening":
          setStatus("listening");
          break;
        case "thinking":
        case "processing":
          setStatus("thinking");
          break;
      }
    },
  };

  const conversation = useConversation(SDK_RELAYS);

  // ─────────────────────────────────────────────────────────────────────────
  // stop()
  // ─────────────────────────────────────────────────────────────────────────

  const stop = useCallback(async () => {
    stopTimer();
    isActiveRef.current = false;

    // End ElevenLabs session via RN SDK
    try {
      await conversation.endSession();
    } catch {
      // Ignorer les erreurs de fin de session
    }
    isConnectedRef.current = false;
    releaseCall(handlersRef);

    // Haptic feedback au stop
    try {
      await Haptics.notificationAsync(Haptics.NotificationFeedbackType.Warning);
    } catch {
      // Haptics non disponibles (simulateur)
    }

    if (isMountedRef.current) {
      setStatus("idle");
      setIsMuted(false);
      setElapsedSeconds(0);
    }

    // Spec #3 — purge les refs de session pour empêcher les transcripts
    // tardifs (post-stop) d'être attribués à la session précédente.
    sessionIdRef.current = null;
    sessionStartedAtRef.current = 0;
    if (isMountedRef.current) {
      setSessionId(null);
      setVoiceSummaryId(null);
    }
  }, [stopTimer, conversation]);

  // ─────────────────────────────────────────────────────────────────────────
  // start()
  // ─────────────────────────────────────────────────────────────────────────

  const start = useCallback(
    async (opts?: { videoUrl?: string }) => {
      // Empêcher les démarrages multiples
      if (
        status === "connecting" ||
        status === "listening" ||
        status === "thinking" ||
        status === "speaking"
      ) {
        return;
      }

      setError(null);
      setMessages([]);
      setElapsedSeconds(0);
      setSessionId(null);
      setVoiceSummaryId(null);
      setStatus("connecting");

      // Pas de SDK vocal natif (Expo Go) ou service déjà connu comme indisponible
      // (503 récent) : ni requête, ni micro
      if (!VOICE_SDK_AVAILABLE || isVoiceKnownUnavailable()) {
        reportUnavailable("SERVICE_UNAVAILABLE");
        return;
      }

      // 1. Créer la session via notre API backend — AVANT toute demande de micro :
      //    on ne demande pas l'accès au micro (ni ne coupe la musique) tant qu'on ne
      //    sait pas si le service vocal est disponible (ElevenLabs peut ne pas être
      //    configuré → 503 voice_service_unavailable).
      let sessionData: SessionResponse;
      try {
        // summaryId optionnel : présent → mode explorer, absent → mode companion
        let numericId: number | undefined;
        if (summaryId !== undefined && summaryId !== null && summaryId !== "") {
          numericId = parseInt(summaryId, 10);
          if (isNaN(numericId)) {
            reportError(ERROR_MESSAGES.SESSION_FAILED, "SESSION_FAILED");
            return;
          }
        }

        const resolvedAgentType: VoiceAgentType =
          agentType ??
          (opts?.videoUrl
            ? "explorer_streaming"
            : numericId !== undefined
              ? "explorer"
              : "companion");

        sessionData = (await voiceApi.createSession({
          summary_id: numericId,
          agent_type: resolvedAgentType,
          language: "fr",
          ...(opts?.videoUrl ? { video_url: opts.videoUrl } : {}),
        })) as SessionResponse;
        setRemainingMinutes(sessionData.quota_remaining_minutes);
        maxSecondsRef.current = sessionData.max_session_minutes * 60;

        // Spec #3 — mémorise session_id et timestamp de démarrage pour
        // calculer time_in_call_secs lors de chaque appendTranscript.
        sessionIdRef.current = sessionData.session_id;
        sessionStartedAtRef.current = Date.now();
        if (isMountedRef.current) {
          setSessionId(sessionData.session_id);
          setVoiceSummaryId(sessionData.summary_id ?? null);
        }
      } catch (err: unknown) {
        // Service vocal non configuré / désactivé (503) : état dédié, mémorisé
        if (isVoiceServiceUnavailableError(err)) {
          voiceUnavailableUntil = Date.now() + VOICE_UNAVAILABLE_MEMO_MS;
          reportUnavailable(
            apiErrorCode(err) === "voice_call_disabled"
              ? "VOICE_DISABLED"
              : "SERVICE_UNAVAILABLE",
          );
          return;
        }

        const refusal = describeSessionError(err);
        if (refusal.status === "quota_exceeded") {
          if (!isMountedRef.current) return;
          setStatus("quota_exceeded");
          setError(refusal.message);
          onError?.(refusal.message, refusal.code);
          return;
        }
        reportError(refusal.message, refusal.code);
        return;
      }

      // 2. Permission micro + mode audio, seulement une fois la session obtenue
      try {
        const { granted } = await Audio.requestPermissionsAsync();
        if (!granted) {
          reportError(ERROR_MESSAGES.MICROPHONE_DENIED, "MICROPHONE_DENIED");
          return;
        }

        // Configurer le mode audio pour l'enregistrement + lecture simultanée.
        // Acquiert le focus audio exclusif → coupe Spotify/Apple Music
        // pendant la session voice agent (le user vient de lancer un appel,
        // il veut entendre l'agent sans bruit de fond).
        await Audio.setAudioModeAsync({
          allowsRecordingIOS: true,
          playsInSilentModeIOS: true,
          staysActiveInBackground: false,
          interruptionModeIOS: InterruptionModeIOS.DoNotMix,
          interruptionModeAndroid: InterruptionModeAndroid.DoNotMix,
          shouldDuckAndroid: false,
        });
      } catch {
        reportError(ERROR_MESSAGES.MICROPHONE_GENERIC, "MICROPHONE_GENERIC");
        return;
      }

      // 3. Démarrer la session ElevenLabs via le SDK React Native
      // Le SDK WebRTC (@elevenlabs/react-native) attend le conversationToken
      // LiveKit que l'API obtient pour l'agent. Les agents sont privés : sans
      // ce jeton, l'agentId seul ne permet pas de se connecter. La langue est
      // fixée à la création de l'agent ; un override côté client serait
      // refusé (l'agent n'autorise aucun override).
      const conversationToken = sessionData.conversation_token;
      if (!conversationToken) {
        reportError(ERROR_MESSAGES.TOKEN_MISSING);
        return;
      }
      // L'écran a été fermé pendant la création de la session : pas d'appel
      // sans interface pour le raccrocher.
      if (!isMountedRef.current) return;

      isConnectedRef.current = false;
      claimCall(handlersRef);
      try {
        await conversation.startSession({ conversationToken });

        isActiveRef.current = true;

        // Haptic feedback au start
        try {
          await Haptics.notificationAsync(
            Haptics.NotificationFeedbackType.Success,
          );
        } catch {
          // Haptics non disponibles (simulateur)
        }

        // 4. Démarrer le timer
        timerRef.current = setInterval(() => {
          if (!isMountedRef.current) return;
          setElapsedSeconds((prev) => {
            const next = prev + 1;
            // Auto-stop si durée max atteinte
            if (maxSecondsRef.current > 0 && next >= maxSecondsRef.current) {
              stop();
              setError(ERROR_MESSAGES.SESSION_TIMEOUT);
            }
            return next;
          });
        }, 1000);
      } catch (err: unknown) {
        releaseCall(handlersRef);
        const reason = sdkErrorText(err);
        reportError(
          reason
            ? `${ERROR_MESSAGES.SDK_INIT_FAILED} (${reason})`
            : ERROR_MESSAGES.SDK_INIT_FAILED,
          "SDK_INIT_FAILED",
        );
      }
    },
    [
      status,
      summaryId,
      agentType,
      onError,
      reportError,
      reportUnavailable,
      stop,
      conversation,
    ],
  );

  // ─────────────────────────────────────────────────────────────────────────
  // sendUserMessage() — Spec #3 (sync chat texte → voix)
  // ─────────────────────────────────────────────────────────────────────────

  const sendUserMessage = useCallback(
    (text: string) => {
      if (!sessionIdRef.current) {
        // No-op silencieux : si le user tape avant qu'on ait démarré,
        // le caller doit gérer (start auto, ou fallback chat texte).
        return;
      }
      const trimmed = text.trim();
      if (!trimmed) return;
      try {
        // Le SDK ElevenLabs accepte sendUserMessage(text) pour injecter un
        // tour conversationnel (le LLM répond comme si l'utilisateur l'avait
        // dit à l'oral).
        const conv = conversation as unknown as {
          sendUserMessage?: (msg: string) => void;
        };
        conv.sendUserMessage?.(trimmed);
      } catch {
        // SDK pas prêt ou non supporté — silent fail.
      }
    },
    [conversation],
  );

  // ─────────────────────────────────────────────────────────────────────────
  // clearError()
  // ─────────────────────────────────────────────────────────────────────────

  const clearError = useCallback(() => {
    setError(null);
    setStatus((prev) => (prev === "error" ? "idle" : prev));
  }, []);

  // ─────────────────────────────────────────────────────────────────────────
  // toggleMute()
  // ─────────────────────────────────────────────────────────────────────────

  const toggleMute = useCallback(() => {
    const nextMuted = !isMuted;

    // Muter via le SDK RN ElevenLabs
    try {
      conversation.setMicMuted(nextMuted);
    } catch {
      // Ignorer — le mute est géré côté état
    }

    // Haptic feedback au toggle
    try {
      Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light);
    } catch {
      // Haptics non disponibles
    }

    setIsMuted(nextMuted);
  }, [isMuted, conversation]);

  const setMuted = useCallback(
    (muted: boolean) => {
      try {
        conversation.setMicMuted(muted);
      } catch {
        // Ignorer — l'état local suit quand même
      }
      setIsMuted(muted);
    },
    [conversation],
  );

  // ─────────────────────────────────────────────────────────────────────────
  // AppState — auto-stop quand l'app passe en background
  // ─────────────────────────────────────────────────────────────────────────

  useEffect(() => {
    const handleAppStateChange = (nextAppState: AppStateStatus) => {
      // Pas sur "inactive" : iOS y passe dès que l'utilisateur baisse le
      // centre de notifications ou de contrôle, ou qu'une alerte système
      // s'affiche, et l'appel était raccroché.
      if (nextAppState === "background") {
        if (isActiveRef.current) {
          stop();
          if (isMountedRef.current) {
            setError(ERROR_MESSAGES.APP_BACKGROUNDED);
          }
        }
      }
    };

    const subscription = AppState.addEventListener(
      "change",
      handleAppStateChange,
    );

    return () => {
      subscription.remove();
    };
  }, [stop]);

  // ─────────────────────────────────────────────────────────────────────────
  // Cleanup on unmount
  // ─────────────────────────────────────────────────────────────────────────

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      isActiveRef.current = false;
      stopTimer();

      // Écran de l'appel fermé (modale, changement de conversation) : on
      // raccroche, sinon l'appel continuait sans interface.
      if (releaseCall(handlersRef)) {
        Promise.resolve()
          .then(() => conversation.endSession())
          .catch(() => {
            // Ignorer les erreurs de fin de session
          });
      }

      // Réinitialiser le mode audio + relâcher le focus exclusif →
      // Spotify/Apple Music reprend après l'appel voice.
      Audio.setAudioModeAsync({
        allowsRecordingIOS: false,
        playsInSilentModeIOS: true,
        interruptionModeIOS: InterruptionModeIOS.MixWithOthers,
        interruptionModeAndroid: InterruptionModeAndroid.DuckOthers,
        shouldDuckAndroid: true,
      }).catch(() => {
        // Ignorer les erreurs de cleanup audio
      });
    };
  }, [stopTimer, conversation]);

  return {
    start,
    stop,
    toggleMute,
    setMuted,
    sendUserMessage,
    clearError,
    status,
    isSpeaking: conversation.isSpeaking,
    isMuted,
    messages,
    elapsedSeconds,
    remainingMinutes,
    error,
    sessionId,
    summaryId: voiceSummaryId,
    conversation,
  };
}
