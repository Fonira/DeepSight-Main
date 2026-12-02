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

export interface LaunchAnalysisInput {
  /** URL canonique (normalizeVideoUrl). */
  url: string;
  platform?: string;
  title?: string;
  thumbnail?: string;
}

export function useLaunchAnalysis() {
  const startTask = useAnalysisTasksStore((s) => s.startTask);

  return useCallback(
    async (input: LaunchAnalysisInput): Promise<string> => {
      // Options lues au moment du lancement (déjà chargées du stockage).
      const { options } = useAnalysisStore.getState();
      const response = await videoApi.analyze({
        url: input.url,
        mode: options.mode,
        language: options.language,
        category: "auto",
      });
      const taskId = response.task_id;
      if (!taskId) throw new Error("Pas de task_id retourné.");
      startTask({
        taskId,
        url: input.url,
        platform: input.platform,
        title: input.title,
        thumbnail: input.thumbnail,
      });
      return taskId;
    },
    [startTask],
  );
}
