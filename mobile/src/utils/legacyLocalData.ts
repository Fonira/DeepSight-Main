/**
 * Efface du téléphone ce qu'ont laissé des fonctions retirées (RGPD,
 * décembre 2026) : la file des statistiques d'usage (qui contenait
 * l'identifiant du compte), les réglages de l'appel vocal et ceux de la
 * lecture audio. Appelé au démarrage de l'app ; sans effet s'il n'y a rien.
 */

import AsyncStorage from "@react-native-async-storage/async-storage";

export const LEGACY_LOCAL_KEYS = [
  "deepsight_analytics_queue",
  "deepsight_analytics_session",
  "deepsight_analytics_opt_out",
  "deepsight-voice-ui",
  "deepsight_tts_autoplay",
  "deepsight_tts_lang",
  "deepsight_tts_gender",
  "deepsight_tts_speed",
] as const;

export async function removeLegacyLocalData(): Promise<void> {
  await AsyncStorage.multiRemove([...LEGACY_LOCAL_KEYS]).catch(() => undefined);
}
