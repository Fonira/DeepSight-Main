/**
 * Calculs sur la progression de révision locale (studyStore).
 */
import type { StudyProgress } from "../types/v2";

/**
 * Score moyen aux quiz terminés, en pourcentage (0-100), ou `null` si aucun
 * quiz n'a été terminé.
 */
export function averageQuizScore(
  progress: Record<string, StudyProgress>,
): number | null {
  const quizzes = Object.values(progress).filter((p) => p.quizTotal > 0);
  if (quizzes.length === 0) return null;
  const sum = quizzes.reduce(
    (acc, p) => acc + Math.min(1, Math.max(0, p.quizScore / p.quizTotal)),
    0,
  );
  return (sum / quizzes.length) * 100;
}

/** Vrai si un paquet de flashcards a été commencé sans être terminé. */
export function hasIncompleteDeck(p: StudyProgress | undefined): boolean {
  return Boolean(
    p && p.flashcardsTotal > 0 && p.flashcardsCompleted < p.flashcardsTotal,
  );
}

/** Résumé court de la progression d'une vidéo, ou `null` si jamais révisée. */
export function progressLabel(
  p: StudyProgress | undefined,
  tr: (fr: string, en: string) => string,
): string | null {
  if (!p) return null;
  const parts: string[] = [];
  if (p.flashcardsTotal > 0) {
    parts.push(
      tr(
        `${p.flashcardsCompleted}/${p.flashcardsTotal} flashcards`,
        `${p.flashcardsCompleted}/${p.flashcardsTotal} flashcards`,
      ),
    );
  }
  if (p.quizTotal > 0) {
    parts.push(
      tr(
        `quiz ${p.quizScore}/${p.quizTotal}`,
        `quiz ${p.quizScore}/${p.quizTotal}`,
      ),
    );
  }
  return parts.length > 0 ? parts.join(" · ") : null;
}
