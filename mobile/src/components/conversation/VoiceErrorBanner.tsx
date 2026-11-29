/**
 * VoiceErrorBanner — raison d'un appel vocal qui n'a pas démarré ou a coupé.
 *
 * Sans lui, un refus de l'API (quota, plan, service), un micro refusé ou une
 * connexion LiveKit ratée ramenaient l'écran au repos sans rien afficher.
 */

import React from "react";
import { Pressable, StyleSheet, Text } from "react-native";
import Animated, { FadeInDown, FadeOut } from "react-native-reanimated";
import { Ionicons } from "@expo/vector-icons";
import { useTheme } from "../../contexts/ThemeContext";
import { sp, borderRadius } from "../../theme/spacing";
import { fontFamily, fontSize } from "../../theme/typography";
import { palette } from "../../theme/colors";

interface VoiceErrorBannerProps {
  message: string;
  onDismiss: () => void;
}

export const VoiceErrorBanner: React.FC<VoiceErrorBannerProps> = ({
  message,
  onDismiss,
}) => {
  const { colors } = useTheme();

  return (
    <Animated.View
      entering={FadeInDown.duration(250)}
      exiting={FadeOut.duration(200)}
      testID="voice-error-banner"
      accessibilityRole="alert"
      style={styles.container}
    >
      <Ionicons name="alert-circle-outline" size={18} color={palette.red} />
      <Text style={[styles.message, { color: colors.textPrimary }]}>
        {message}
      </Text>
      <Pressable
        onPress={onDismiss}
        hitSlop={12}
        accessibilityRole="button"
        accessibilityLabel="Masquer l'erreur"
        testID="voice-error-dismiss"
      >
        <Ionicons name="close" size={18} color={colors.textMuted} />
      </Pressable>
    </Animated.View>
  );
};

const styles = StyleSheet.create({
  container: {
    flexDirection: "row",
    alignItems: "flex-start",
    gap: sp.sm,
    paddingHorizontal: sp.lg,
    paddingVertical: sp.md,
    marginHorizontal: sp.lg,
    marginVertical: sp.xs,
    borderRadius: borderRadius.lg,
    borderWidth: 1,
    backgroundColor: "rgba(239,68,68,0.10)",
    borderColor: "rgba(239,68,68,0.35)",
  },
  message: {
    flex: 1,
    fontFamily: fontFamily.body,
    fontSize: fontSize.sm,
    lineHeight: 20,
  },
});

export default VoiceErrorBanner;
