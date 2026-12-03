/**
 * ShareTipCard — astuce de l'accueil : lancer une analyse depuis le bouton
 * « Partager » des apps vidéo. Masquable (mémorisé dans AsyncStorage).
 */

import React, { useCallback, useEffect, useState } from "react";
import { View, Text, Pressable, StyleSheet } from "react-native";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { Ionicons } from "@expo/vector-icons";
import { useTheme } from "@/contexts/ThemeContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { supportedPlatformsText } from "@/constants/platforms";
import { sp, borderRadius } from "@/theme/spacing";
import { fontFamily, fontSize } from "@/theme/typography";
import { palette } from "@/theme/colors";

export const SHARE_TIP_DISMISSED_KEY = "deepsight_share_tip_dismissed";

export const ShareTipCard: React.FC = () => {
  const { colors } = useTheme();
  const { tr } = useLanguage();
  // null tant que le flag n'est pas lu : rien n'est affiché (pas de flash).
  const [dismissed, setDismissed] = useState<boolean | null>(null);

  useEffect(() => {
    let active = true;
    AsyncStorage.getItem(SHARE_TIP_DISMISSED_KEY)
      .then((value) => {
        if (active) setDismissed(value === "1");
      })
      .catch(() => {
        if (active) setDismissed(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const handleDismiss = useCallback(() => {
    setDismissed(true);
    AsyncStorage.setItem(SHARE_TIP_DISMISSED_KEY, "1").catch(() => {});
  }, []);

  if (dismissed !== false) return null;

  return (
    <View
      style={[
        styles.card,
        {
          backgroundColor: palette.gold + "12",
          borderColor: palette.gold + "40",
        },
      ]}
      testID="share-tip-card"
    >
      <View style={[styles.icon, { backgroundColor: palette.gold + "26" }]}>
        <Ionicons name="share-outline" size={20} color={palette.gold} />
      </View>
      <View style={styles.text}>
        <Text style={[styles.title, { color: colors.textPrimary }]}>
          {tr(
            "Encore plus rapide : le bouton Partager",
            "Even faster: the Share button",
          )}
        </Text>
        <Text style={[styles.body, { color: colors.textSecondary }]}>
          {tr(
            `Dans ${supportedPlatformsText(tr)}, appuie sur « Partager » puis sur DeepSight : l'analyse démarre toute seule.`,
            `In ${supportedPlatformsText(tr)}, tap “Share” then DeepSight: the analysis starts on its own.`,
          )}
        </Text>
      </View>
      <Pressable
        onPress={handleDismiss}
        hitSlop={10}
        accessibilityRole="button"
        accessibilityLabel={tr("Masquer l'astuce", "Hide the tip")}
        testID="share-tip-dismiss"
      >
        <Ionicons name="close" size={18} color={colors.textTertiary} />
      </Pressable>
    </View>
  );
};

const styles = StyleSheet.create({
  card: {
    flexDirection: "row",
    alignItems: "flex-start",
    gap: sp.md,
    padding: sp.md,
    borderRadius: borderRadius.lg,
    borderWidth: 1,
  },
  icon: {
    width: 36,
    height: 36,
    borderRadius: 18,
    alignItems: "center",
    justifyContent: "center",
  },
  text: {
    flex: 1,
    gap: 2,
  },
  title: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.sm,
  },
  body: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.xs,
    lineHeight: fontSize.xs * 1.45,
  },
});

export default ShareTipCard;
