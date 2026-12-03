/**
 * Options de l'analyse avant le lancement : mode, langue, options
 * supplémentaires (OpenAlex, recherche approfondie…) selon l'offre.
 */
import React from "react";
import { Alert } from "react-native";
import { fireEvent, render, within } from "@testing-library/react-native";

let mockUser: { plan: string; is_admin?: boolean } = { plan: "expert" };
jest.mock("@/contexts/AuthContext", () => ({
  useAuth: () => ({ user: mockUser }),
}));
jest.mock("@/contexts/LanguageContext", () => ({
  useLanguage: () => ({ language: "fr", tr: (fr: string) => fr }),
}));
jest.mock("@/contexts/ThemeContext", () => ({
  useTheme: () => ({
    colors: new Proxy({}, { get: () => "#000000" }),
    isDark: true,
  }),
}));
const mockPush = jest.fn();
jest.mock("expo-router", () => ({
  useRouter: () => ({ push: mockPush }),
}));
jest.mock("@/utils/haptics", () => ({
  haptics: {
    selection: jest.fn(() => Promise.resolve()),
    light: jest.fn(() => Promise.resolve()),
  },
}));

import { LaunchOptionsForm } from "../LaunchOptionsForm";
import { NO_EXTRAS, type LaunchOptions } from "@/utils/launchOptions";

const initial: LaunchOptions = {
  mode: "standard",
  language: "fr",
  deepResearch: false,
  extras: NO_EXTRAS,
};

describe("LaunchOptionsForm", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockUser = { plan: "expert" };
  });

  it("returns the chosen mode, language and extra options", () => {
    const onConfirm = jest.fn();
    const screen = render(
      <LaunchOptionsForm initial={initial} onConfirm={onConfirm} />,
    );

    fireEvent.press(screen.getByTestId("launch-mode-accessible"));
    fireEvent.press(screen.getByTestId("launch-lang-en"));
    fireEvent.press(screen.getByTestId("launch-extra-academic"));
    fireEvent.press(screen.getByTestId("launch-extra-deepResearch"));
    fireEvent.press(screen.getByTestId("launch-confirm"));

    expect(onConfirm).toHaveBeenCalledWith({
      mode: "accessible",
      language: "en",
      deepResearch: true,
      extras: { academic: true, factCheck: false, webEnrich: false },
    });
  });

  it("offers OpenAlex academic sources as an extra option", () => {
    const screen = render(
      <LaunchOptionsForm initial={initial} onConfirm={jest.fn()} />,
    );

    expect(screen.getByText("Sources scientifiques (OpenAlex)")).toBeTruthy();
    expect(screen.getByText("Recherche approfondie")).toBeTruthy();
    expect(screen.getByText("Vérification des faits")).toBeTruthy();
    expect(screen.getByText("Définitions enrichies")).toBeTruthy();
  });

  it("locks options outside the plan and points to the plans", () => {
    mockUser = { plan: "free" };
    const alertSpy = jest
      .spyOn(Alert, "alert")
      .mockImplementation(() => undefined);
    const onConfirm = jest.fn();
    const screen = render(
      <LaunchOptionsForm initial={initial} onConfirm={onConfirm} />,
    );

    const deepRow = screen.getByTestId("launch-extra-deepResearch");
    expect(within(deepRow).getByText("Expert")).toBeTruthy();
    expect(
      within(screen.getByTestId("launch-extra-factCheck")).getByText("Pro"),
    ).toBeTruthy();
    fireEvent.press(deepRow);
    expect(alertSpy).toHaveBeenCalledWith(
      "Recherche approfondie",
      expect.stringContaining("Expert"),
      expect.any(Array),
    );

    fireEvent.press(screen.getByTestId("launch-confirm"));
    expect(onConfirm).toHaveBeenCalledWith(
      expect.objectContaining({ deepResearch: false }),
    );
    alertSpy.mockRestore();
  });

  it("unlocks everything for admins", () => {
    mockUser = { plan: "free", is_admin: true };
    const screen = render(
      <LaunchOptionsForm initial={initial} onConfirm={jest.fn()} />,
    );

    const deepRow = screen.getByTestId("launch-extra-deepResearch");
    expect(within(deepRow).queryByText("Expert")).toBeNull();
    expect(screen.queryByText("Pro")).toBeNull();
  });
});
