/**
 * ConversationContent — chat écrit d'une vidéo, avec dictée au micro.
 * Rendu par la route modale `app/conversation.tsx` (passer `onClose`).
 *
 * Layout :
 *   - Header
 *   - ConversationFeed (FlatList inverted)
 *   - MiniActionBar (sticky)
 *   - ConversationInput (saisie, dictée, envoi)
 *
 * Les appels vocaux ElevenLabs ont été retirés (RGPD) : le micro dicte la
 * question, transcrite par Mistral AI, et l'utilisateur l'envoie.
 */

import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  StyleSheet,
  KeyboardAvoidingView,
  Platform,
  Share,
} from "react-native";
import * as Haptics from "expo-haptics";
import type BottomSheet from "@gorhom/bottom-sheet";
import { useConversation } from "../../hooks/useConversation";
import { appendDictation } from "../../hooks/useDictation";
import { useAuthStore } from "../../stores/authStore";
import { getLimit } from "../../config/planPrivileges";
import { historyApi } from "../../services/api";
import { AnalysisSheet } from "./AnalysisSheet";
import { ConversationHeader } from "./ConversationHeader";
import { ConversationFeed } from "./ConversationFeed";
import { ConversationInput } from "./ConversationInput";
import { MiniActionBar } from "./MiniActionBar";

export interface ConversationContentProps {
  /** ID de l'analyse (sans elle, le chat est désactivé). */
  summaryId?: string;
  /** URL de la vidéo, partagée avec le titre. */
  videoUrl?: string;
  /** Logo DeepSight de l'en-tête : retour à l'accueil. */
  onHome?: () => void;
  /** Lance la dictée à l'ouverture (micro de la barre « Pose une question »). */
  startDictation?: boolean;
  /** Title affiché dans le header. */
  videoTitle: string;
  /** Channel name optionnel. */
  channelName?: string;
  /** Plateforme de la vidéo. */
  platform?: "youtube" | "tiktok" | "instagram" | "facebook";
  /** Initial favorite state (UI optimistic toggle). */
  initialFavorite?: boolean;
  /** Hub tab : burger ouvre ConversationsDrawer. Si null/absent : pas de burger. */
  onMenuPress?: () => void;
  /** Modal mode : close button. Si null/absent : pas de close. */
  onClose?: () => void;
  /**
   * Texte à pré-remplir dans l'input au mount (ex: "Explique-moi ce passage"
   * depuis PassageActionSheet). Une fois consommé, `onPrefillConsumed` est
   * appelé pour que le parent clear son état.
   */
  prefillQuery?: string | null;
  /** Callback déclenché une fois `prefillQuery` injecté dans l'input. */
  onPrefillConsumed?: () => void;
}

export const ConversationContent: React.FC<ConversationContentProps> = ({
  summaryId,
  videoUrl,
  startDictation = false,
  videoTitle,
  channelName,
  platform = "youtube",
  initialFavorite = false,
  onMenuPress,
  onClose,
  onHome,
  prefillQuery,
  onPrefillConsumed,
}) => {
  const summarySheetRef = useRef<BottomSheet | null>(null);
  const [inputText, setInputText] = useState("");
  const [isFavorite, setIsFavorite] = useState(initialFavorite);

  // Inject prefillQuery into the input draft once on mount/change, then
  // signal the parent so it can clear its URL param. Don't write again
  // afterwards — the user is free to edit or send the draft.
  useEffect(() => {
    if (prefillQuery && prefillQuery.length > 0) {
      setInputText(prefillQuery);
      onPrefillConsumed?.();
    }
  }, [prefillQuery, onPrefillConsumed]);

  const conv = useConversation({ summaryId });

  const handleSend = useCallback(() => {
    const text = inputText.trim();
    if (!text || conv.isLoading || !conv.canSendText) return;
    Haptics.selectionAsync().catch(() => {});
    setInputText("");
    conv.sendMessage(text);
  }, [inputText, conv]);

  const handleDictated = useCallback((text: string) => {
    setInputText((draft) => appendDictation(draft, text));
  }, []);

  const handleSuggestion = useCallback(
    (q: string) => {
      Haptics.selectionAsync().catch(() => {});
      conv.sendMessage(q);
    },
    [conv],
  );

  // ─── Mini action bar callbacks ───
  const handleToggleFavorite = useCallback(async () => {
    if (!conv.summaryId) return;
    try {
      Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light).catch(() => {});
      await historyApi.toggleFavorite(conv.summaryId);
      setIsFavorite((p) => !p);
    } catch {
      /* silent fail */
    }
  }, [conv.summaryId]);

  const handleShare = useCallback(async () => {
    try {
      await Share.share({
        message: `${videoTitle} — Analysé avec DeepSight`,
        url: videoUrl || "",
      });
    } catch {
      /* silent fail */
    }
  }, [videoTitle, videoUrl]);

  const handleShowSummary = useCallback(() => {
    if (!conv.summaryId) return;
    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium).catch(() => {});
    summarySheetRef.current?.expand();
  }, [conv.summaryId]);

  const handleCloseSummary = useCallback(() => {
    summarySheetRef.current?.close();
  }, []);

  // ─── Quota label ───
  // Limite de questions par vidéo selon le plan (Free 5, Pro 25, Expert/unlimited
  // illimité).
  const userPlan = useAuthStore((s) => s.user?.plan);
  const questionLimit = getLimit(userPlan, "chatQuestionsPerVideo");
  const userMessageCount = conv.messages.filter(
    (m) => m.role === "user",
  ).length;
  const quotaText =
    questionLimit > 0
      ? `${userMessageCount}/${questionLimit} questions`
      : `${userMessageCount} question${userMessageCount > 1 ? "s" : ""}`;

  return (
    <>
      <ConversationHeader
        videoTitle={videoTitle}
        channelName={channelName}
        platform={platform}
        onMenuPress={onMenuPress}
        onClose={onClose}
        onHome={onHome}
      />

      <KeyboardAvoidingView
        style={styles.flex}
        behavior={Platform.OS === "ios" ? "padding" : undefined}
        keyboardVerticalOffset={0}
      >
        <ConversationFeed
          messages={conv.messages}
          isLoading={conv.isLoading}
          onSuggestionPress={handleSuggestion}
        />

        <MiniActionBar
          isFavorite={isFavorite}
          canShowSummary={Boolean(conv.summaryId)}
          onShowSummary={handleShowSummary}
          onToggleFavorite={handleToggleFavorite}
          onShare={handleShare}
        />

        <ConversationInput
          inputText={inputText}
          setInputText={setInputText}
          onSend={handleSend}
          onDictated={handleDictated}
          startDictation={startDictation && conv.canSendText}
          isLoading={conv.isLoading}
          quotaText={quotaText}
          textDisabled={!conv.canSendText}
        />
      </KeyboardAvoidingView>

      <AnalysisSheet
        ref={summarySheetRef}
        summaryId={conv.summaryId ?? null}
        onClose={handleCloseSummary}
      />
    </>
  );
};

const styles = StyleSheet.create({
  flex: {
    flex: 1,
  },
});

export default ConversationContent;
