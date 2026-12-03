/**
 * Tests SocialAuthButtons — boutons Apple / Google / Facebook selon les
 * connexions activées côté serveur, la plateforme et la règle App Store 4.8.
 */

import React from "react";
import { Alert, Platform } from "react-native";
import { fireEvent, render, waitFor } from "@testing-library/react-native";

// ─── Mocks ──────────────────────────────────────────────────────────────────

jest.mock("../../contexts/ThemeContext", () => ({
  useTheme: () => ({
    colors: {
      border: "rgba(255,255,255,0.06)",
      textPrimary: "#ffffff",
      textTertiary: "#cbd5e1",
      textMuted: "#94a3b8",
      bgPrimary: "#0a0a0f",
    },
    isDark: true,
  }),
}));

const mockLoginWithOAuth = jest.fn();
const mockLoginWithApple = jest.fn();
jest.mock("../../contexts/AuthContext", () => ({
  useAuth: () => ({
    loginWithOAuth: mockLoginWithOAuth,
    loginWithApple: mockLoginWithApple,
  }),
}));

const mockGetAuthProviders = jest.fn();
jest.mock("../../services/api", () => ({
  ApiError: class ApiError extends Error {},
  authApi: { getAuthProviders: () => mockGetAuthProviders() },
}));

jest.mock("expo-haptics", () => ({
  impactAsync: jest.fn(),
  ImpactFeedbackStyle: { Light: "light" },
}));

jest.mock("../ui/Button", () => {
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  const { Pressable, Text } = require("react-native");
  return {
    Button: ({
      title,
      onPress,
      disabled,
    }: {
      title: string;
      onPress: () => void;
      disabled?: boolean;
    }) => (
      <Pressable
        accessibilityRole="button"
        onPress={disabled ? undefined : onPress}
      >
        <Text>{title}</Text>
      </Pressable>
    ),
  };
});

import * as AppleAuthentication from "expo-apple-authentication";
import { SocialAuthButtons } from "../auth/SocialAuthButtons";

const ALL_OFF = { google: false, apple: false, facebook: false };
const ALL_ON = { google: true, apple: true, facebook: true };
const originalOS = Platform.OS;

function setPlatform(os: "ios" | "android") {
  Object.defineProperty(Platform, "OS", { configurable: true, get: () => os });
}

afterEach(() => {
  jest.clearAllMocks();
  setPlatform(originalOS as "ios" | "android");
  (AppleAuthentication.isAvailableAsync as jest.Mock).mockResolvedValue(true);
});

describe("SocialAuthButtons", () => {
  it("renders nothing when no provider is enabled", async () => {
    mockGetAuthProviders.mockResolvedValue(ALL_OFF);
    const { queryByText } = render(<SocialAuthButtons />);
    await waitFor(() => expect(mockGetAuthProviders).toHaveBeenCalled());
    expect(queryByText("ou")).toBeNull();
    expect(queryByText("Continuer avec Google")).toBeNull();
  });

  it("renders nothing when the providers request fails", async () => {
    mockGetAuthProviders.mockRejectedValue(new Error("offline"));
    const { queryByText } = render(<SocialAuthButtons />);
    await waitFor(() => expect(mockGetAuthProviders).toHaveBeenCalled());
    expect(queryByText("Continuer avec Google")).toBeNull();
  });

  it("shows Apple, Google and Facebook on iPhone", async () => {
    setPlatform("ios");
    mockGetAuthProviders.mockResolvedValue(ALL_ON);
    const { findByText, getByTestId } = render(<SocialAuthButtons />);

    expect(await findByText("Continuer avec Google")).toBeTruthy();
    expect(await findByText("Continuer avec Facebook")).toBeTruthy();
    expect(getByTestId("social-auth-apple")).toBeTruthy();
  });

  it("hides Google and Facebook on iPhone when Apple is off (App Store 4.8)", async () => {
    setPlatform("ios");
    mockGetAuthProviders.mockResolvedValue({ ...ALL_ON, apple: false });
    const { queryByText } = render(<SocialAuthButtons />);
    await waitFor(() => expect(mockGetAuthProviders).toHaveBeenCalled());

    expect(queryByText("Continuer avec Google")).toBeNull();
    expect(queryByText("Continuer avec Facebook")).toBeNull();
  });

  it("hides Google and Facebook when the device cannot sign in with Apple", async () => {
    setPlatform("ios");
    (AppleAuthentication.isAvailableAsync as jest.Mock).mockResolvedValue(
      false,
    );
    mockGetAuthProviders.mockResolvedValue(ALL_ON);
    const { queryByText, queryByTestId } = render(<SocialAuthButtons />);
    await waitFor(() => expect(mockGetAuthProviders).toHaveBeenCalled());

    expect(queryByTestId("social-auth-apple")).toBeNull();
    expect(queryByText("Continuer avec Google")).toBeNull();
  });

  it("offers Google and Facebook on Android, without Apple", async () => {
    setPlatform("android");
    mockGetAuthProviders.mockResolvedValue(ALL_ON);
    mockLoginWithOAuth.mockResolvedValue(true);
    const { findByText, queryByTestId } = render(<SocialAuthButtons />);

    fireEvent.press(await findByText("Continuer avec Facebook"));
    await waitFor(() =>
      expect(mockLoginWithOAuth).toHaveBeenCalledWith("facebook"),
    );
    fireEvent.press(await findByText("Continuer avec Google"));
    await waitFor(() =>
      expect(mockLoginWithOAuth).toHaveBeenCalledWith("google"),
    );
    expect(queryByTestId("social-auth-apple")).toBeNull();
  });

  it("shows the API error message in an alert", async () => {
    setPlatform("android");
    mockGetAuthProviders.mockResolvedValue({ ...ALL_OFF, facebook: true });
    mockLoginWithOAuth.mockRejectedValue(
      new Error("Un compte DeepSight existe déjà avec cette adresse e-mail."),
    );
    const alertSpy = jest
      .spyOn(Alert, "alert")
      .mockImplementation(() => undefined);
    const { findByText } = render(<SocialAuthButtons />);

    fireEvent.press(await findByText("Continuer avec Facebook"));

    await waitFor(() =>
      expect(alertSpy).toHaveBeenCalledWith(
        "Connexion Facebook",
        "Un compte DeepSight existe déjà avec cette adresse e-mail.",
      ),
    );
  });

  it("signs in with the native Apple sheet on iPhone", async () => {
    setPlatform("ios");
    mockGetAuthProviders.mockResolvedValue({ ...ALL_OFF, apple: true });
    mockLoginWithApple.mockResolvedValue(undefined);
    const { getByTestId, UNSAFE_getByType } = render(<SocialAuthButtons />);
    await waitFor(() => expect(getByTestId("social-auth-apple")).toBeTruthy());

    UNSAFE_getByType("AppleAuthenticationButton" as never).props.onPress();

    await waitFor(() =>
      expect(mockLoginWithApple).toHaveBeenCalledWith({
        identityToken: "fake.apple.identitytoken",
        email: "test@privaterelay.appleid.com",
        fullName: "Test User",
      }),
    );
  });

  it("shows the terms notice only when asked", async () => {
    setPlatform("android");
    mockGetAuthProviders.mockResolvedValue({ ...ALL_OFF, google: true });
    const { findByText, getByTestId } = render(
      <SocialAuthButtons showTermsNotice />,
    );
    expect(await findByText(/tu acceptes les/)).toBeTruthy();
    // Liens vers les conditions et la politique de confidentialité
    expect(getByTestId("legal-notice-terms")).toBeTruthy();
    expect(getByTestId("legal-notice-privacy")).toBeTruthy();
  });
});
