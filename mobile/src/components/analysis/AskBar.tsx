/**
 * AskBar — barre « Pose une question » en bas de l'écran d'analyse.
 *
 * Remplace l'onglet Chat (qui renvoyait au Hub) et le bouton vocal flottant :
 *   - la zone de texte ouvre le chat de la vidéo (route /conversation) ;
 *   - le micro ouvre le chat et lance la dictée : la question est transcrite
 *     par Mistral AI, puis l'utilisateur la relit et l'envoie.
 */

import React, { useCallback } from "react";
import { View, Text, Pressable, StyleSheet } from "react-native";
import { Ionicons } from "@expo/vector-icons";
import { useRouter } from "expo-router";
import * as Haptics from "expo-haptics";
import { useTheme } from "@/contexts/ThemeContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { conversationRoute } from "@/utils/appRoutes";
import { sp, borderRadius } from "@/theme/spacing";
import { fontFamily, fontSize } from "@/theme/typography";
import { palette } from "@/theme/colors";

/** Hauteur de la barre (marges comprises), pour placer ce qui flotte au-dessus. */
export const ASK_BAR_HEIGHT = 60;

interface AskBarProps {
  summaryId: string;
  videoTitle?: string;
}

export const AskBar: React.FC<AskBarProps> = ({ summaryId, videoTitle }) => {
  const router = useRouter();
  const { colors } = useTheme();
  const { tr } = useLanguage();

  const openChat = useCallback(() => {
    Haptics.selectionAsync().catch(() => {});
    router.push(conversationRoute(summaryId, { title: videoTitle }) as never);
  }, [router, summaryId, videoTitle]);

  const openDictation = useCallback(() => {
    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium).catch(() => {});
    router.push(
      conversationRoute(summaryId, {
        dictate: true,
        title: videoTitle,
      }) as never,
    );
  }, [router, summaryId, videoTitle]);

  return (
    <View style={styles.row}>
      <Pressable
        onPress={openChat}
        style={({ pressed }) => [
          styles.pill,
          {
            backgroundColor: colors.bgElevated,
            borderColor: colors.border,
            opacity: pressed ? 0.85 : 1,
          },
        ]}
        accessibilityRole="button"
        accessibilityLabel={tr(
          "Poser une question sur cette vidéo",
          "Ask a question about this video",
        )}
        testID="ask-bar-chat"
      >
        <Ionicons
          name="chatbubble-ellipses-outline"
          size={18}
          color={colors.textTertiary}
        />
        <Text
          style={[styles.placeholder, { color: colors.textTertiary }]}
          numberOfLines={1}
        >
          {tr(
            "Pose une question sur cette vidéo…",
            "Ask a question about this video…",
          )}
        </Text>
      </Pressable>
      <Pressable
        onPress={openDictation}
        style={({ pressed }) => [
          styles.mic,
          { backgroundColor: palette.gold, opacity: pressed ? 0.85 : 1 },
        ]}
        accessibilityRole="button"
        accessibilityLabel={tr(
          "Dicter une question sur cette vidéo",
          "Dictate a question about this video",
        )}
        testID="ask-bar-dictate"
      >
        <Ionicons name="mic" size={20} color="#ffffff" />
      </Pressable>
    </View>
  );
};

const styles = StyleSheet.create({
  row: {
    flexDirection: "row",
    alignItems: "center",
    gap: sp.sm,
    marginHorizontal: sp.lg,
    marginBottom: sp.sm,
    height: ASK_BAR_HEIGHT - sp.sm,
  },
  pill: {
    flex: 1,
    height: 44,
    flexDirection: "row",
    alignItems: "center",
    gap: sp.sm,
    paddingHorizontal: sp.lg,
    borderRadius: borderRadius.full,
    borderWidth: 1,
  },
  placeholder: {
    flex: 1,
    fontFamily: fontFamily.body,
    fontSize: fontSize.sm,
  },
  mic: {
    width: 44,
    height: 44,
    borderRadius: 22,
    alignItems: "center",
    justifyContent: "center",
  },
});

export default AskBar;
