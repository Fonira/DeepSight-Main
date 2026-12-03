/**
 * Options supplémentaires demandées pour chaque analyse terminée (par
 * summary_id) : l'onglet Sources lance seul la vérification des faits et
 * l'enrichissement web, et affiche les sources scientifiques déjà trouvées.
 */

import { create } from "zustand";
import { persist, createJSONStorage } from "zustand/middleware";
import AsyncStorage from "@react-native-async-storage/async-storage";
import type { AnalysisExtras } from "../types/v2";

const MAX_ENTRIES = 50;

interface StoredExtras extends AnalysisExtras {
  at: number;
}

interface AnalysisExtrasState {
  bySummary: Record<string, StoredExtras>;
  setExtras: (summaryId: string, extras: AnalysisExtras) => void;
}

export const useAnalysisExtrasStore = create<AnalysisExtrasState>()(
  persist(
    (set) => ({
      bySummary: {},
      setExtras: (summaryId, extras) =>
        set((state) => {
          const next: Record<string, StoredExtras> = {
            ...state.bySummary,
            [summaryId]: { ...extras, at: Date.now() },
          };
          const ids = Object.keys(next);
          if (ids.length > MAX_ENTRIES) {
            ids
              .sort((a, b) => next[a].at - next[b].at)
              .slice(0, ids.length - MAX_ENTRIES)
              .forEach((id) => delete next[id]);
          }
          return { bySummary: next };
        }),
    }),
    {
      name: "deepsight-analysis-extras",
      storage: createJSONStorage(() => AsyncStorage),
    },
  ),
);

/** Options demandées pour cette analyse (undefined : aucune). */
export function selectExtras(
  state: AnalysisExtrasState,
  summaryId: string | null | undefined,
): AnalysisExtras | undefined {
  if (!summaryId) return undefined;
  return state.bySummary[summaryId];
}
