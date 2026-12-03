// mobile/src/components/study/__tests__/MultiAnswerQuiz.test.tsx
//
// Quiz : après une réponse, la correction reste affichée (plus de passage
// automatique) ; on passe à la question suivante avec le bouton ou en
// glissant la question, comme les flashcards. Mode d'emploi à la première
// utilisation.

import React from "react";
import { render, fireEvent, act } from "@testing-library/react-native";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { ThemeProvider } from "@/contexts/ThemeContext";
import { MultiAnswerQuiz } from "../MultiAnswerQuiz";
import { QUIZ_HELP_KEY } from "../StudyCoachMarks";
import { mockGestures } from "./studyMocks";

jest.mock("react-native-reanimated", () =>
  require("./studyMocks").reanimatedMock(),
);
jest.mock("react-native-gesture-handler", () =>
  require("./studyMocks").gestureHandlerMock(),
);

const mockGenerateQuiz = jest.fn();
const mockSaveProgress = jest.fn();
jest.mock("@/hooks/useStudy", () => ({
  useStudy: () => ({
    generateQuiz: mockGenerateQuiz,
    saveProgress: mockSaveProgress,
  }),
}));

jest.mock("@/contexts/LanguageContext", () => ({
  useLanguage: () => ({
    t: { errors: { tryAgain: "Réessayer" } },
    tr: (fr: string) => fr,
  }),
}));

const QUESTIONS = [
  {
    id: "q1",
    question: "Que capte le chloroplaste ?",
    options: ["La lumière", "Le son"],
    correctIndex: 0,
    explanation: "Il capte la lumière du soleil.",
  },
  {
    id: "q2",
    question: "Où se passe la photosynthèse ?",
    options: ["Dans les feuilles", "Dans les racines"],
    correctIndex: 0,
    explanation: "Surtout dans les feuilles.",
  },
];

const renderQuiz = () =>
  render(
    <ThemeProvider>
      <MultiAnswerQuiz summaryId="7" onClose={jest.fn()} />
    </ThemeProvider>,
  );

const answerFirstQuestion = async (screen: ReturnType<typeof renderQuiz>) => {
  fireEvent.press(await screen.findByText("La lumière"));
  expect(
    await screen.findByText("Il capte la lumière du soleil."),
  ).toBeTruthy();
};

const swipe = (translationX: number) =>
  act(() => {
    mockGestures["quiz-swipe"].callbacks.onEnd({ translationX });
  });

describe("MultiAnswerQuiz — lire puis passer à la suite", () => {
  beforeEach(async () => {
    jest.clearAllMocks();
    await AsyncStorage.clear();
    await AsyncStorage.setItem(QUIZ_HELP_KEY, "1");
    mockGenerateQuiz.mockResolvedValue(QUESTIONS);
  });

  afterEach(() => {
    jest.useRealTimers();
  });

  it("la correction reste affichée : aucun passage automatique", async () => {
    const screen = renderQuiz();
    await answerFirstQuestion(screen);

    jest.useFakeTimers();
    act(() => {
      jest.advanceTimersByTime(10_000);
    });

    expect(screen.getByText("Que capte le chloroplaste ?")).toBeTruthy();
    expect(screen.getByText("Il capte la lumière du soleil.")).toBeTruthy();
    expect(screen.getByText("Question suivante")).toBeTruthy();
  }, 20000);

  it("« Question suivante » passe à la question suivante", async () => {
    const screen = renderQuiz();
    await answerFirstQuestion(screen);

    fireEvent.press(screen.getByTestId("quiz-next"));

    expect(
      await screen.findByText("Où se passe la photosynthèse ?"),
    ).toBeTruthy();
    expect(screen.queryByTestId("quiz-next")).toBeNull();
  });

  it("glisser la question de gauche à droite passe à la suivante", async () => {
    const screen = renderQuiz();
    await answerFirstQuestion(screen);
    expect(mockGestures["quiz-swipe"].enabledFlag).toBe(true);

    swipe(160);

    expect(
      await screen.findByText("Où se passe la photosynthèse ?"),
    ).toBeTruthy();
  });

  it("un petit glissement ne change pas de question", async () => {
    const screen = renderQuiz();
    await answerFirstQuestion(screen);

    swipe(40);

    expect(screen.getByText("Que capte le chloroplaste ?")).toBeTruthy();
  });

  it("avant de répondre, le glissement est inactif", async () => {
    const screen = renderQuiz();
    await screen.findByText("Que capte le chloroplaste ?");

    expect(mockGestures["quiz-swipe"].enabledFlag).toBe(false);
    swipe(160);
    expect(screen.getByText("Que capte le chloroplaste ?")).toBeTruthy();
  });

  it("la dernière question mène aux résultats et enregistre le score", async () => {
    const screen = renderQuiz();
    await answerFirstQuestion(screen);
    fireEvent.press(screen.getByTestId("quiz-next"));
    fireEvent.press(await screen.findByText("Dans les feuilles"));

    expect(await screen.findByText("Voir mes résultats")).toBeTruthy();
    fireEvent.press(screen.getByTestId("quiz-next"));

    expect(await screen.findByText("Quiz terminé !")).toBeTruthy();
    expect(mockSaveProgress).toHaveBeenCalledWith({
      quizScore: 2,
      quizTotal: 2,
    });
  });

  it("explique le rythme et le geste à la première utilisation", async () => {
    await AsyncStorage.removeItem(QUIZ_HELP_KEY);
    const screen = renderQuiz();

    expect(await screen.findByTestId("quiz-help-overlay")).toBeTruthy();
    expect(
      screen.getByText(
        "Glisse la question de gauche à droite pour passer à la suivante.",
      ),
    ).toBeTruthy();
    fireEvent.press(screen.getByTestId("quiz-help-overlay-ok"));
    expect(screen.queryByTestId("quiz-help-overlay")).toBeNull();

    fireEvent.press(screen.getByTestId("quiz-help"));
    expect(screen.getByTestId("quiz-help-overlay")).toBeTruthy();
  });
});
