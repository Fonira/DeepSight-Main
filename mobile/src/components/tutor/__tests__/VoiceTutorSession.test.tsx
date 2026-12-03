// mobile/src/components/tutor/__tests__/VoiceTutorSession.test.tsx
//
// Révision orale tour par tour : la question du Tuteur est lue, « ×2 »
// accélère sa voix tant qu'on maintient, « Répondre » enregistre puis envoie
// la réponse au relâchement ; minutes épuisées et micro refusé sont expliqués.

import React from "react";
import { render, fireEvent, waitFor, act } from "@testing-library/react-native";
import { requestRecordingPermissionsAsync } from "expo-audio";
import { VoiceTutorSession } from "../VoiceTutorSession";
import { tutorApi } from "@/services/api";
import { ApiError } from "@/services/apiErrors";
import { ThemeProvider } from "@/contexts/ThemeContext";

const mockPlayer = {
  replace: jest.fn(),
  play: jest.fn(),
  pause: jest.fn(),
  setPlaybackRate: jest.fn(),
};
let mockStatus = { didJustFinish: false, playing: false };
const mockRecorder = {
  prepareToRecordAsync: jest.fn(() => Promise.resolve()),
  record: jest.fn(),
  stop: jest.fn(() => Promise.resolve()),
  uri: "file:///cache/answer.m4a",
};

jest.mock("expo-audio", () => ({
  useAudioPlayer: () => mockPlayer,
  useAudioPlayerStatus: () => mockStatus,
  useAudioRecorder: () => mockRecorder,
  RecordingPresets: {
    HIGH_QUALITY: {
      extension: ".m4a",
      sampleRate: 44100,
      numberOfChannels: 2,
      bitRate: 128000,
    },
  },
  requestRecordingPermissionsAsync: jest.fn(() =>
    Promise.resolve({ granted: true }),
  ),
  setAudioModeAsync: jest.fn(() => Promise.resolve()),
}));

jest.mock("expo-file-system", () => {
  class MockFile {
    uri: string;
    constructor(...parts: string[]) {
      const last = parts[parts.length - 1];
      this.uri = last.startsWith("file:") ? last : `file:///cache/${last}`;
    }
    create() {}
    write() {}
    delete() {}
    base64() {
      return Promise.resolve("QU5TV0VS");
    }
  }
  return { File: MockFile, Paths: { cache: "file:///cache" } };
});

jest.mock("@/services/api", () => ({
  tutorApi: {
    sessionStart: jest.fn(),
    sessionTurn: jest.fn(),
    sessionEnd: jest.fn(() => Promise.resolve({})),
  },
}));

jest.mock("@/contexts/LanguageContext", () => ({
  useLanguage: () => ({
    tr: (fr: string) => fr,
    language: "fr",
  }),
}));

const mockedStart = tutorApi.sessionStart as jest.MockedFunction<
  typeof tutorApi.sessionStart
>;
const mockedTurn = tutorApi.sessionTurn as jest.MockedFunction<
  typeof tutorApi.sessionTurn
>;
const mockedEnd = tutorApi.sessionEnd as jest.MockedFunction<
  typeof tutorApi.sessionEnd
>;
const mockedPermission =
  requestRecordingPermissionsAsync as jest.MockedFunction<
    typeof requestRecordingPermissionsAsync
  >;

const FIRST_QUESTION = "Salut ! On révise. Que capte le chloroplaste ?";

const renderSession = (
  props: Partial<React.ComponentProps<typeof VoiceTutorSession>> = {},
) =>
  render(
    <ThemeProvider>
      <VoiceTutorSession
        summaryId={7}
        videoTitle="La photosynthèse expliquée"
        onClose={jest.fn()}
        onUpgrade={jest.fn()}
        {...props}
      />
    </ThemeProvider>,
  );

const startedSession = async (
  props: Partial<React.ComponentProps<typeof VoiceTutorSession>> = {},
) => {
  mockedStart.mockResolvedValueOnce({
    session_id: "sess_voice",
    first_prompt: FIRST_QUESTION,
    audio_url: "data:audio/mpeg;base64,QUJD",
  });
  const screen = renderSession(props);
  await screen.findByText(FIRST_QUESTION);
  await waitFor(() => expect(mockPlayer.play).toHaveBeenCalled());
  return screen;
};

