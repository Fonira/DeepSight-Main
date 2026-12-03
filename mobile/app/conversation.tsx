/**
 * mobile/app/conversation.tsx — chat d'une vidéo (remplace l'onglet Hub).
 *
 * Route modale plein écran, ouverte depuis l'écran d'analyse (« Pose une
 * question », micro), un passage surligné ou le partage (repli Quick Chat).
 *
 * Paramètres (voir `conversationRoute` dans src/utils/appRoutes.ts) :
 *   - summaryId : analyse concernée
 *   - dictate   : "1" pour lancer la dictée à l'ouverture
 *   - prefill   : texte pré-rempli dans la saisie
 *   - title     : titre affiché tant que l'analyse n'est pas chargée
 */

import React, { useCallback, useState } from "react";
import { View, StyleSheet } from "react-native";
import { useLocalSearchParams, useRouter, useSegments } from "expo-router";
import { goHome } from "@/utils/goHome";
import { useQuery } from "@tanstack/react-query";
import { ConversationContent } from "@/components/conversation";
import { useTheme } from "@/contexts/ThemeContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { videoApi } from "@/services/api";

export default function ConversationRouteScreen() {
  const params = useLocalSearchParams<{
    summaryId?: string;
    dictate?: string;
    prefill?: string;
    title?: string;
  }>();
  const router = useRouter();
  const { colors } = useTheme();
  const { tr } = useLanguage();

  const summaryId = params.summaryId ? String(params.summaryId) : undefined;
  const startDictation = params.dictate === "1";

  // Lu une seule fois : l'utilisateur peut ensuite modifier le brouillon.
  const [prefill, setPrefill] = useState<string | null>(
    params.prefill ? String(params.prefill) : null,
  );
  const handlePrefillConsumed = useCallback(() => setPrefill(null), []);

  // Même clé que l'écran d'analyse : titre et chaîne sont déjà en cache
  // quand on vient de l'analyse.
  const { data: summary } = useQuery({
    queryKey: ["summary", summaryId],
    queryFn: () => videoApi.getSummary(summaryId as string),
    enabled: Boolean(summaryId),
    staleTime: 60_000,
  });

  const handleClose = useCallback(() => {
    if (router.canGoBack()) router.back();
    else router.replace("/(tabs)");
  }, [router]);

  // Logo DeepSight : ferme la conversation et affiche l'accueil.
  const segments = useSegments();
  const handleHome = useCallback(() => goHome(segments), [segments]);

  const title =
    summary?.title ||
    (params.title ? String(params.title) : tr("Conversation", "Conversation"));
  const platform =
    summary?.platform === "tiktok" ||
    summary?.platform === "instagram" ||
    summary?.platform === "facebook"
      ? summary.platform
      : "youtube";

  return (
    <View style={[styles.root, { backgroundColor: colors.bgPrimary }]}>
      <ConversationContent
        summaryId={summaryId}
        startDictation={startDictation}
        videoTitle={title}
        channelName={summary?.channel}
        platform={platform}
        initialFavorite={summary?.isFavorite ?? false}
        onClose={handleClose}
        onHome={handleHome}
        prefillQuery={prefill}
        onPrefillConsumed={handlePrefillConsumed}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  root: {
    flex: 1,
  },
});
