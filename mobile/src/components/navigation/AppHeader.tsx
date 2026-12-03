/**
 * En-tête commun des écrans de l'app.
 *
 *   [←] [logo DeepSight] Titre……………… [actions]
 *
 * - Le logo DeepSight, en haut à gauche de chaque écran, ramène à l'accueil.
 * - `showBack` (sous-pages : analyse, révision, abonnement, conversation…)
 *   ajoute la flèche de retour vers la page précédente.
 * - `right` : actions de l'écran (recherche, export, Paramètres…).
 */

import React, { useCallback } from "react";
import {
  View,
  Text,
  Pressable,
  StyleSheet,
  type StyleProp,
  type ViewStyle,
} from "react-native";
import { Image } from "expo-image";
import { Ionicons } from "@expo/vector-icons";
import { useRouter, useSegments } from "expo-router";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { haptics } from "@/utils/haptics";
import { useTheme } from "@/contexts/ThemeContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { goHome } from "@/utils/goHome";
import { sp, borderRadius } from "@/theme/spacing";
import { fontFamily, fontSize } from "@/theme/typography";

const DEEPSIGHT_LOGO = require("../../../assets/images/deepsight-logo.png");

export const APP_HEADER_HEIGHT = 48;

interface AppHeaderProps {
  title?: string;
  /** Sous-page : flèche de retour vers la page précédente. */
  showBack?: boolean;
  /** Retour personnalisé (sinon : page précédente, ou l'accueil). */
  onBack?: () => void;
  /** Actions à droite. */
  right?: React.ReactNode;
  /** Nom « DeepSight » à côté du logo (accueil). */
  showWordmark?: boolean;
  /** Ajoute la marge de l'encoche. Défaut : oui. */
  safeTop?: boolean;
  /** Couleur des icônes et du titre (écrans à fond fixe). */
  tintColor?: string;
  style?: StyleProp<ViewStyle>;
  testID?: string;
}

export const AppHeader: React.FC<AppHeaderProps> = ({
  title,
  showBack = false,
  onBack,
  right,
  showWordmark = false,
  safeTop = true,
  tintColor,
  style,
  testID = "app-header",
}) => {
  const router = useRouter();
  const segments = useSegments();
  const insets = useSafeAreaInsets();
  const { colors } = useTheme();
  const { tr } = useLanguage();
  const color = tintColor ?? colors.textPrimary;

  const handleBack = useCallback(() => {
    void haptics.selection();
    if (onBack) {
      onBack();
      return;
    }
    if (router.canGoBack()) router.back();
    else goHome(segments);
  }, [onBack, router, segments]);

  const handleLogo = useCallback(() => {
    void haptics.selection();
    goHome(segments);
  }, [segments]);

  return (
    <View
      style={[
        styles.container,
        { paddingTop: (safeTop ? insets.top : 0) + sp.xs },
        style,
      ]}
      testID={testID}
    >
      {showBack ? (
        <Pressable
          onPress={handleBack}
          style={styles.iconButton}
          hitSlop={8}
          accessibilityRole="button"
          accessibilityLabel={tr("Retour", "Back")}
          testID="app-header-back"
        >
          <Ionicons name="arrow-back" size={24} color={color} />
        </Pressable>
      ) : null}

      <Pressable
        onPress={handleLogo}
        style={[styles.logoButton, !showBack && styles.logoButtonFirst]}
        hitSlop={6}
        accessibilityRole="button"
        accessibilityLabel={tr(
          "DeepSight — retour à l'accueil",
          "DeepSight — back to home",
        )}
        testID="app-header-logo"
      >
        <Image
          source={DEEPSIGHT_LOGO}
          style={styles.logo}
          contentFit="cover"
          accessible={false}
        />
        {showWordmark ? (
          <Text style={[styles.wordmark, { color }]} numberOfLines={1}>
            DeepSight
          </Text>
        ) : null}
      </Pressable>

      <View style={styles.titleBox}>
        {title ? (
          <Text
            style={[styles.title, { color }]}
            numberOfLines={1}
            accessibilityRole="header"
          >
            {title}
          </Text>
        ) : null}
      </View>

      {right ? <View style={styles.right}>{right}</View> : null}
    </View>
  );
};

/** Bouton « Paramètres » (roue dentée) : ouvre le profil et les réglages. */
export const SettingsButton: React.FC = () => {
  const router = useRouter();
  const { colors } = useTheme();
  const { tr } = useLanguage();
  return (
    <Pressable
      onPress={() => {
        void haptics.selection();
        router.navigate("/(tabs)/profile");
      }}
      style={({ pressed }) => [
        styles.settingsButton,
        {
          backgroundColor: colors.bgElevated,
          borderColor: colors.border,
          opacity: pressed ? 0.8 : 1,
        },
      ]}
      hitSlop={6}
      accessibilityRole="button"
      accessibilityLabel={tr("Paramètres et profil", "Settings and profile")}
      testID="settings-button"
    >
      <Ionicons name="settings-outline" size={18} color={colors.textPrimary} />
      <Text style={[styles.settingsText, { color: colors.textPrimary }]}>
        {tr("Paramètres", "Settings")}
      </Text>
    </Pressable>
  );
};

/** Icône d'action d'en-tête (recherche, export…). */
export const HeaderIconButton: React.FC<{
  icon: keyof typeof Ionicons.glyphMap;
  onPress: () => void;
  accessibilityLabel: string;
  color?: string;
  testID?: string;
}> = ({ icon, onPress, accessibilityLabel, color, testID }) => {
  const { colors } = useTheme();
  return (
    <Pressable
      onPress={onPress}
      style={styles.iconButton}
      hitSlop={6}
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel}
      testID={testID}
    >
      <Ionicons name={icon} size={22} color={color ?? colors.textSecondary} />
    </Pressable>
  );
};

const styles = StyleSheet.create({
  container: {
    flexDirection: "row",
    alignItems: "center",
    minHeight: APP_HEADER_HEIGHT,
    paddingHorizontal: sp.sm,
    paddingBottom: sp.xs,
  },
  iconButton: {
    width: 40,
    height: 40,
    alignItems: "center",
    justifyContent: "center",
  },
  logoButton: {
    flexDirection: "row",
    alignItems: "center",
    gap: sp.sm,
    paddingVertical: sp.xs,
    paddingRight: sp.xs,
  },
  logoButtonFirst: {
    paddingLeft: sp.sm,
  },
  logo: {
    width: 30,
    height: 30,
    borderRadius: borderRadius.md,
  },
  wordmark: {
    fontFamily: fontFamily.display,
    fontSize: fontSize.xl,
  },
  titleBox: {
    flex: 1,
    marginLeft: sp.sm,
  },
  title: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.lg,
  },
  right: {
    flexDirection: "row",
    alignItems: "center",
  },
  settingsButton: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    paddingVertical: 7,
    paddingHorizontal: sp.md,
    borderRadius: borderRadius.full,
    borderWidth: 1,
    marginRight: sp.xs,
  },
  settingsText: {
    fontFamily: fontFamily.bodyMedium,
    fontSize: fontSize.sm,
  },
});

export default AppHeader;
