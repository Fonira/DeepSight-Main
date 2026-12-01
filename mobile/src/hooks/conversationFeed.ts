/**
 * conversationFeed — fil unifié chat texte + appel vocal (logique pure).
 *
 * Séparé de `useConversation` pour être testable sans charger le SDK
 * ElevenLabs. Le backend persiste chaque tour vocal dans `chat_messages`
 * (`source='voice'`, `voice_speaker`, `voice_session_id`) ; pendant l'appel,
 * les répliques arrivent d'abord du SDK et ne sont relues qu'après coup.
 */

import type { ChatMessage } from "../types";

/**
 * UnifiedMessage — message normalisé pour le fil unifié chat + voice.
 * Aligné avec le schéma backend `ChatHistoryItem` : `source: "text"|"voice"`.
 */
export interface UnifiedMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  source: "text" | "voice";
  timestamp: number;
  voiceSpeaker?: "user" | "agent" | null;
  voiceSessionId?: string | null;
}

/** Réplique reçue du SDK vocal pendant l'appel (cf. `VoiceChatMessage`). */
export interface LiveVoiceTurn {
  text: string;
  source: "user" | "ai";
  timestamp: number;
  voiceSessionId: string | null;
}

/** Délai avant de relire l'historique après l'appel : laisse finir les derniers envois. */
export const POST_CALL_HISTORY_RELOAD_MS = 1500;

/**
 * Date serveur → ms epoch. Le backend écrit `datetime.utcnow().isoformat()`,
 * sans fuseau : sans le `Z`, Hermes la lirait en heure locale et décalerait
 * l'historique par rapport aux répliques reçues en direct.
 */
export function parseServerTimestamp(
  value: string | undefined | null,
): number {
  if (!value) return 0;
  const hasZone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(value);
  const isDateTime = value.includes("T");
  const parsed = new Date(
    isDateTime && !hasZone ? `${value}Z` : value,
  ).getTime();
  return Number.isNaN(parsed) ? 0 : parsed;
}

/** Map un ChatMessage backend vers le UnifiedMessage UI. */
export function toUnified(m: ChatMessage): UnifiedMessage {
  return {
    id: m.id,
    role: m.role,
    content: m.content,
    source: m.source ?? "text",
    timestamp: parseServerTimestamp(m.timestamp),
    voiceSpeaker: m.voice_speaker ?? null,
    voiceSessionId: m.voice_session_id ?? null,
  };
}

const normalizeText = (text: string): string =>
  text.trim().replace(/\s+/g, " ");

const turnKey = (sessionId: string | null | undefined, text: string): string =>
  `${sessionId ?? ""}|${normalizeText(text)}`;

/**
 * Fil unifié chat + voix.
 *
 * - `history` : timeline backend (texte + tours vocaux persistés).
 * - `live` : répliques reçues du SDK pendant l'appel. Celles de l'agent sont
 *   affichées tout de suite, puis masquées dès que leur version persistée
 *   (même session, même texte) revient dans l'historique.
 *
 * Règle UX DeepSight : la voix de l'utilisateur n'est jamais affichée
 * (le backend la persiste, l'UI la filtre).
 */
export function buildConversationFeed(
  history: ChatMessage[],
  live: LiveVoiceTurn[],
): UnifiedMessage[] {
  const persisted = history
    .filter((m) => !(m.source === "voice" && m.voice_speaker === "user"))
    .map(toUnified);

  const persistedAgentTurns = new Set(
    persisted
      .filter((m) => m.source === "voice" && m.voiceSpeaker === "agent")
      .map((m) => turnKey(m.voiceSessionId, m.content)),
  );

  const liveAgent = live
    .filter((m) => m.source === "ai" && normalizeText(m.text).length > 0)
    .filter((m) => !persistedAgentTurns.has(turnKey(m.voiceSessionId, m.text)))
    .map(
      (m, index): UnifiedMessage => ({
        id: `live-${m.voiceSessionId ?? "voice"}-${m.timestamp}-${index}`,
        role: "assistant",
        content: m.text,
        source: "voice",
        timestamp: m.timestamp,
        voiceSpeaker: "agent",
        voiceSessionId: m.voiceSessionId,
      }),
    );

  return [...persisted, ...liveAgent].sort(
    (a, b) => a.timestamp - b.timestamp,
  );
}
