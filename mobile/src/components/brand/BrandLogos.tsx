/**
 * Logos des plateformes et des partenaires de DeepSight.
 *
 * - `PlatformLogoRow` : les 4 plateformes qu'on peut analyser (YouTube,
 *   TikTok, Instagram, Facebook), logo au-dessus du nom.
 * - `PoweredByRow` : « Propulsé par » Mistral AI · Tournesol.
 *
 * Instagram et Facebook sont dessinés en SVG (tracés Simple Icons, CC0) aux
 * couleurs officielles : dégradé Instagram, bleu Facebook #0866FF avec le
 * « f » blanc. YouTube et TikTok gardent les PNG officiels déjà utilisés.
 */

import React from "react";
import {
  View,
  Text,
  StyleSheet,
  type StyleProp,
  type ViewStyle,
} from "react-native";
import { Image } from "expo-image";
import Svg, {
  Circle,
  Defs,
  Path,
  RadialGradient,
  Stop,
} from "react-native-svg";
import { useTheme } from "@/contexts/ThemeContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { sp } from "@/theme/spacing";
import { fontFamily, fontSize } from "@/theme/typography";

const YOUTUBE_ICON = require("@/assets/platforms/youtube-icon-red.png");
const TIKTOK_NOTE = require("@/assets/platforms/tiktok-note-color.png");
const MISTRAL_LOGO = require("@/assets/platforms/mistral-logo-white.png");
const TOURNESOL_LOGO = require("@/assets/platforms/tournesol-logo.png");

export type BrandPlatform = "youtube" | "tiktok" | "instagram" | "facebook";

const INSTAGRAM_PATH =
  "M7.0301.084c-1.2768.0602-2.1487.264-2.911.5634-.7888.3075-1.4575.72-2.1228 1.3877-.6652.6677-1.075 1.3368-1.3802 2.127-.2954.7638-.4956 1.6365-.552 2.914-.0564 1.2775-.0689 1.6882-.0626 4.947.0062 3.2586.0206 3.6671.0825 4.9473.061 1.2765.264 2.1482.5635 2.9107.308.7889.72 1.4573 1.388 2.1228.6679.6655 1.3365 1.0743 2.1285 1.38.7632.295 1.6361.4961 2.9134.552 1.2773.056 1.6884.069 4.9462.0627 3.2578-.0062 3.668-.0207 4.9478-.0814 1.28-.0607 2.147-.2652 2.9098-.5633.7889-.3086 1.4578-.72 2.1228-1.3881.665-.6682 1.0745-1.3378 1.3795-2.1284.2957-.7632.4966-1.636.552-2.9124.056-1.2809.0692-1.6898.063-4.948-.0063-3.2583-.021-3.6668-.0817-4.9465-.0607-1.2797-.264-2.1487-.5633-2.9117-.3084-.7889-.72-1.4568-1.3876-2.1228C21.2982 1.33 20.628.9208 19.8378.6165 19.074.321 18.2017.1197 16.9244.0645 15.6471.0093 15.236-.005 11.977.0014 8.718.0076 8.31.0215 7.0301.0839m.1402 21.6932c-1.17-.0509-1.8053-.2453-2.2287-.408-.5606-.216-.96-.4771-1.3819-.895-.422-.4178-.6811-.8186-.9-1.378-.1644-.4234-.3624-1.058-.4171-2.228-.0595-1.2645-.072-1.6442-.079-4.848-.007-3.2037.0053-3.583.0607-4.848.05-1.169.2456-1.805.408-2.2282.216-.5613.4762-.96.895-1.3816.4188-.4217.8184-.6814 1.3783-.9003.423-.1651 1.0575-.3614 2.227-.4171 1.2655-.06 1.6447-.072 4.848-.079 3.2033-.007 3.5835.005 4.8495.0608 1.169.0508 1.8053.2445 2.228.408.5608.216.96.4754 1.3816.895.4217.4194.6816.8176.9005 1.3787.1653.4217.3617 1.056.4169 2.2263.0602 1.2655.0739 1.645.0796 4.848.0058 3.203-.0055 3.5834-.061 4.848-.051 1.17-.245 1.8055-.408 2.2294-.216.5604-.4763.96-.8954 1.3814-.419.4215-.8181.6811-1.3783.9-.4224.1649-1.0577.3617-2.2262.4174-1.2656.0595-1.6448.072-4.8493.079-3.2045.007-3.5825-.006-4.848-.0608M16.953 5.5864A1.44 1.44 0 1 0 18.39 4.144a1.44 1.44 0 0 0-1.437 1.4424M5.8385 12.012c.0067 3.4032 2.7706 6.1557 6.173 6.1493 3.4026-.0065 6.157-2.7701 6.1506-6.1733-.0065-3.4032-2.771-6.1565-6.174-6.1498-3.403.0067-6.156 2.771-6.1496 6.1738M8 12.0077a4 4 0 1 1 4.008 3.9921A3.9996 3.9996 0 0 1 8 12.0077";

