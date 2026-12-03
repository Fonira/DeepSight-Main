/**
 * Options choisies avant chaque analyse (écran « Options de l'analyse »).
 *
 * - mode et langue de la synthèse ;
 * - recherche approfondie (croisement avec des sources web, pendant
 *   l'analyse : paramètre `deep_research` du backend) ;
 * - options supplémentaires exécutées une fois l'analyse terminée :
 *   sources scientifiques (OpenAlex, Semantic Scholar, arXiv),
 *   vérification des faits, définitions enrichies par le web.
 *
 * Les derniers choix sont gardés comme valeurs par défaut (analysisStore).
 */

import type { AnalysisExtras, AnalysisOptionsV2 } from "../types/v2";

export type { AnalysisExtras } from "../types/v2";

export type AnalysisMode = AnalysisOptionsV2["mode"];
export type AnalysisLanguage = "fr" | "en";

export interface LaunchOptions {
  mode: AnalysisMode;
  language: AnalysisLanguage;
  deepResearch: boolean;
  extras: AnalysisExtras;
}

export const NO_EXTRAS: AnalysisExtras = {
  academic: false,
  factCheck: false,
  webEnrich: false,
};

export function hasExtras(extras?: AnalysisExtras | null): boolean {
  return !!extras && (extras.academic || extras.factCheck || extras.webEnrich);
}

/** Dernières options choisies, complétées par les valeurs par défaut. */
export function launchDefaults(options: AnalysisOptionsV2): LaunchOptions {
  const mode: AnalysisMode =
    options.mode === "accessible" || options.mode === "expert"
      ? options.mode
      : "standard";
  return {
    mode,
    language: options.language === "en" ? "en" : "fr",
    deepResearch: options.deepResearch ?? false,
    extras: { ...NO_EXTRAS, ...(options.extras ?? {}) },
  };
}
