/**
 * Plateformes vidéo que DeepSight sait analyser, pour les textes et badges de
 * l'app (champ de lien, partage, astuce, badges).
 *
 * La validation elle-même vit dans src/utils/urlNormalizer.ts.
 */

import type { Ionicons } from "@expo/vector-icons";

export const SUPPORTED_VIDEO_PLATFORMS = [
  "YouTube",
  "TikTok",
  "Instagram",
  "Facebook",
] as const;

/** « YouTube, TikTok, Instagram ou Facebook » (dernier élément joint par « ou »). */
export function supportedPlatformsText(
  tr: (fr: string, en: string) => string,
): string {
  const names = [...SUPPORTED_VIDEO_PLATFORMS] as string[];
  if (names.length === 1) return names[0];
  const last = names.pop() as string;
  return `${names.join(", ")} ${tr("ou", "or")} ${last}`;
}

export type VideoPlatformKey = "youtube" | "tiktok" | "instagram" | "facebook";

export interface PlatformDisplay {
  label: string;
  color: string;
  icon: keyof typeof Ionicons.glyphMap;
}

export const PLATFORM_DISPLAY: Record<VideoPlatformKey, PlatformDisplay> = {
  youtube: { label: "YouTube", color: "#FF0000", icon: "logo-youtube" },
  tiktok: { label: "TikTok", color: "#06b6d4", icon: "musical-notes" },
  instagram: { label: "Instagram", color: "#E1306C", icon: "logo-instagram" },
  facebook: { label: "Facebook", color: "#1877F2", icon: "logo-facebook" },
};

/** Affichage d'une plateforme (YouTube par défaut pour une valeur inconnue). */
export function platformDisplay(
  platform: string | null | undefined,
): PlatformDisplay {
  return (
    PLATFORM_DISPLAY[(platform ?? "") as VideoPlatformKey] ??
    PLATFORM_DISPLAY.youtube
  );
}

/** Plateformes sans lecteur intégré (Meta) : on ouvre l'app d'origine. */
export function isMetaPlatform(platform: string | null | undefined): boolean {
  return platform === "instagram" || platform === "facebook";
}