const FACEBOOK_PATH =
  "M9.101 23.691v-7.98H6.627v-3.667h2.474v-1.58c0-4.085 1.848-5.978 5.858-5.978.401 0 .955.042 1.468.103a8.68 8.68 0 0 1 1.141.195v3.325a8.623 8.623 0 0 0-.653-.036 26.805 26.805 0 0 0-.733-.009c-.707 0-1.259.096-1.675.309a1.686 1.686 0 0 0-.679.622c-.258.42-.374.995-.374 1.752v1.297h3.919l-.386 2.103-.287 1.564h-3.246v8.245C19.396 23.238 24 18.179 24 12.044c0-6.627-5.373-12-12-12s-12 5.373-12 12c0 5.628 3.874 10.35 9.101 11.647Z";

export const FACEBOOK_BLUE = "#0866FF";

/** Logo Instagram (glyphe) au dégradé officiel. */
export const InstagramGlyph: React.FC<{ size?: number }> = ({ size = 24 }) => (
  <Svg width={size} height={size} viewBox="0 0 24 24" accessible={false}>
    <Defs>
      <RadialGradient
        id="deepsightInstagramGradient"
        cx="6"
        cy="25"
        r="28"
        gradientUnits="userSpaceOnUse"
      >
        <Stop offset="0" stopColor="#FED576" />
        <Stop offset="0.26" stopColor="#F47133" />
        <Stop offset="0.61" stopColor="#BC3081" />
        <Stop offset="1" stopColor="#4C63D2" />
      </RadialGradient>
    </Defs>
    <Path d={INSTAGRAM_PATH} fill="url(#deepsightInstagramGradient)" />
  </Svg>
);

/** Logo Facebook : rond bleu, « f » blanc. */
export const FacebookGlyph: React.FC<{ size?: number }> = ({ size = 24 }) => (
  <Svg width={size} height={size} viewBox="0 0 24 24" accessible={false}>
    {/* Fond blanc sous le « f » découpé dans le tracé. */}
    <Circle cx="12" cy="12.044" r="11.6" fill="#FFFFFF" />
    <Path d={FACEBOOK_PATH} fill={FACEBOOK_BLUE} />
  </Svg>
);

/** Logo d'une plateforme dans un carré de `size` points. */
export const PlatformLogo: React.FC<{
  platform: BrandPlatform;
  size?: number;
}> = ({ platform, size = 24 }) => {
  switch (platform) {
    case "instagram":
      return <InstagramGlyph size={size} />;
    case "facebook":
      return <FacebookGlyph size={size} />;
    case "tiktok":
      return (
        <Image
          source={TIKTOK_NOTE}
          style={{ width: size, height: size }}
          contentFit="contain"
          accessible={false}
        />
      );
    case "youtube":
    default:
      // Le bouton play YouTube est plus large que haut (16:11).
      return (
        <Image
          source={YOUTUBE_ICON}
          style={{ width: Math.round(size * 1.3), height: size }}
          contentFit="contain"
          accessible={false}
        />
      );
  }
};

