/**
 * useDictation — dicter au micro : mention à la première utilisation,
 * enregistrement, envoi, texte rendu ; micro refusé, quota et dictée trop
 * courte ; le fichier est effacé du téléphone.
 */

import { Alert } from "react-native";
import { act, renderHook } from "@testing-library/react-native";
import AsyncStorage from "@react-native-async-storage/async-storage";
import {
  requestRecordingPermissionsAsync,
  setAudioModeAsync,
} from "expo-audio";

import {
  DICTATION_NOTICE_KEY,
  appendDictation,
  describeDictationError,
  useDictation,
} from "../useDictation";
import { dictationApi } from "@/services/api";
import { ApiError } from "@/services/apiErrors";

const mockRecorder = {
  prepareToRecordAsync: jest.fn(() => Promise.resolve()),
  record: jest.fn(),
  stop: jest.fn(() => Promise.resolve()),
  uri: "file:///cache/dictation.m4a",
};
const mockDeleted: string[] = [];

jest.mock("expo-audio", () => ({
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
    constructor(uri: string) {
      this.uri = uri;
    }
    delete() {
      mockDeleted.push(this.uri);
    }
    base64() {
      return Promise.resolve("QVVESU8=");
    }
  }
  return { File: MockFile, Paths: { cache: "file:///cache" } };
});

jest.mock("@/services/api", () => ({
  dictationApi: { transcribe: jest.fn() },
}));

jest.mock("@/utils/haptics", () => ({
  haptics: {
    light: jest.fn(() => Promise.resolve()),
    medium: jest.fn(() => Promise.resolve()),
  },
}));

const tr = (fr: string) => fr;
const mockedTranscribe = dictationApi.transcribe as jest.MockedFunction<
  typeof dictationApi.transcribe
>;
const mockedPermission =
  requestRecordingPermissionsAsync as jest.MockedFunction<
    typeof requestRecordingPermissionsAsync
  >;

type AlertButtons = Parameters<typeof Alert.alert>[2];
let alertSpy: jest.SpyInstance;

/** Répond à la mention de première utilisation avec le bouton donné. */
const answerNoticeWith = (label: "Continuer" | "Annuler") => {
  alertSpy.mockImplementation(
    (title: string, _msg?: string, buttons?: AlertButtons) => {
      if (title === "Dictée" && buttons) {
        buttons.find((b) => b.text === label)?.onPress?.();
      }
    },
  );
};

