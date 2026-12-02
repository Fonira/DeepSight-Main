/**
 * useConversation — Hook unifié pour ConversationScreen (Quick Chat + Quick Call).
 *
 * Orchestre `useChat` + `useVoiceChat` + `useStreamingVideoContext` pour exposer
 * une API unique au composant racine `ConversationScreen`. Centralise la règle
 * UX "audio user invisible" (filtrage côté UI uniquement, backend persiste tout).
 *
 * Spec : `docs/superpowers/specs/2026-05-02-quick-chat-call-unified-design.md` §4.1
 */

import { useState, useEffect, useMemo, useCallback, useRef } from "react";
import { Alert } from "react-native";
import { useChat } from "./useChat";
import { useVoiceUiStore } from "../stores/voiceUiStore";
import {
  useVoiceChat,
  type VoiceErrorCode,
} from "../components/voice/useVoiceChat";
import { useStreamingVideoContext } from "../components/voice/useStreamingVideoContext";
import { useResolvedSummaryId } from "./useResolvedSummaryId";
import {
  buildConversationFeed,
  POST_CALL_HISTORY_RELOAD_MS,
  type UnifiedMessage,
} from "./conversationFeed";

export type { UnifiedMessage } from "./conversationFeed";

// ─────────────────────────────────────────────────────────────────────────────
// Types
// ─────────────────────────────────────────────────────────────────────────────

export type VoiceMode = "off" | "live" | "ended" | "quota_exceeded";

interface ConversationInput {
  /** ID d'une analyse existante. */
  summaryId?: string;
  /** URL vidéo fraîche → mode `explorer_streaming` (Quick Call V3). */
  videoUrl?: string;
  /**
   * Agent vocal à la place de l'explorateur (ex. `tutor`, le Tuteur de la
   * vidéo). Ignoré quand `videoUrl` est fourni.
   */
  agentType?: "tutor";
  /** Mode initial : 'chat' (mic gris) ou 'call' (auto-start mic). */
  initialMode: "chat" | "call";
  /** Callback erreur (ex: pour afficher un toast). */
  onError?: (msg: string, code?: VoiceErrorCode) => void;
}

// ─────────────────────────────────────────────────────────────────────────────
// Hook
// ─────────────────────────────────────────────────────────────────────────────

