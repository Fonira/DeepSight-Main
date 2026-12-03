import {
  averageQuizScore,
  hasIncompleteDeck,
  progressLabel,
} from "../studyProgress";
import type { StudyProgress } from "../../types/v2";

const tr = (fr: string) => fr;

function entry(partial: Partial<StudyProgress>): StudyProgress {
  return {
    videoId: "1",
    flashcardsCompleted: 0,
    flashcardsTotal: 0,
    quizScore: 0,
    quizTotal: 0,
    lastStudied: "2026-12-01T00:00:00Z",
    ...partial,
  };
}

describe("averageQuizScore", () => {
  it("vaut null sans quiz terminé", () => {
    expect(averageQuizScore({})).toBeNull();
    expect(averageQuizScore({ a: entry({ flashcardsTotal: 10 }) })).toBeNull();
  });

  it("fait la moyenne des scores en pourcentage", () => {
    expect(
      averageQuizScore({
        a: entry({ quizScore: 5, quizTotal: 10 }),
        b: entry({ quizScore: 10, quizTotal: 10 }),
      }),
    ).toBe(75);
  });
});

describe("hasIncompleteDeck", () => {
  it("détecte un paquet commencé non terminé", () => {
    expect(
      hasIncompleteDeck(entry({ flashcardsTotal: 10, flashcardsCompleted: 4 })),
    ).toBe(true);
    expect(
      hasIncompleteDeck(
        entry({ flashcardsTotal: 10, flashcardsCompleted: 10 }),
      ),
    ).toBe(false);
    expect(hasIncompleteDeck(undefined)).toBe(false);
  });
});

describe("progressLabel", () => {
  it("résume flashcards et quiz", () => {
    expect(
      progressLabel(
        entry({
          flashcardsTotal: 20,
          flashcardsCompleted: 12,
          quizScore: 7,
          quizTotal: 10,
        }),
        tr,
      ),
    ).toBe("12/20 flashcards · quiz 7/10");
  });

  it("vaut null si la vidéo n'a jamais été révisée", () => {
    expect(progressLabel(undefined, tr)).toBeNull();
    expect(progressLabel(entry({}), tr)).toBeNull();
  });
});