describe("useDictation", () => {
  let now = 1_000_000;

  beforeEach(async () => {
    jest.clearAllMocks();
    mockDeleted.length = 0;
    await AsyncStorage.clear();
    alertSpy = jest.spyOn(Alert, "alert").mockImplementation(() => {});
    now = 1_000_000;
    jest.spyOn(Date, "now").mockImplementation(() => now);
    mockedPermission.mockResolvedValue({ granted: true } as never);
  });

  afterEach(() => {
    alertSpy.mockRestore();
    (Date.now as jest.Mock).mockRestore?.();
  });

  it("explains where the voice goes the first time, and stops on cancel", async () => {
    answerNoticeWith("Annuler");
    const onText = jest.fn();
    const { result } = renderHook(() => useDictation({ onText, tr }));

    await act(async () => {
      await result.current.start();
    });

    expect(alertSpy).toHaveBeenCalledWith(
      "Dictée",
      expect.stringContaining("Mistral AI"),
      expect.any(Array),
      expect.any(Object),
    );
    expect(mockRecorder.record).not.toHaveBeenCalled();
    expect(result.current.state).toBe("idle");
  });

  it("records, sends the clip, returns the text and deletes the file", async () => {
    answerNoticeWith("Continuer");
    mockedTranscribe.mockResolvedValueOnce({
      text: "Pourquoi le ciel est bleu ?",
      seconds_left_today: 1190,
    });
    const onText = jest.fn();
    const { result } = renderHook(() => useDictation({ onText, tr }));

    await act(async () => {
      await result.current.start();
    });
    expect(result.current.state).toBe("recording");
    expect(setAudioModeAsync).toHaveBeenCalledWith(
      expect.objectContaining({ allowsRecording: true }),
    );
    expect(await AsyncStorage.getItem(DICTATION_NOTICE_KEY)).toBe("1");

    now += 4200;
    await act(async () => {
      await result.current.stop();
    });

    expect(mockedTranscribe).toHaveBeenCalledWith({
      audio_b64: "QVVESU8=",
      mime: "audio/mp4",
      duration_ms: 4200,
    });
    expect(onText).toHaveBeenCalledWith("Pourquoi le ciel est bleu ?");
    expect(mockDeleted).toContain("file:///cache/dictation.m4a");
    expect(setAudioModeAsync).toHaveBeenLastCalledWith(
      expect.objectContaining({ allowsRecording: false }),
    );
    expect(result.current.state).toBe("idle");
  });

  it("does not ask again once the notice was accepted", async () => {
    await AsyncStorage.setItem(DICTATION_NOTICE_KEY, "1");
    const { result } = renderHook(() =>
      useDictation({ onText: jest.fn(), tr }),
    );

    await act(async () => {
      await result.current.start();
    });

    expect(alertSpy).not.toHaveBeenCalled();
    expect(mockRecorder.record).toHaveBeenCalled();
  });

  it("offers the phone settings when the microphone is refused", async () => {
    await AsyncStorage.setItem(DICTATION_NOTICE_KEY, "1");
    mockedPermission.mockResolvedValueOnce({ granted: false } as never);
    const { result } = renderHook(() =>
      useDictation({ onText: jest.fn(), tr }),
    );

    await act(async () => {
      await result.current.start();
    });

    const [title, , buttons] = alertSpy.mock.calls[0];
    expect(title).toBe("Micro désactivé");
    expect((buttons as AlertButtons)?.map((b) => b.text)).toContain(
      "Ouvrir les réglages",
    );
    expect(mockRecorder.record).not.toHaveBeenCalled();
  });

  it("ignores a recording that is too short", async () => {
    await AsyncStorage.setItem(DICTATION_NOTICE_KEY, "1");
    const { result } = renderHook(() =>
      useDictation({ onText: jest.fn(), tr }),
    );

    await act(async () => {
      await result.current.start();
    });
    now += 200;
    await act(async () => {
      await result.current.stop();
    });

    expect(mockedTranscribe).not.toHaveBeenCalled();
    expect(mockDeleted).toContain("file:///cache/dictation.m4a");
  });

  it("explains the daily limit", async () => {
    await AsyncStorage.setItem(DICTATION_NOTICE_KEY, "1");
    mockedTranscribe.mockRejectedValueOnce(
      new ApiError("quota", 429, "dictation_quota_exceeded"),
    );
    const onText = jest.fn();
    const { result } = renderHook(() => useDictation({ onText, tr }));

    await act(async () => {
      await result.current.start();
    });
    now += 3000;
    await act(async () => {
      await result.current.stop();
    });

    expect(onText).not.toHaveBeenCalled();
    expect(alertSpy).toHaveBeenCalledWith(
      "Dictée",
      expect.stringContaining("20 minutes"),
    );
    expect(result.current.state).toBe("idle");
  });
});

describe("appendDictation", () => {
  it("adds the dictated text after the draft", () => {
    expect(appendDictation("Explique", " ce passage ")).toBe(
      "Explique ce passage",
    );
    expect(appendDictation("", "Bonjour")).toBe("Bonjour");
    expect(appendDictation("Brouillon ", "   ")).toBe("Brouillon ");
  });
});

describe("describeDictationError", () => {
  it("maps API errors to messages", () => {
    expect(describeDictationError(new ApiError("x", 422), tr)).toContain(
      "rien entendu",
    );
    expect(describeDictationError(new ApiError("x", 413), tr)).toContain(
      "2 minutes",
    );
    expect(describeDictationError(new Error("offline"), tr)).toContain(
      "connexion",
    );
  });
});
