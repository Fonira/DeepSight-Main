/**
 * Retour à l'accueil depuis n'importe quel écran (logo DeepSight de l'en-tête).
 *
 * - Écrans des onglets (accueil, bibliothèque, analyse, révision,
 *   abonnement…) : on bascule sur l'onglet Accueil.
 * - Écrans de la pile racine (conversation, partage, appareils…) : on ferme
 *   les écrans posés au-dessus des onglets (POP_TO), puis l'onglet Accueil
 *   s'affiche. `navigate` empilerait une seconde copie des onglets.
 */

import { router } from "expo-router";

type HomeNavigator = Pick<typeof router, "navigate" | "dismissTo">;

export function isInTabs(segments: readonly string[]): boolean {
  return segments[0] === "(tabs)";
}

export function goHome(
  segments: readonly string[],
  nav: HomeNavigator = router,
): void {
  if (isInTabs(segments)) nav.navigate("/(tabs)");
  else nav.dismissTo("/(tabs)");
}