export const BRAND_PLATFORMS: ReadonlyArray<{
  id: BrandPlatform;
  label: string;
}> = [
  { id: "youtube", label: "YouTube" },
  { id: "tiktok", label: "TikTok" },
  { id: "instagram", label: "Instagram" },
  { id: "facebook", label: "Facebook" },
];

interface PlatformLogoRowProps {
  /** Taille des logos (points). */
  size?: number;
  style?: StyleProp<ViewStyle>;
}

/** Les 4 plateformes qu'on peut analyser, logo au-dessus du nom. */
export const PlatformLogoRow: React.FC<PlatformLogoRowProps> = ({
  size = 26,
  style,
}) => {
  const { colors } = useTheme();
  const { tr } = useLanguage();
  return (
    <View
      style={[styles.platformRow, style]}
      accessible
      accessibilityRole="text"
      accessibilityLabel={tr(
        "Vidéos YouTube, TikTok, Instagram et Facebook",
        "YouTube, TikTok, Instagram and Facebook videos",
      )}
      testID="platform-logo-row"
    >
      {BRAND_PLATFORMS.map(({ id, label }) => (
        <View key={id} style={styles.platformItem}>
          <View style={[styles.platformLogoBox, { height: size }]}>
            <PlatformLogo platform={id} size={size} />
          </View>
          <Text
            style={[styles.platformLabel, { color: colors.textSecondary }]}
            numberOfLines={1}
          >
            {label}
          </Text>
        </View>
      ))}
    </View>
  );
};

/** « Propulsé par » Mistral AI · Tournesol. */
export const PoweredByRow: React.FC<{ style?: StyleProp<ViewStyle> }> = ({
  style,
}) => {
  const { colors, isDark } = useTheme();
  const { tr } = useLanguage();
  return (
    <View
      style={[styles.poweredRow, style]}
      accessible
      accessibilityRole="text"
      accessibilityLabel={tr(
        "Propulsé par Mistral AI et Tournesol",
        "Powered by Mistral AI and Tournesol",
      )}
      testID="powered-by-row"
    >
      <Text style={[styles.poweredText, { color: colors.textMuted }]}>
        {tr("Propulsé par", "Powered by")}
      </Text>
      <Image
        source={MISTRAL_LOGO}
        style={styles.mistralLogo}
        contentFit="contain"
        tintColor={isDark ? undefined : "#1a1a2e"}
        accessible={false}
      />
      <View style={[styles.poweredSep, { backgroundColor: colors.border }]} />
      <Image
        source={TOURNESOL_LOGO}
        style={styles.tournesolLogo}
        contentFit="contain"
        accessible={false}
      />
      <Text style={[styles.tournesolLabel, { color: colors.textMuted }]}>
        Tournesol
      </Text>
    </View>
  );
};

const styles = StyleSheet.create({
  platformRow: {
    flexDirection: "row",
    justifyContent: "center",
    alignItems: "flex-start",
    gap: sp.xl,
  },
  platformItem: {
    alignItems: "center",
    gap: sp.xs,
  },
  platformLogoBox: {
    justifyContent: "center",
    alignItems: "center",
  },
  platformLabel: {
    fontFamily: fontFamily.bodyMedium,
    fontSize: fontSize.xs,
  },
  poweredRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    gap: sp.sm,
  },
  poweredText: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.xs,
    textTransform: "uppercase",
    letterSpacing: 1,
  },
  mistralLogo: {
    height: 18,
    width: 70,
  },
  poweredSep: {
    width: 1,
    height: 14,
    opacity: 0.3,
  },
  tournesolLogo: {
    width: 18,
    height: 18,
  },
  tournesolLabel: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.xs,
  },
});
