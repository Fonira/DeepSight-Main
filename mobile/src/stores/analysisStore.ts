import { create } from "zustand";
import { persist, createJSONStorage } from "zustand/middleware";
import AsyncStorage from "@react-native-async-storage/async-storage";
import type { AnalysisSummary } from "../types";
import type { AnalysisOptionsV2 } from "../types/v2";
import { DEFAULT_ANALYSIS_OPTIONS } from "../types/v2";

/**
 * Préférences d'analyse (mode, langue…) et caches locaux.
 * Le suivi des analyses en cours vit dans analysisTasksStore.
 */
interface AnalysisStore {
  // Options
  options: AnalysisOptionsV2;

  // Cache
  recentSummaries: AnalysisSummary[];
  favorites: string[];

  // Actions
  setOptions: (options: Partial<AnalysisOptionsV2>) => void;
  addSummary: (summary: AnalysisSummary) => void;
  toggleFavorite: (id: string) => void;
}

export const useAnalysisStore = create<AnalysisStore>()(
  persist(
    (set) => ({
      options: DEFAULT_ANALYSIS_OPTIONS,
      recentSummaries: [],
      favorites: [],

      setOptions: (options) =>
        set((state) => ({ options: { ...state.options, ...options } })),

      addSummary: (summary) =>
        set((state) => ({
          recentSummaries: [
            summary,
            ...state.recentSummaries.filter((s) => s.id !== summary.id),
          ].slice(0, 50),
        })),

      toggleFavorite: (id) =>
        set((state) => ({
          favorites: state.favorites.includes(id)
            ? state.favorites.filter((fid) => fid !== id)
            : [...state.favorites, id],
        })),
    }),
    {
      name: "analysis-store",
      storage: createJSONStorage(() => AsyncStorage),
      version: 1,
      // Only persist user preferences and cached data
      partialize: (state) => ({
        options: state.options,
        recentSummaries: state.recentSummaries,
        favorites: state.favorites,
      }),
      // First versioned schema. Bump `version` and branch on `from` when the
      // shape of persisted fields changes, otherwise AsyncStorage will replay
      // an incompatible payload at app start.
      migrate: (persistedState, _from) => persistedState as AnalysisStore,
    },
  ),
);