export function useConversation(input: ConversationInput) {
  const [voiceMode, setVoiceMode] = useState<VoiceMode>("off");
  const [endedToastVisible, setEndedToastVisible] = useState(false);

  // ─── 1. Voice instance (unique) ──────────────────────────────────────────
  // Une SEULE instance useVoiceChat partagée pour : (a) résolution summaryId
  // (mode explorer_streaming créant un Summary placeholder), (b) toutes les
  // commandes voice (start/stop/toggleMute/sendUserMessage). Évite la double
  // session SDK ElevenLabs.
  const voice = useVoiceChat({
    summaryId: input.summaryId,
    agentType: input.videoUrl ? "explorer_streaming" : input.agentType,
    onError: input.onError,
  });

  // ─── 2. Resolve summaryId (string) ───────────────────────────────────────
  const resolvedSummaryId = useResolvedSummaryId({
    summaryId: input.summaryId,
    videoUrl: input.videoUrl,
    voiceSummaryId: voice.summaryId,
  });

  // ─── 3. Chat texte (timeline mixte chat+voice depuis backend) ────────────
  // useChat.loadHistory() consomme GET /api/chat/history/{summary_id} qui
  // retourne la timeline complète (Spec #1 mergée 2026-04). Voice user/agent
  // sont déjà dans messages avec source='voice'.
  const chat = useChat(resolvedSummaryId ?? "");

  // ─── 4. Streaming context (Quick Call sur URL uniquement) ────────────────
  // Seules les sessions explorer_streaming publient ce flux : pour une
  // analyse existante ou le companion, la connexion SSE restait ouverte
  // pendant tout l'appel pour rien.
  const streaming = input.videoUrl !== undefined;
  const ctx = useStreamingVideoContext(
    streaming ? voice.sessionId : null,
    voice.conversation,
  );

  // ─── 5. Fil unifié + filtre "audio user invisible" ───────────────────────
  // Historique backend + répliques de l'agent en direct pendant l'appel
  // (cf. buildConversationFeed). Règle UX DeepSight permanente : transcripts
  // voice user JAMAIS affichés dans le fil. Backend les persiste, UI les filtre.
  const messages = useMemo<UnifiedMessage[]>(
    () => buildConversationFeed(chat.messages, voice.messages),
    [chat.messages, voice.messages],
  );

  // ─── 6. Auto-start si initialMode='call' (mount only) ────────────────────
  const autoStartedRef = useRef(false);
  useEffect(() => {
    if (autoStartedRef.current) return;
    if (input.initialMode === "call") {
      autoStartedRef.current = true;
      voice.start({ videoUrl: input.videoUrl });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []); // mount only

  // Refs vers la dernière version de loadHistory / summaryId : le timer
  // post-appel (§7) ne doit pas appeler une closure périmée.
  const loadHistoryRef = useRef(chat.loadHistory);
  loadHistoryRef.current = chat.loadHistory;
  const resolvedSummaryIdRef = useRef(resolvedSummaryId);
  resolvedSummaryIdRef.current = resolvedSummaryId;

  // ─── 7. Sync voiceMode depuis voice.status ───────────────────────────────
  // Maintient un voiceMode UI dérivé du status SDK (idle/listening/etc.).
  // La transition 'live' → 'ended' (3s toast) → 'off' est gérée ici, avec
  // une relecture de l'historique : les répliques de l'agent persistées
  // pendant l'appel remplacent leurs bulles « live ».
  const previousVoiceModeRef = useRef<VoiceMode>("off");
  useEffect(() => {
    const prev = previousVoiceModeRef.current;
    const status = voice.status;

    if (
      status === "connecting" ||
      status === "listening" ||
      status === "thinking" ||
      status === "speaking"
    ) {
      if (prev !== "live") {
        setVoiceMode("live");
        previousVoiceModeRef.current = "live";
      }
    } else if (status === "quota_exceeded") {
      setVoiceMode("quota_exceeded");
      previousVoiceModeRef.current = "quota_exceeded";
    } else if (status === "error" || status === "unavailable") {
      setVoiceMode("off");
      previousVoiceModeRef.current = "off";
    } else if (status === "idle") {
      // Transition 'live' → 'ended' → 'off' (toast 3s)
      if (prev === "live") {
        setVoiceMode("ended");
        setEndedToastVisible(true);
        previousVoiceModeRef.current = "ended";
        const reloadTimer = setTimeout(() => {
          if (resolvedSummaryIdRef.current) {
            loadHistoryRef.current();
          }
        }, POST_CALL_HISTORY_RELOAD_MS);
        const timer = setTimeout(() => {
          setVoiceMode("off");
          setEndedToastVisible(false);
          previousVoiceModeRef.current = "off";
        }, 3000);
        return () => {
          clearTimeout(reloadTimer);
          clearTimeout(timer);
        };
      } else if (prev !== "off" && prev !== "ended") {
        setVoiceMode("off");
        previousVoiceModeRef.current = "off";
      }
    }
  }, [voice.status]);

  // ─── 8. Confirm dialog avant start depuis chat mode ──────────────────────
  const requestStartCall = useCallback(() => {
    Alert.alert(
      "Démarrer l'appel vocal ?",
      `Cela consomme votre quota voice (${voice.remainingMinutes.toFixed(0)} min restantes ce mois).`,
      [
        { text: "Annuler", style: "cancel" },
        {
          text: "Démarrer",
          onPress: () => voice.start({ videoUrl: input.videoUrl }),
        },
      ],
    );
  }, [voice, input.videoUrl]);

  // ─── 9. Send (route selon voiceMode) ─────────────────────────────────────
  // Sans analyse (companion : FAB Library / Study), il n'y a pas de chat
  // texte hors appel : l'API chat exige un summary_id.
  const canSendText = voiceMode === "live" || Boolean(resolvedSummaryId);
  const sendMessage = useCallback(
    (text: string) => {
      if (voiceMode === "live") {
        // Pendant un call : injecte dans la conversation ElevenLabs
        // (l'agent répond à l'oral).
        voice.sendUserMessage(text);
      } else if (resolvedSummaryId) {
        // Hors call : chat normal (l'agent répond en texte).
        chat.sendMessage(text);
      }
    },
    [voiceMode, voice, chat, resolvedSummaryId],
  );

  // ─── 9b. Push-to-talk : micro coupé, on maintient le bouton pour parler ──
  const pushToTalk = useVoiceUiStore((s) => s.pushToTalk);
  const [isTalking, setIsTalking] = useState(false);
  const callLive = voiceMode === "live" && voice.status !== "connecting";
  // Le micro a été coupé par le push-to-talk (et non par l'utilisateur).
  const wasPttMutedRef = useRef(false);
  useEffect(() => {
    if (!callLive) {
      setIsTalking(false);
      return;
    }
    // Réappliqué à chaque changement : le SDK publie le micro ouvert à la
    // connexion.
    if (pushToTalk && !isTalking && !voice.isMuted) voice.setMuted(true);
    if (!pushToTalk && voice.isMuted && wasPttMutedRef.current) {
      voice.setMuted(false);
    }
    wasPttMutedRef.current = pushToTalk;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [callLive, pushToTalk, isTalking, voice.isMuted, voice.status]);

  const talkStart = useCallback(() => {
    setIsTalking(true);
    voice.setMuted(false);
  }, [voice]);
  const talkEnd = useCallback(() => {
    setIsTalking(false);
    voice.setMuted(true);
  }, [voice]);

  // ─── 10. Charger l'historique au mount + quand resolvedSummaryId arrive ──
  const loadedSummaryIdRef = useRef<string | null>(null);
  useEffect(() => {
    if (resolvedSummaryId && loadedSummaryIdRef.current !== resolvedSummaryId) {
      loadedSummaryIdRef.current = resolvedSummaryId;
      chat.loadHistory();
    }
  }, [resolvedSummaryId, chat]);

  return {
    messages,
    voiceMode,
    endedToastVisible,
    summaryId: resolvedSummaryId,
    sendMessage,
    requestStartCall,
    endCall: voice.stop,
    toggleMute: voice.toggleMute,
    isMuted: voice.isMuted,
    pushToTalk,
    isTalking,
    talkStart,
    talkEnd,
    isSpeaking: voice.isSpeaking,
    elapsedSeconds: voice.elapsedSeconds,
    remainingMinutes: voice.remainingMinutes,
    isLoading: chat.isLoading,
    contextProgress: ctx.contextProgress,
    contextComplete: ctx.contextComplete,
    streaming,
    canSendText,
    error: voice.error,
    clearError: voice.clearError,
  };
}
