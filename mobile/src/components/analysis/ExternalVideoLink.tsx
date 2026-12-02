/**
 * ExternalVideoLink — à la place du lecteur pour Instagram et Facebook (pas
 * de lecteur intégré) : ouvre la vidéo dans l'app ou le site d'origine.
 */

import React, { useCallback } from "react";
import { Pressable, Text, StyleSheet, Linking } from "react-native";
import { Ionicons } from "@expo/vector-icons";
import { useTheme } from "@/contexts/ThemeContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { platformDisplay } from "@/constants/platforms";
import { sp, borderRadius } from "@/theme/spacing";
import { fontFamily, fontSize } from "@/theme/typography";

interface ExternalVideoLinkProps {
  platform: string;
  url: string;
}

export const ExternalVideoLink: React.FC<ExternalVideoLinkProps> = ({
  platform,
  url,
}) => {
  const { colors } = useTheme();
  const { tr } = useLanguage();
  const display = platformDisplay(platform);

  const open = useCallback(() => {
    Linking.openURL(url).catch(() => {});
  }, [url]);

  return (
    <Pressable
      onPress={open}
      style={({ pressed }) => [
        styles.link,
        {
          borderColor: display.color + "55",
          backgroundColor: display.color + "14",
          opacity: pressed ? 0.85 : 1,
        },
      ]}
      accessibilityRole="link"
      testID="external-video-link"
    >
      <Ionicons name={display.icon} size={18} color={display.color} />
      <Text style={[styles.text, { color: colors.textPrimary }]}>
        {tr(`Voir sur ${display.label}`, `Watch on ${display.label}`)}
      </Text>
      <Ionicons name="open-outline" size={16} color={colors.textTertiary} />
    </Pressable>
  );
};

const styles = StyleSheet.create({
  link: {
    flexDirection: "row",
    alignItems: "center",
    gap: sp.sm,
    marginHorizontal: sp.lg,
    marginBottom: sp.sm,
    paddingVertical: sp.sm,
    paddingHorizontal: sp.md,
    borderRadius: borderRadius.md,
    borderWidth: 1,
    alignSelf: "flex-start",
  },
  text: {
    fontFamily: fontFamily.bodyMedium,
    fontSize: fontSize.sm,
  },
});

export default ExternalVideoLink;
