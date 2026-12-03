/**
 * LegalNotice — « En continuant, tu acceptes les conditions d'utilisation et
 * la politique de confidentialité », avec les deux liens.
 *
 * Affiché sous les boutons de connexion : il couvre aussi la connexion via
 * Google, Apple ou Facebook, qui crée un compte sans passer par l'inscription.
 */

import React from "react";
import { Linking, StyleSheet, Text } from "react-native";

import { useTheme } from "@/contexts/ThemeContext";
import { LEGAL_LINKS } from "@/constants/legal";
import { fontFamily, fontSize } from "@/theme/typography";
import { palette } from "@/theme/colors";

export const LegalNotice: React.FC<{ prefix?: string }> = ({
  prefix = "En continuant, tu acceptes les",
}) => {
  const { colors } = useTheme();
  return (
    <Text
      style={[styles.text, { color: colors.textTertiary }]}
      testID="legal-notice"
    >
      {prefix}{" "}
      <Text
        style={styles.link}
        onPress={() => void Linking.openURL(LEGAL_LINKS.terms)}
        accessibilityRole="link"
        testID="legal-notice-terms"
      >
        conditions d'utilisation
      </Text>{" "}
      et la{" "}
      <Text
        style={styles.link}
        onPress={() => void Linking.openURL(LEGAL_LINKS.privacy)}
        accessibilityRole="link"
        testID="legal-notice-privacy"
      >
        politique de confidentialité
      </Text>
      .
    </Text>
  );
};

const styles = StyleSheet.create({
  text: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.xs,
    textAlign: "center",
    lineHeight: 18,
  },
  link: {
    color: palette.indigo,
    textDecorationLine: "underline",
  },
});

export default LegalNotice;
