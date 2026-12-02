/**
 * Florilège Tournesol de l'accueil : recommandations via l'API authentifiée,
 * un tap lance l'analyse (suivi en arrière-plan) et ouvre l'écran de suivi.
 */
import React from "react";
import { Alert } from "react-native";
import { fireEvent, render, waitFor } from "@testing-library/react-native";

const mockPush = jest.fn();
const mockLaunch = jest.fn();
const mockGetRecommendations = jest.fn();

jest.mock("expo-router", () => ({
  useRouter: () => ({ push: mockPush }),
}));

jest.mock("../../../src/services/api", () => ({
  tournesolApi: {
    getRecommendations: (...args: unknown[]) => mockGetRecommendations(...args),
  },
}));

jest.mock("../../../src/hooks/useLaunchAnalysis", () => ({
  useLaunchAnalysis: () => mockLaunch,
}));

// Options de l'analyse choisies avant le lancement.
const mockAsk = jest.fn();
jest.mock("../../../src/components/analysis/LaunchOptionsSheet", () => ({
  useLaunchOptionsSheet: () => ({ ask: mockAsk, sheet: null }),
}));
const chosenOptions = {
  mode: "standard",
  language: "fr",
  deepResearch: false,
  extras: { academic: false, factCheck: true, webEnrich: false },
};

jest.mock("../../../src/contexts/ThemeContext", () => ({
  useTheme: () => ({
    colors: {
      bgElevated: "#111",
      border: "#222",
      textPrimary: "#fff",
      textTertiary: "#aaa",
      textMuted: "#888",
    },
  }),
}));

const mockCacheGet = jest.fn();
jest.mock("../../../src/services/OfflineCache", () => ({
  OfflineCache: {
    get: (...args: unknown[]) => mockCacheGet(...args),
    set: jest.fn(),
  },
  CachePriority: { LOW: "low", HIGH: "high" },
}));

jest.mock("../../../src/hooks/useNetworkStatus", () => ({
  useIsOffline: () => false,
}));

import { TournesolRecommendations } from "../../../src/components/tournesol/TournesolRecommendations";

const recommendation = {
  entity: {
    uid: "yt:VID12345678",
    metadata: {
      name: "Une vidéo de qualité",
      video_id: "VID12345678",
      uploader: "Chaîne",
    },
  },
  collective_rating: {
    tournesol_score: 42,
    n_comparisons: 10,
    n_contributors: 5,
  },
};

describe("TournesolRecommendations", () => {
  beforeEach(() => {
    mockPush.mockReset();
    mockLaunch.mockReset();
    mockGetRecommendations.mockReset();
    mockCacheGet.mockReset().mockResolvedValue(null);
    mockGetRecommendations.mockResolvedValue({ results: [recommendation] });
    mockAsk.mockReset().mockResolvedValue(chosenOptions);
  });

  it("asks the backend proxy for recommendations in the user's language", async () => {
    const screen = render(<TournesolRecommendations language="fr" />);

    await screen.findByText("Florilège Tournesol");
    expect(mockGetRecommendations).toHaveBeenCalledWith(
      expect.objectContaining({ limit: 10, language: "fr" }),
    );
    expect(screen.getByText("Une vidéo de qualité")).toBeTruthy();
  });

  it("launches the analysis and opens the progress screen with the task id", async () => {
    mockLaunch.mockResolvedValue("task-42");
    const screen = render(<TournesolRecommendations language="fr" />);

    fireEvent.press(
      await screen.findByLabelText("Analyser: Une vidéo de qualité"),
    );

    await waitFor(() => expect(mockPush).toHaveBeenCalled());
    expect(mockLaunch).toHaveBeenCalledWith(
      expect.objectContaining({
        url: "https://www.youtube.com/watch?v=VID12345678",
        platform: "youtube",
        title: "Une vidéo de qualité",
        options: chosenOptions,
      }),
    );
    expect(mockPush).toHaveBeenCalledWith({
      pathname: "/(tabs)/analysis/[id]",
      params: { id: "task-42" },
    });
  });

  it("shows a readable alert when the analysis does not start", async () => {
    const alertSpy = jest
      .spyOn(Alert, "alert")
      .mockImplementation(() => undefined);
    mockLaunch.mockRejectedValue(new Error("Crédits insuffisants."));
    const screen = render(<TournesolRecommendations language="fr" />);

    fireEvent.press(
      await screen.findByLabelText("Analyser: Une vidéo de qualité"),
    );

    await waitFor(() =>
      expect(alertSpy).toHaveBeenCalledWith(
        "Analyse impossible",
        "Crédits insuffisants.",
      ),
    );
    expect(mockPush).not.toHaveBeenCalled();
    alertSpy.mockRestore();
  });

  it("falls back to the cached selection when the request fails", async () => {
    mockGetRecommendations.mockRejectedValue(new Error("403"));
    mockCacheGet.mockResolvedValue([recommendation]);
    const screen = render(<TournesolRecommendations language="fr" />);

    expect(await screen.findByText("Une vidéo de qualité")).toBeTruthy();
  });

  it("renders nothing when there is no recommendation at all", async () => {
    mockGetRecommendations.mockResolvedValue({ results: [] });
    const screen = render(<TournesolRecommendations language="fr" />);

    await waitFor(() =>
      expect(screen.queryByTestId("tournesol-florilege")).toBeNull(),
    );
  });
});
