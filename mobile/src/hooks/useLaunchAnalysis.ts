/**
 * useLaunchAnalysis — lance l'analyse d'une vidéo et l'inscrit dans le suivi
 * en arrière-plan (analysisTasksStore + AnalysisTaskRunner).
 *
 * Utilisé par le champ de lien de l'accueil et par le partage (share-target).
 * La navigation vers l'écran de progression reste à l'appelant.
 */

import { useCallback } from "react";
import { videoApi } from "../services/api";
import { useAnalysisStore } from "../stores/analysisStore";
import { useAnalysisTasksStore } from "../stores/analysisTasksStore";
import {
  hasExtras,
  launchDefaults,
  type LaunchOptions,
} from "../utils/launchOptions";

export interface LaunchAnalysisInput {
  /** URL canonique (normalizeVideoUrl). */
  url: string;
  platform?: string;
  title?: string;
  thumbnail?: string;
  /**
   * Options choisies avant le lancement (mode, langue, recherche
   * approfondie, options supplémentaires). Absentes (relance après un
   * échec) : les derniers choix enregistrés.
   */
  options?: LaunchOptions;
}

export function useLaunchAnalysis() {
  const startTask = useAnalysisTasksStore((s) => s.startTask);

  return useCallback(
    async (input: LaunchAnalysisInput): Promise<string> => {
      // Options choisies, sinon les derniers choix (déjà chargés du stockage).
      const store = useAnalysisStore.getState();
      const chosen = input.options ?? launchDefaults(store.options);
      if (input.options) {
        // Gardées comme valeurs par défaut du prochain lancement.
        store.setOptions({
          mode: chosen.mode,
          language: chosen.language,
          deepResearch: chosen.deepResearch,
          extras: chosen.extras,
        });
      }
      const response = await videoApi.analyze({
        url: input.url,
        mode: chosen.mode,
        language: chosen.language,
        category: "auto",
        ...(chosen.deepResearch ? { deep_research: true } : {}),
      });
      const taskId = response.task_id;
      if (!taskId) throw new Error("Pas de task_id retourné.");
      startTask({
        taskId,
        url: input.url,
        platform: input.platform,
        title: input.title,
        thumbnail: input.thumbnail,
        extras: hasExtras(chosen.extras) ? chosen.extras : undefined,
      });
      return taskId;
    },
    [startTask],
  );
}
