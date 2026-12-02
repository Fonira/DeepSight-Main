/**
 * Plateformes vidéo que DeepSight sait analyser, pour les textes de l'app
 * (champ de lien, astuce de partage, messages d'erreur).
 *
 * La validation elle-même vit dans src/utils/urlNormalizer.ts.
 */

export const SUPPORTED_VIDEO_PLATFORMS = ["YouTube", "TikTok"] as const;

/** « YouTube ou TikTok » / « YouTube or TikTok » (dernier élément joint par « ou »). */
export function supportedPlatformsText(
  tr: (fr: string, en: string) => string,
): string {
  const names = [...SUPPORTED_VIDEO_PLATFORMS];
  if (names.length === 1) return names[0];
  const last = names.pop() as string;
  return `${names.join(", ")} ${tr("ou", "or")} ${last}`;
}
