// mobile/src/components/tutor/__tests__/TutorDialogue.test.tsx
//
// Dialogue plein écran avec le Tuteur (écran de révision) : démarrage de la
// session au montage, une seule fois ; fin de session au démontage ; bouton
// de fermeture.

import React from "react";
import { render, waitFor, fireEvent } from "@testing-library/react-native";
import { TutorDialogue } from "../TutorDialogue";
import { tutorApi } from "../../../services/api";
import { ThemeProvider } from "@/contexts/ThemeContext";

jest.mock("../../../services/api", () => ({
  tutorApi: {
    sessionStart: jest.fn(),
    sessionTurn: jest.fn(),
    sessionEnd: jest.fn(),
  },
}));

jest.mock("@/contexts/LanguageContext", () => ({
  useLanguage: () => ({
    t: (key: string) => key,
    tr: (fr: string) => fr,
  }),
}));

const mockedSessionStart = tutorApi.sessionStart as jest.MockedFunction<
  typeof tutorApi.sessionStart
>;
const mockedSessionEnd = tutorApi.sessionEnd as jest.MockedFunction<
  typeof tutorApi.sessionEnd
>;

const renderWithTheme = (ui: React.ReactElement) =>
  render(<ThemeProvider>{ui}</ThemeProvider>);

describe("TutorDialogue", () => {
  beforeEach(() => {
    jest.clearAllMocks();
  });

  it("démarre une session texte sur la vidéo au montage", async () => {
    mockedSessionStart.mockResolvedValueOnce({
      session_id: "sess_1",
      first_prompt: "Qu'as-tu retenu ?",
    });

    const { findByText } = renderWithTheme(
      <TutorDialogue
        summaryId={42}
        videoTitle="Philosophie"
        onClose={jest.fn()}
      />,
    );

    await waitFor(() => expect(mockedSessionStart).toHaveBeenCalledTimes(1));
    expect(mockedSessionStart).toHaveBeenCalledWith({
      concept_term: "Philosophie",
      concept_def: "Philosophie",
      summary_id: 42,
      source_video_title: "Philosophie",
      mode: "text",
      lang: "fr",
    });
    expect(await findByText("Qu'as-tu retenu ?")).toBeTruthy();
    // Premier rendu : chargement à froid des modules (dictée comprise),
    // plus lent quand toute la suite tourne en parallèle.
  }, 20000);

  it("ne redémarre pas la session au re-rendu", async () => {
    mockedSessionStart.mockResolvedValueOnce({
      session_id: "sess_once",
      first_prompt: "p",
    });

    const { rerender } = renderWithTheme(
      <TutorDialogue summaryId={1} videoTitle="V" onClose={jest.fn()} />,
    );
    await waitFor(() => expect(mockedSessionStart).toHaveBeenCalledTimes(1));

    rerender(
      <ThemeProvider>
        <TutorDialogue summaryId={1} videoTitle="V" onClose={jest.fn()} />
      </ThemeProvider>,
    );
    expect(mockedSessionStart).toHaveBeenCalledTimes(1);
  });

  it("termine la session en quittant l'écran", async () => {
    mockedSessionStart.mockResolvedValueOnce({
      session_id: "sess_end",
      first_prompt: "p",
    });
    mockedSessionEnd.mockResolvedValueOnce(undefined as never);

    const { unmount, findByText } = renderWithTheme(
      <TutorDialogue summaryId={1} videoTitle="V" onClose={jest.fn()} />,
    );
    await findByText("p");

    unmount();
    await waitFor(() =>
      expect(mockedSessionEnd).toHaveBeenCalledWith("sess_end"),
    );
  });

  it("appelle onClose avec le bouton de fermeture", async () => {
    mockedSessionStart.mockResolvedValueOnce({
      session_id: "s",
      first_prompt: "p",
    });
    const onClose = jest.fn();
    const { getByLabelText } = renderWithTheme(
      <TutorDialogue summaryId={1} videoTitle="V" onClose={onClose} />,
    );

    fireEvent.press(getByLabelText("Fermer le dialogue"));
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
