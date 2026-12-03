/**
 * conversationFeed — fil du chat d'une vidéo (logique pure, testable).
 *
 * Le backend renvoie l'historique complet. Il peut contenir les tours
 * d'anciens appels vocaux (`source='voice'`, avant décembre 2026) : les
 * répliques de l'agent restent affichées, la voix transcrite de l'utilisateur
 * ne l'a jamais été et ne l'est toujours pas.
 */

import type { ChatMessage } from "../types";

/**
 * UnifiedMessage — message normalisé pour le fil.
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

/**
 * Date serveur → ms epoch. Le backend écrit `datetime.utcnow().isoformat()`,
 * sans fuseau : sans le `Z`, Hermes la lirait en heure locale.
 */
export function parseServerTimestamp(value: string | undefined | null): number {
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

/** Fil du chat, trié par date ; sans la voix transcrite de l'utilisateur. */
export function buildConversationFeed(
  history: ChatMessage[],
): UnifiedMessage[] {
  return history
    .filter((m) => !(m.source === "voice" && m.voice_speaker === "user"))
    .map(toUnified)
    .sort((a, b) => a.timestamp - b.timestamp);
}
