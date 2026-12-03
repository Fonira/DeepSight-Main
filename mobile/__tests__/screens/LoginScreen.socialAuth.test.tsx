/**
 * LoginScreen — les boutons Apple / Google / Facebook suivent la configuration
 * du serveur (GET /api/auth/providers), sans variable de build. Sans connexion
 * sociale active (ou API injoignable), seul le formulaire e-mail reste.
 */
import React from "react";
import { render, waitFor } from "@testing-library/react-native";

jest.mock("expo-router", () => ({
  __esModule: true,
  useRouter: () => ({ push: jest.fn(), replace: jest.fn(), back: jest.fn() }),
}));

jest.mock("@expo/vector-icons", () => ({ Ionicons: "Ionicons" }));

// Logos des plateformes (BrandLogos) : libellés FR.
jest.mock("@/contexts/LanguageContext", () => ({
  useLanguage: () => ({ language: "fr", tr: (fr: string) => fr }),
}));

jest.mock("@/components/ui/DoodleBackground", () => ({
  DoodleBackground: () => null,
}));

jest.mock("@/contexts/AuthContext", () => ({
  useAuth: () => ({
    login: jest.fn(),
    loginWithOAuth: jest.fn(),
    loginWithApple: jest.fn(),
  }),
}));

jest.mock("@/contexts/ThemeContext", () => ({
  useTheme: () => ({
    isDark: true,
    colors: new Proxy({}, { get: () => "#000000" }),
  }),
}));

const mockGetAuthProviders = jest.fn();
jest.mock("@/services/api", () => ({
  ApiError: class ApiError extends Error {},
  authApi: { getAuthProviders: () => mockGetAuthProviders() },
}));

import LoginScreen from "../../app/(auth)/login";

afterEach(() => jest.clearAllMocks());

describe("LoginScreen — connexions sociales", () => {
  it("n'affiche ni bouton social ni « ou » quand le serveur n'en propose aucun", async () => {
    mockGetAuthProviders.mockResolvedValue({
      google: false,
      facebook: false,
      apple: false,
    });
    const screen = render(<LoginScreen />);
    await waitFor(() => expect(mockGetAuthProviders).toHaveBeenCalled());

    expect(screen.getByText("Se connecter")).toBeTruthy();
    expect(screen.queryByText("Continuer avec Google")).toBeNull();
    expect(screen.queryByText("ou")).toBeNull();
  });

  it("garde le formulaire e-mail seul si l'API est injoignable", async () => {
    mockGetAuthProviders.mockRejectedValue(new Error("offline"));
    const screen = render(<LoginScreen />);
    await waitFor(() => expect(mockGetAuthProviders).toHaveBeenCalled());

    expect(screen.getByText("Se connecter")).toBeTruthy();
    expect(screen.queryByText("Continuer avec Facebook")).toBeNull();
  });

  it("affiche Google et Facebook quand le serveur les propose", async () => {
    mockGetAuthProviders.mockResolvedValue({
      google: true,
      facebook: true,
      apple: true,
    });
    const screen = render(<LoginScreen />);

    expect(await screen.findByText("Continuer avec Google")).toBeTruthy();
    expect(screen.getByText("Continuer avec Facebook")).toBeTruthy();
    expect(screen.getByText("ou")).toBeTruthy();
  });
});