describe("VoiceTutorSession", () => {
  let nowSpy: jest.SpyInstance<number, []>;

  beforeEach(() => {
    jest.clearAllMocks();
    mockStatus = { didJustFinish: false, playing: false };
    nowSpy = jest.spyOn(Date, "now").mockReturnValue(1_000_000);
  });

  afterEach(() => {
    nowSpy.mockRestore();
  });

  it("démarre une révision orale sur l'analyse et lit la première question", async () => {
    const screen = await startedSession();

    expect(mockedStart).toHaveBeenCalledWith({
      concept_term: "La photosynthèse expliquée",
      concept_def: "La photosynthèse expliquée",
      summary_id: 7,
      source_video_title: "La photosynthèse expliquée",
      mode: "voice",
      lang: "fr",
    });
    expect(mockPlayer.replace).toHaveBeenCalledWith({
      uri: expect.stringContaining("tutor_voice_"),
    });
    expect(mockPlayer.setPlaybackRate).toHaveBeenLastCalledWith(1, "high");
    expect(screen.getByText("Le Tuteur parle…")).toBeTruthy();
    // Premier rendu : chargement à froid des modules (lent sous Windows).
  }, 20000);

  it("maintenir ×2 accélère la voix du Tuteur, relâcher la remet à ×1", async () => {
    const screen = await startedSession();
    const fast = screen.getByTestId("voice-tutor-fast");

    fireEvent(fast, "pressIn");
    expect(mockPlayer.setPlaybackRate).toHaveBeenLastCalledWith(2, "high");
    expect(screen.getByText("Vitesse ×2")).toBeTruthy();
    expect(screen.getByText("Le Tuteur parle (×2)")).toBeTruthy();

    fireEvent(fast, "pressOut");
    expect(mockPlayer.setPlaybackRate).toHaveBeenLastCalledWith(1, "high");
    expect(screen.queryByText("Vitesse ×2")).toBeNull();
  });

  it("la réplique suivante garde le ×2 tant que le bouton est tenu", async () => {
    const screen = await startedSession();
    fireEvent(screen.getByTestId("voice-tutor-fast"), "pressIn");
    mockedTurn.mockResolvedValueOnce({
      ai_response: "Exact !",
      audio_url: "data:audio/mpeg;base64,REVG",
      turn_count: 3,
      user_transcript: "La lumière",
    });

    const talk = screen.getByTestId("voice-tutor-talk");
    fireEvent(talk, "pressIn");
    await waitFor(() => expect(mockRecorder.record).toHaveBeenCalled());
    nowSpy.mockReturnValue(1_003_000);
    fireEvent(talk, "pressOut");

    await screen.findByText("Exact !");
    await waitFor(() =>
      expect(mockPlayer.setPlaybackRate).toHaveBeenLastCalledWith(2, "high"),
    );
  });

  it("la fin de la réplique passe la main à l'utilisateur", async () => {
    const screen = await startedSession();
    mockStatus = { didJustFinish: true, playing: false };
    screen.rerender(
      <ThemeProvider>
        <VoiceTutorSession
          summaryId={7}
          videoTitle="La photosynthèse expliquée"
          onClose={jest.fn()}
          onUpgrade={jest.fn()}
        />
      </ThemeProvider>,
    );
    expect(
      await screen.findByText("À toi : maintiens « Répondre » et parle"),
    ).toBeTruthy();
  });

  it("maintenir « Répondre » coupe le Tuteur, enregistre, puis envoie au relâchement", async () => {
    const screen = await startedSession();
    mockedTurn.mockResolvedValueOnce({
      ai_response: "Exact ! Où se passe-t-elle ?",
      audio_url: "data:audio/mpeg;base64,REVG",
      turn_count: 3,
      user_transcript: "La lumière du soleil",
    });
    const talk = screen.getByTestId("voice-tutor-talk");

    fireEvent(talk, "pressIn");
    await waitFor(() => expect(mockRecorder.record).toHaveBeenCalled());
    expect(mockPlayer.pause).toHaveBeenCalled();
    expect(mockRecorder.prepareToRecordAsync).toHaveBeenCalled();
    expect(await screen.findByText(/Je t'écoute/)).toBeTruthy();

    nowSpy.mockReturnValue(1_004_200);
    await act(async () => {
      fireEvent(talk, "pressOut");
    });

    await waitFor(() =>
      expect(mockedTurn).toHaveBeenCalledWith("sess_voice", {
        audio_blob_b64: "QU5TV0VS",
        audio_mime: "audio/mp4",
        audio_duration_ms: 4200,
      }),
    );
    expect(mockRecorder.stop).toHaveBeenCalled();
    expect(await screen.findByText("La lumière du soleil")).toBeTruthy();
    expect(
      await screen.findByText("Exact ! Où se passe-t-elle ?"),
    ).toBeTruthy();
    await waitFor(() => expect(mockPlayer.play).toHaveBeenCalledTimes(2));
  });

  it("relâcher aussitôt n'envoie rien et explique le geste", async () => {
    const screen = await startedSession();
    const talk = screen.getByTestId("voice-tutor-talk");

    fireEvent(talk, "pressIn");
    await waitFor(() => expect(mockRecorder.record).toHaveBeenCalled());
    await act(async () => {
      fireEvent(talk, "pressOut");
    });

    expect(
      await screen.findByText(
        "Garde le doigt sur « Répondre » pendant que tu parles, puis relâche.",
      ),
    ).toBeTruthy();
    expect(mockedTurn).not.toHaveBeenCalled();
  });

  it("réponse inaudible : la bulle disparaît et l'utilisateur peut réessayer", async () => {
    const screen = await startedSession();
    mockedTurn.mockRejectedValueOnce(
      new ApiError("Je n'ai pas entendu de réponse, réessaie.", 422),
    );
    const talk = screen.getByTestId("voice-tutor-talk");

    fireEvent(talk, "pressIn");
    await waitFor(() => expect(mockRecorder.record).toHaveBeenCalled());
    nowSpy.mockReturnValue(1_002_000);
    await act(async () => {
      fireEvent(talk, "pressOut");
    });

    expect(
      await screen.findByText(
        "Je n'ai pas compris ta réponse. Maintiens le bouton et réessaie.",
      ),
    ).toBeTruthy();
    expect(screen.queryByText("…")).toBeNull();
    expect(
      screen.getByText("À toi : maintiens « Répondre » et parle"),
    ).toBeTruthy();
  });

  it("minutes vocales épuisées : message et lien vers les offres", async () => {
    const onUpgrade = jest.fn();
    mockedStart.mockRejectedValueOnce(
      new ApiError(
        "Tes minutes vocales du mois sont épuisées.",
        429,
        "voice_quota_exceeded",
      ),
    );
    const screen = renderSession({ onUpgrade });

    expect(
      await screen.findByText("Tes minutes vocales du mois sont épuisées."),
    ).toBeTruthy();
    fireEvent.press(screen.getByTestId("voice-tutor-upgrade"));
    expect(onUpgrade).toHaveBeenCalled();
    expect(mockPlayer.play).not.toHaveBeenCalled();
  });

  it("micro refusé : pas de session, lien vers les réglages", async () => {
    mockedPermission.mockResolvedValueOnce({
      granted: false,
    } as Awaited<ReturnType<typeof requestRecordingPermissionsAsync>>);
    const screen = renderSession();

    expect(await screen.findByTestId("voice-tutor-settings")).toBeTruthy();
    expect(mockedStart).not.toHaveBeenCalled();
  });

  it("« Terminer » met fin à la session et ferme l'écran", async () => {
    const onClose = jest.fn();
    const screen = await startedSession({ onClose });

    fireEvent.press(screen.getByTestId("voice-tutor-end"));

    expect(mockedEnd).toHaveBeenCalledWith("sess_voice");
    expect(onClose).toHaveBeenCalled();
    screen.unmount();
    expect(mockedEnd).toHaveBeenCalledTimes(1);
  });
});
