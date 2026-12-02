/**
 * En-tête commun : logo DeepSight → accueil, flèche → page précédente,
 * bouton « Paramètres » → profil.
 */
import React from "react";
import { fireEvent, render } from "@testing-library/react-native";

const mockBack = jest.fn();
const mockCanGoBack = jest.fn(() => true);
const mockRouterNavigate = jest.fn();
const mockGlobalNavigate = jest.fn();
const mockDismissTo = jest.fn();
let mockSegments: string[] = ["(tabs)", "analysis", "[id]"];

jest.mock("expo-router", () => ({
  useRouter: () => ({
    back: mockBack,
    canGoBack: mockCanGoBack,
    navigate: mockRouterNavigate,
  }),
  useSegments: () => mockSegments,
  router: {
    navigate: (...args: unknown[]) => mockGlobalNavigate(...args),
    dismissTo: (...args: unknown[]) => mockDismissTo(...args),
  },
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

jest.mock("@/utils/haptics", () => ({
  haptics: {
    selection: jest.fn(() => Promise.resolve()),
    light: jest.fn(() => Promise.resolve()),
  },
}));

import { AppHeader, SettingsButton } from "../AppHeader";

describe("AppHeader", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockCanGoBack.mockReturnValue(true);
    mockSegments = ["(tabs)", "analysis", "[id]"];
  });

  it("shows the DeepSight logo on every screen, the back arrow only on sub-pages", () => {
    const root = render(<AppHeader title="Tuteur" />);
    expect(root.getByTestId("app-header-logo")).toBeTruthy();
    expect(root.queryByTestId("app-header-back")).toBeNull();
    expect(root.getByText("Tuteur")).toBeTruthy();

    const sub = render(<AppHeader showBack title="Réviser" />);
    expect(sub.getByTestId("app-header-back")).toBeTruthy();
  });

  it("goes back to the previous page", () => {
    const screen = render(<AppHeader showBack />);

    fireEvent.press(screen.getByTestId("app-header-back"));

    expect(mockBack).toHaveBeenCalledTimes(1);
  });

  it("uses the screen's own back action when given", () => {
    const onBack = jest.fn();
    const screen = render(<AppHeader showBack onBack={onBack} />);

    fireEvent.press(screen.getByTestId("app-header-back"));

    expect(onBack).toHaveBeenCalledTimes(1);
    expect(mockBack).not.toHaveBeenCalled();
  });

  it("goes home when there is no previous page", () => {
    mockCanGoBack.mockReturnValue(false);
    const screen = render(<AppHeader showBack />);

    fireEvent.press(screen.getByTestId("app-header-back"));

    expect(mockBack).not.toHaveBeenCalled();
    expect(mockGlobalNavigate).toHaveBeenCalledWith("/(tabs)");
  });

  it("brings back home from a tab screen when the logo is pressed", () => {
    const screen = render(<AppHeader showBack />);

    fireEvent.press(screen.getByTestId("app-header-logo"));

    expect(mockGlobalNavigate).toHaveBeenCalledWith("/(tabs)");
    expect(mockDismissTo).not.toHaveBeenCalled();
  });

  it("closes a screen above the tabs when the logo is pressed", () => {
    mockSegments = ["devices"];
    const screen = render(<AppHeader showBack title="Mes appareils" />);

    fireEvent.press(screen.getByTestId("app-header-logo"));

    expect(mockDismissTo).toHaveBeenCalledWith("/(tabs)");
    expect(mockGlobalNavigate).not.toHaveBeenCalled();
  });
});

describe("SettingsButton", () => {
  it("reads « Paramètres » with a gear and opens the profile", () => {
    const screen = render(<SettingsButton />);

    expect(screen.getByText("Paramètres")).toBeTruthy();
    fireEvent.press(screen.getByTestId("settings-button"));

    expect(mockRouterNavigate).toHaveBeenCalledWith("/(tabs)/profile");
  });
});
