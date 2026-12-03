// mobile/src/components/study/__tests__/FlashcardDeck.test.tsx
//
// Flashcards : le mode d'emploi (toucher pour retourner, glisser de gauche à
// droite pour la suivante, vers la gauche pour la revoir) s'affiche à la
// première utilisation, plus ensuite, et le bouton « ? » le rouvre.

import React from "react";
import { render, fireEvent, waitFor } from "@testing-library/react-native";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { ThemeProvider } from "@/contexts/ThemeContext";
import { FlashcardDeck } from "../FlashcardDeck";
import { FLASHCARDS_HELP_KEY } from "../StudyCoachMarks";

jest.mock("react-native-reanimated", () =>
  require("./studyMocks").reanimatedMock(),
);
jest.mock("react-native-gesture-handler", () =>
  require("./studyMocks").gestureHandlerMock(),
);
jest.mock("../MicroConfetti", () => ({ MicroConfetti: () => null }));
jest.mock("../FlashcardProgress", () => ({ FlashcardProgress: () => null }));

const mockGenerateFlashcards = jest.fn();
jest.mock("@/hooks/useStudy", () => ({
  useStudy: () => ({
    generateFlashcards: mockGenerateFlashcards,
    saveProgress: jest.fn(),
  }),
}));

jest.mock("@/contexts/LanguageContext", () => ({
  useLanguage: () => ({
    t: { errors: { tryAgain: "Réessayer" } },
    tr: (fr: string) => fr,
  }),
}));

const CARDS = [
  {
    id: "c1",
    front: "Que capte le chloroplaste ?",
    back: "La lumière",
    difficulty: "easy" as const,
    repetitions: 0,
  },
];

const renderDeck = () =>
  render(
    <ThemeProvider>
      <FlashcardDeck summaryId="7" onClose={jest.fn()} />
    </ThemeProvider>,
  );

describe("FlashcardDeck — mode d'emploi", () => {
  beforeEach(async () => {
    jest.clearAllMocks();
    await AsyncStorage.clear();
    mockGenerateFlashcards.mockResolvedValue(CARDS);
  });

  it("explique les gestes à la première utilisation", async () => {
    const screen = renderDeck();

    expect(await screen.findByTestId("flashcards-help-overlay")).toBeTruthy();
    expect(
      screen.getByText(
        "Touche le centre de la carte pour la retourner et voir la réponse.",
      ),
    ).toBeTruthy();
    expect(
      screen.getByText(
        "Glisse de gauche à droite pour passer à la suivante (je savais).",
      ),
    ).toBeTruthy();
    expect(
      screen.getByText("Glisse vers la gauche pour la revoir plus tard."),
    ).toBeTruthy();
  }, 20000);

  it("« J'ai compris » ferme l'aide et ne la remontre plus", async () => {
    const first = renderDeck();
    fireEvent.press(await first.findByTestId("flashcards-help-overlay-ok"));

    expect(first.queryByTestId("flashcards-help-overlay")).toBeNull();
    await waitFor(async () =>
      expect(await AsyncStorage.getItem(FLASHCARDS_HELP_KEY)).toBe("1"),
    );
    first.unmount();

    const second = renderDeck();
    await second.findByText("Que capte le chloroplaste ?");
    expect(second.queryByTestId("flashcards-help-overlay")).toBeNull();
  });

  it("le bouton « ? » rouvre l'aide", async () => {
    await AsyncStorage.setItem(FLASHCARDS_HELP_KEY, "1");
    const screen = renderDeck();
    await screen.findByText("Que capte le chloroplaste ?");
    expect(screen.queryByTestId("flashcards-help-overlay")).toBeNull();

    fireEvent.press(screen.getByTestId("flashcards-help"));

    expect(screen.getByTestId("flashcards-help-overlay")).toBeTruthy();
  });

  it("les indications de geste restent visibles sous l'aide", async () => {
    await AsyncStorage.setItem(FLASHCARDS_HELP_KEY, "1");
    const screen = renderDeck();
    await screen.findByText("Que capte le chloroplaste ?");

    expect(screen.getByText("À revoir")).toBeTruthy();
    expect(screen.getByText("Je savais")).toBeTruthy();
    expect(screen.getByText("Touche la carte pour la retourner")).toBeTruthy();
  });
});
