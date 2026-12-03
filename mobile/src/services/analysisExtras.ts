/**
 * Options supplémentaires d'une analyse terminée (choisies au lancement).
 *
 * - Sources scientifiques : la recherche OpenAlex / Semantic Scholar / arXiv
 *   part tout de suite ; le serveur garde les articles trouvés (onglet
 *   Sources, GET /api/academic/papers).
 * - Vérification des faits : lancée tout de suite, le serveur la met en
 *   cache ; l'onglet Sources l'affiche sans attendre.
 * - Définitions enrichies par le web : lancées à l'ouverture de l'onglet
 *   Sources (pas de cache serveur, inutile de les calculer deux fois).
 */

import { academicApi, videoApi } from "./api";
import { useAnalysisExtrasStore } from "../stores/analysisExtrasStore";
import type { AnalysisExtras } from "../types/v2";

export function runAnalysisExtras(
  summaryId: string,
  extras: AnalysisExtras,
): void {
  useAnalysisExtrasStore.getState().setExtras(summaryId, extras);
  if (extras.academic) {
    academicApi.enrich(summaryId, { deep_search: false }).catch(() => {
      /* l'onglet Sources relancera la recherche */
    });
  }
  if (extras.factCheck) {
    videoApi.factCheck(summaryId).catch(() => {
      /* l'onglet Sources relancera la vérification */
    });
  }
}
