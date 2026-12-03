/**
 * useConversation — chat écrit d'une vidéo (route modale /conversation).
 *
 * Charge l'historique de l'analyse (GET /api/chat/history/{summary_id}) et
 * envoie les questions. Les appels vocaux ElevenLabs ont été retirés : la voix
 * passe désormais par la dictée, qui remplit le champ de saisie. L'historique
 * peut encore contenir les répliques d'anciens appels, affichées comme des
 * messages (voir conversationFeed).
 */

import { useCallback, useEffect, useMemo, useRef } from "react";
import { useChat } from "./useChat";
import { buildConversationFeed, type UnifiedMessage } from "./conversationFeed";

export type { UnifiedMessage } from "./conversationFeed";

interface ConversationInput {
  /** ID de l'analyse : sans elle, pas de chat. */
  summaryId?: string;
}

export function useConversation(input: ConversationInput) {
  const summaryId = input.summaryId || null;
  const chat = useChat(summaryId ?? "");

  const messages = useMemo<UnifiedMessage[]>(
    () => buildConversationFeed(chat.messages),
    [chat.messages],
  );

  // Charge l'historique une fois par analyse.
  const loadedSummaryIdRef = useRef<string | null>(null);
  useEffect(() => {
    if (summaryId && loadedSummaryIdRef.current !== summaryId) {
      loadedSummaryIdRef.current = summaryId;
      chat.loadHistory();
    }
  }, [summaryId, chat]);

  const { sendMessage: sendChatMessage } = chat;
  const sendMessage = useCallback(
    (text: string) => {
      if (summaryId) sendChatMessage(text);
    },
    [summaryId, sendChatMessage],
  );

  return {
    messages,
    summaryId,
    sendMessage,
    isLoading: chat.isLoading,
    canSendText: Boolean(summaryId),
  };
}
