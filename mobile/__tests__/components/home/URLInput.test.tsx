/**
 * URLInput — seul moyen de lancer une analyse depuis l'accueil.
 *
 * Vérifie : lien reconnu → analyse avec l'URL canonique (sans traceurs) ;
 * lien non reconnu → aide affichée, bouton désactivé ; le presse-papier n'est
 * lu que sur appui de « Coller » (pas d'alerte iOS à l'ouverture).
 */

import React from "react";
import { render, fireEvent, waitFor } from "@testing-library/react-native";
import * as Clipboard from "expo-clipboard";
import { URLInput } from "../../../src/components/home/URLInput";
import { videoApi } from "../../../src/services/api";

const mockPush = jest.fn();
jest.mock("expo-router", () => ({
  router: { push: (...args: unknown[]) => mockPush(...args) },
}));

jest.mock("@react-native-community/netinfo", () => ({
  fetch: jest.fn().mockResolvedValue({ isConnected: true }),
}));

jest.mock("../../../src/services/api", () => ({
  videoApi: { analyze: jest.fn() },
}));

jest.mock("../../../src/contexts/ThemeContext", () => ({
  useTheme: () => ({
    colors: {
      glassBg: "#000",
      glassBorder: "#111",
      textPrimary: "#fff",
      textMuted: "#999",
      textTertiary: "#888",
      bgElevated: "#222",
      bgTertiary: "#333",
      bgSecondary: "#444",
      border: "#555",
      accentError: "#f00",
    },
  }),
}));

jest.mock("../../../src/contexts/LanguageContext", () => ({
  useLanguage: () => ({ tr: (fr: string) => fr }),
}));

const mockStartAnalysis = jest.fn();
jest.mock("../../../src/stores/analysisStore", () => ({
  useAnalysisStore: (selector: (s: unknown) => unknown) =>
    selector({
      options: { mode: "standard", language: "fr" },
      startAnalysis: mockStartAnalysis,
    }),
}));

const clipboard = Clipboard as unknown as {
  hasStringAsync: jest.Mock;
  getStringAsync: jest.Mock;
};

describe("URLInput", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    clipboard.hasStringAsync = jest.fn().mockResolvedValue(false);
    clipboard.getStringAsync = jest.fn().mockResolvedValue("");
  });

  it("lance l'analyse avec l'URL canonique d'un lien YouTube", async () => {
    (videoApi.analyze as jest.Mock).mockResolvedValueOnce({ task_id: "t1" });
    const { getByTestId } = render(<URLInput onOptionsPress={jest.fn()} />);

    fireEvent.changeText(
      getByTestId("url-input"),
      "https://youtu.be/dQw4w9WgXcQ?si=tracking123",
    );
    fireEvent.press(getByTestId("url-input-analyze"));

    await waitFor(() => expect(videoApi.analyze).toHaveBeenCalledTimes(1));
    const payload = (videoApi.analyze as jest.Mock).mock.calls[0][0];
    expect(payload.url).toContain("dQw4w9WgXcQ");
    expect(payload.url).not.toContain("tracking123");
    expect(mockStartAnalysis).toHaveBeenCalledWith("t1");
    expect(mockPush).toHaveBeenCalledWith({
      pathname: "/(tabs)/analysis/[id]",
      params: { id: "t1" },
    });
  });

  it("explique qu'un lien non reconnu n'est pas pris en charge", () => {
    const { getByTestId, queryByTestId } = render(
      <URLInput onOptionsPress={jest.fn()} />,
    );
    expect(queryByTestId("url-input-unsupported")).toBeNull();

    fireEvent.changeText(getByTestId("url-input"), "https://example.com/video");

    expect(getByTestId("url-input-unsupported")).toBeTruthy();
    fireEvent.press(getByTestId("url-input-analyze"));
    expect(videoApi.analyze).not.toHaveBeenCalled();
  });

  it("ne lit le presse-papier qu'à l'appui sur Coller", async () => {
    clipboard.hasStringAsync.mockResolvedValue(true);
    clipboard.getStringAsync.mockResolvedValue(
      "https://www.tiktok.com/@user/video/7234567890123456789",
    );
    const { findByTestId, getByTestId } = render(
      <URLInput onOptionsPress={jest.fn()} />,
    );

    const paste = await findByTestId("url-input-paste");
    expect(clipboard.getStringAsync).not.toHaveBeenCalled();

    fireEvent.press(paste);
    await waitFor(() =>
      expect(getByTestId("url-input").props.value).toContain(
        "7234567890123456789",
      ),
    );
    expect(clipboard.getStringAsync).toHaveBeenCalledTimes(1);
  });
});
