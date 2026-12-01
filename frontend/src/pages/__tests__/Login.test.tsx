/**
 * 🧪 Tests — Login Page
 * Coverage: Form rendering, validation, auth flow, errors, OAuth
 *
 * NOTES:
 * - useAuth est mocké pour contrôler login/register/OAuth
 * - Langue par défaut = FR (via LanguageProvider)
 * - Les labels n'ont pas htmlFor → on utilise getByPlaceholderText
 * - Quand authLoading=true → le composant rend un spinner, pas le form
 */

import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import {
  renderWithProviders,
  screen,
  userEvent,
  waitFor,
} from "../../__tests__/test-utils";
import { Login } from "../Login";

// Mock useAuth hook
vi.mock("../../hooks/useAuth", () => ({
  useAuth: vi.fn(),
}));

import { useAuth } from "../../hooks/useAuth";
import { ApiError, authApi } from "../../services/api";

// ═══════════════════════════════════════════════════════════════════════════════
// 🧹 SETUP & TEARDOWN
// ═══════════════════════════════════════════════════════════════════════════════

const mockUseAuth = useAuth as ReturnType<typeof vi.fn>;

const defaultAuthState = {
  user: null,
  isLoading: false,
  isAuthenticated: false,
  error: null,
  loading: false,
  login: vi.fn(),
  loginWithGoogle: vi.fn(),
  loginWithApple: vi.fn(),
  register: vi.fn(),
  verifyEmail: vi.fn(),
  logout: vi.fn(),
  refreshUser: vi.fn(),
};

beforeEach(() => {
  localStorage.clear();
  mockUseAuth.mockReturnValue({ ...defaultAuthState });
  // Le bouton Google n'est rendu que si VITE_GOOGLE_CLIENT_ID est défini.
  vi.stubEnv("VITE_GOOGLE_CLIENT_ID", "test-client.apps.googleusercontent.com");
});

afterEach(() => {
  localStorage.clear();
  vi.clearAllMocks();
  vi.unstubAllEnvs();
});

// ═══════════════════════════════════════════════════════════════════════════════
// ✅ RENDERING
// ═══════════════════════════════════════════════════════════════════════════════

describe("Login Page - Rendering", () => {
  it("should render login form with title", () => {
    renderWithProviders(<Login />);
    // FR: "Bon retour !" est dans le h2
    expect(
      screen.getByRole("heading", { name: /Bon retour/i }),
    ).toBeInTheDocument();
  });

  it("should render email input", () => {
    renderWithProviders(<Login />);
    // Le label "Adresse email" n'a pas htmlFor → on cherche par placeholder
    expect(screen.getByPlaceholderText("you@example.com")).toBeInTheDocument();
  });

  it("should render password input", () => {
    renderWithProviders(<Login />);
    expect(screen.getByPlaceholderText("••••••••")).toBeInTheDocument();
  });

  it("should render submit button", () => {
    renderWithProviders(<Login />);
    // FR: "Se connecter" est le texte du bouton submit
    expect(
      screen.getByRole("button", { name: /Se connecter/i }),
    ).toBeInTheDocument();
  });

  it("should render register link", () => {
    renderWithProviders(<Login />);
    // FR: "Créer un compte"
    expect(screen.getByText(/Créer un compte/)).toBeInTheDocument();
  });

  it("should render Google OAuth button", () => {
    renderWithProviders(<Login />);
    // FR: "Continuer avec Google"
    expect(
      screen.getByRole("button", { name: /Continuer avec Google/i }),
    ).toBeInTheDocument();
  });

  it("should render logo", () => {
    renderWithProviders(<Login />);
    // Multiple "Deep Sight" alt images — use getAllByAltText
    const logos = screen.getAllByAltText(/Deep Sight/);
    expect(logos.length).toBeGreaterThan(0);
  });
});

// ═══════════════════════════════════════════════════════════════════════════════
// ✏️ FORM INTERACTION
// ═══════════════════════════════════════════════════════════════════════════════

describe("Login Page - Form Interaction", () => {
  it("should accept email input", async () => {
    const user = userEvent.setup();
    renderWithProviders(<Login />);

    const emailInput = screen.getByPlaceholderText(
      "you@example.com",
    ) as HTMLInputElement;
    await user.type(emailInput, "test@example.com");

    expect(emailInput).toHaveValue("test@example.com");
  });

  it("should accept password input", async () => {
    const user = userEvent.setup();
    renderWithProviders(<Login />);

    const passwordInput = screen.getByPlaceholderText(
      "••••••••",
    ) as HTMLInputElement;
    await user.type(passwordInput, "password123");

    expect(passwordInput).toHaveValue("password123");
  });

  it("should render password visibility toggle button", () => {
    renderWithProviders(<Login />);

    // The toggle button is among the buttons
    const toggleButtons = screen.getAllByRole("button");
    // At least: Google, eye toggle, submit
    expect(toggleButtons.length).toBeGreaterThanOrEqual(3);
  });

  it("should toggle password visibility on click", async () => {
    const user = userEvent.setup();
    renderWithProviders(<Login />);

    const passwordInput = screen.getByPlaceholderText(
      "••••••••",
    ) as HTMLInputElement;
    expect(passwordInput.type).toBe("password");

    // The eye toggle button has tabIndex -1, find it near password field
    const buttons = screen.getAllByRole("button", { hidden: true });
    // tabIndex=-1 means it's "hidden" from accessible roles unless we use hidden:true
    // Let's find the button in the password's parent
    const passwordContainer = passwordInput.closest(".relative");
    const toggleBtn = passwordContainer?.querySelector('button[type="button"]');
    expect(toggleBtn).toBeTruthy();

    if (toggleBtn) {
      await user.click(toggleBtn as HTMLElement);
      expect(passwordInput.type).toBe("text");
    }
  });
});

// ═══════════════════════════════════════════════════════════════════════════════
// ✅ FORM VALIDATION
// ═══════════════════════════════════════════════════════════════════════════════

describe("Login Page - Form Validation", () => {
  it("should show error when email is empty", async () => {
    const user = userEvent.setup();
    renderWithProviders(<Login />);

    const button = screen.getByRole("button", { name: /Se connecter/ });
    await user.click(button);

    // FR: "Veuillez remplir tous les champs"
    await waitFor(() => {
      expect(
        screen.getByText(/Veuillez remplir tous les champs/i),
      ).toBeInTheDocument();
    });
  });

  it("should show error when password is empty", async () => {
    const user = userEvent.setup();
    renderWithProviders(<Login />);

    const emailInput = screen.getByPlaceholderText("you@example.com");
    await user.type(emailInput, "test@example.com");

    const button = screen.getByRole("button", { name: /Se connecter/ });
    await user.click(button);

    await waitFor(() => {
      expect(
        screen.getByText(/Veuillez remplir tous les champs/i),
      ).toBeInTheDocument();
    });
  });

  it("should not call login when validation fails", async () => {
    const user = userEvent.setup();
    const mockLogin = vi.fn();
    mockUseAuth.mockReturnValue({ ...defaultAuthState, login: mockLogin });

    renderWithProviders(<Login />);

    const button = screen.getByRole("button", { name: /Se connecter/ });
    await user.click(button);

    expect(mockLogin).not.toHaveBeenCalled();
  });
});

// ═══════════════════════════════════════════════════════════════════════════════
// 🔓 LOGIN FLOW
// ═══════════════════════════════════════════════════════════════════════════════

describe("Login Page - Login Flow", () => {
  it("should call login with valid credentials", async () => {
    const user = userEvent.setup();
    const mockLogin = vi.fn().mockResolvedValue(undefined);
    mockUseAuth.mockReturnValue({ ...defaultAuthState, login: mockLogin });

    renderWithProviders(<Login />);

    const emailInput = screen.getByPlaceholderText("you@example.com");
    const passwordInput = screen.getByPlaceholderText("••••••••");
    const button = screen.getByRole("button", { name: /Se connecter/ });

    await user.type(emailInput, "test@example.com");
    await user.type(passwordInput, "password123");
    await user.click(button);

    await waitFor(() => {
      expect(mockLogin).toHaveBeenCalledWith("test@example.com", "password123");
    });
  });

  it("should show spinner when authLoading is true", () => {
    // Quand authLoading=true, le composant rend un spinner (pas le formulaire)
    mockUseAuth.mockReturnValue({ ...defaultAuthState, isLoading: true });

    const { container } = renderWithProviders(<Login />);

    // Le spinner est un div avec border-accent-primary
    const spinner = container.querySelector('[class*="border-accent-primary"]');
    expect(spinner).toBeInTheDocument();

    // Le formulaire n'est PAS rendu
    expect(
      screen.queryByPlaceholderText("you@example.com"),
    ).not.toBeInTheDocument();
  });
});

// ═══════════════════════════════════════════════════════════════════════════════
// ❌ ERROR HANDLING
// ═══════════════════════════════════════════════════════════════════════════════

describe("Login Page - Error Handling", () => {
  it("should display error when login fails", async () => {
    const user = userEvent.setup();
    const mockLogin = vi
      .fn()
      .mockRejectedValue(new Error("Invalid credentials"));
    mockUseAuth.mockReturnValue({ ...defaultAuthState, login: mockLogin });

    renderWithProviders(<Login />);

    const emailInput = screen.getByPlaceholderText("you@example.com");
    const passwordInput = screen.getByPlaceholderText("••••••••");
    const button = screen.getByRole("button", { name: /Se connecter/ });

    await user.type(emailInput, "test@example.com");
    await user.type(passwordInput, "wrongpassword");
    await user.click(button);

    // Error should be displayed
    await waitFor(() => {
      expect(screen.getByText(/Invalid credentials/)).toBeInTheDocument();
    });
  });

  it("should render error from component local state after failed submit", async () => {
    const user = userEvent.setup();
    const mockLogin = vi
      .fn()
      .mockRejectedValue(new Error("Service temporarily unavailable."));
    mockUseAuth.mockReturnValue({ ...defaultAuthState, login: mockLogin });

    renderWithProviders(<Login />);

    const emailInput = screen.getByPlaceholderText("you@example.com");
    const passwordInput = screen.getByPlaceholderText("••••••••");
    const button = screen.getByRole("button", { name: /Se connecter/ });

    await user.type(emailInput, "test@example.com");
    await user.type(passwordInput, "password");
    await user.click(button);

    await waitFor(() => {
      expect(
        screen.getByText(/Service temporarily unavailable/),
      ).toBeInTheDocument();
    });
  });
});

// ═══════════════════════════════════════════════════════════════════════════════
// 🔐 GOOGLE OAUTH
// ═══════════════════════════════════════════════════════════════════════════════

describe("Login Page - Google OAuth", () => {
  it("should render Google login button", () => {
    renderWithProviders(<Login />);
    expect(
      screen.getByRole("button", { name: /Continuer avec Google/i }),
    ).toBeInTheDocument();
  });

  it("should call loginWithGoogle when button clicked", async () => {
    const user = userEvent.setup();
    const mockLoginWithGoogle = vi.fn().mockResolvedValue(undefined);
    mockUseAuth.mockReturnValue({
      ...defaultAuthState,
      loginWithGoogle: mockLoginWithGoogle,
    });

    renderWithProviders(<Login />);

    const googleButton = screen.getByRole("button", {
      name: /Continuer avec Google/i,
    });
    await user.click(googleButton);

    expect(mockLoginWithGoogle).toHaveBeenCalled();
  });

  it("should call loginWithApple when Apple button clicked", async () => {
    // Le bouton Apple n'est rendu que si VITE_APPLE_CLIENT_ID est defini —
    // sinon il reste masque pour eviter d'afficher un bouton casse en prod.
    vi.stubEnv("VITE_APPLE_CLIENT_ID", "com.deepsightsynthesis.signin");
    const user = userEvent.setup();
    const mockLoginWithApple = vi.fn().mockResolvedValue(undefined);
    mockUseAuth.mockReturnValue({
      ...defaultAuthState,
      loginWithApple: mockLoginWithApple,
    });

    renderWithProviders(<Login />);

    const appleButton = screen.getByRole("button", {
      name: /Continuer avec Apple/i,
    });
    await user.click(appleButton);

    expect(mockLoginWithApple).toHaveBeenCalled();
    vi.unstubAllEnvs();
  });

  it("should hide Apple button when VITE_APPLE_CLIENT_ID is undefined", () => {
    vi.unstubAllEnvs();
    mockUseAuth.mockReturnValue(defaultAuthState);
    renderWithProviders(<Login />);
    expect(
      screen.queryByRole("button", { name: /Continuer avec Apple/i }),
    ).not.toBeInTheDocument();
  });

  it("should show loading state spinner when authLoading", () => {
    mockUseAuth.mockReturnValue({ ...defaultAuthState, isLoading: true });

    const { container } = renderWithProviders(<Login />);

    // Le spinner est rendu au lieu du formulaire
    const spinner = container.querySelector('[class*="border-accent-primary"]');
    expect(spinner).toBeInTheDocument();
  });
});

// ═══════════════════════════════════════════════════════════════════════════════
// 🔗 NAVIGATION & REDIRECTS
// ═══════════════════════════════════════════════════════════════════════════════

describe("Login Page - Facebook Login", () => {
  it("hides the Facebook button when VITE_FACEBOOK_APP_ID is not set", () => {
    renderWithProviders(<Login />);
    expect(
      screen.queryByRole("button", { name: /Continuer avec Facebook/i }),
    ).not.toBeInTheDocument();
  });

  it("starts Facebook Login when the button is clicked", async () => {
    vi.stubEnv("VITE_FACEBOOK_APP_ID", "1234567890");
    const startFacebook = vi
      .spyOn(authApi, "loginWithFacebook")
      .mockImplementation(() => {});
    const user = userEvent.setup();

    renderWithProviders(<Login />);
    await user.click(
      screen.getByRole("button", { name: /Continuer avec Facebook/i }),
    );

    expect(startFacebook).toHaveBeenCalledTimes(1);
    startFacebook.mockRestore();
  });

  it("explains why an existing email cannot sign in with Facebook", () => {
    renderWithProviders(<Login />, {
      routerProps: { initialEntries: ["/login?error=account_exists"] },
    });
    expect(
      screen.getByText(/Un compte DeepSight existe déjà avec cette adresse/i),
    ).toBeInTheDocument();
  });
});

describe("Login Page - OAuth not configured", () => {
  it("hides the Google button when VITE_GOOGLE_CLIENT_ID is empty", () => {
    vi.stubEnv("VITE_GOOGLE_CLIENT_ID", "");
    renderWithProviders(<Login />);
    expect(
      screen.queryByRole("button", { name: /Continuer avec Google/i }),
    ).not.toBeInTheDocument();
  });
});

describe("Login Page - Navigation", () => {
  it("should show register link toggle", () => {
    renderWithProviders(<Login />);
    expect(screen.getByText(/Créer un compte/)).toBeInTheDocument();
  });

  it("should not redirect when not authenticated", () => {
    mockUseAuth.mockReturnValue({ ...defaultAuthState });

    renderWithProviders(<Login />);

    expect(
      screen.getByRole("button", { name: /Se connecter/ }),
    ).toBeInTheDocument();
  });
});

// ═══════════════════════════════════════════════════════════════════════════════
// 💾 STAY SIGNED IN TOGGLE (Auth V2 Step 3)
// ═══════════════════════════════════════════════════════════════════════════════

describe("Login Page - Stay signed in toggle", () => {
  it("should render checkbox visible and checked by default", () => {
    renderWithProviders(<Login />);
    // FR: "Rester connecté"
    const checkbox = screen.getByRole("checkbox", { name: /Rester connecté/i });
    expect(checkbox).toBeInTheDocument();
    expect(checkbox).toBeChecked();
  });

  it("should clear auth_session_expiry on successful login when checked", async () => {
    // Pré-remplir une vieille deadline pour vérifier qu'elle est purgée
    localStorage.setItem("auth_session_expiry", String(Date.now() - 1000));

    const user = userEvent.setup();
    const mockLogin = vi.fn().mockResolvedValue(undefined);
    mockUseAuth.mockReturnValue({ ...defaultAuthState, login: mockLogin });

    renderWithProviders(<Login />);

    await user.type(
      screen.getByPlaceholderText("you@example.com"),
      "test@example.com",
    );
    await user.type(screen.getByPlaceholderText("••••••••"), "password123");
    await user.click(screen.getByRole("button", { name: /Se connecter/ }));

    await waitFor(() => {
      expect(mockLogin).toHaveBeenCalled();
    });
    // Checkbox laissée cochée (défaut) → la clé doit avoir disparu
    expect(localStorage.getItem("auth_session_expiry")).toBeNull();
  });

  it("should set auth_session_expiry ~24h ahead on successful login when unchecked", async () => {
    const user = userEvent.setup();
    const mockLogin = vi.fn().mockResolvedValue(undefined);
    mockUseAuth.mockReturnValue({ ...defaultAuthState, login: mockLogin });

    renderWithProviders(<Login />);

    // Décocher avant submit
    const checkbox = screen.getByRole("checkbox", { name: /Rester connecté/i });
    await user.click(checkbox);
    expect(checkbox).not.toBeChecked();

    await user.type(
      screen.getByPlaceholderText("you@example.com"),
      "test@example.com",
    );
    await user.type(screen.getByPlaceholderText("••••••••"), "password123");

    const beforeMs = Date.now();
    await user.click(screen.getByRole("button", { name: /Se connecter/ }));

    await waitFor(() => {
      expect(mockLogin).toHaveBeenCalled();
    });

    const raw = localStorage.getItem("auth_session_expiry");
    expect(raw).not.toBeNull();
    const deadline = Number(raw);
    const TWENTY_FOUR_H_MS = 24 * 60 * 60 * 1000;
    // Tolère 10 s d'écart pour CI lente
    expect(deadline).toBeGreaterThanOrEqual(beforeMs + TWENTY_FOUR_H_MS - 10_000);
    expect(deadline).toBeLessThanOrEqual(Date.now() + TWENTY_FOUR_H_MS + 10_000);
  });

  it("should not show checkbox in register mode", async () => {
    const user = userEvent.setup();
    renderWithProviders(<Login />);

    // Toggle into register mode via "Créer un compte" button
    const registerToggle = screen.getAllByText(/Créer un compte/)[0];
    await user.click(registerToggle);

    expect(
      screen.queryByRole("checkbox", { name: /Rester connecté/i }),
    ).not.toBeInTheDocument();
  });

  it("should apply Stay signed in choice before Google OAuth redirect", async () => {
    const user = userEvent.setup();
    const mockLoginWithGoogle = vi.fn().mockResolvedValue(undefined);
    mockUseAuth.mockReturnValue({
      ...defaultAuthState,
      loginWithGoogle: mockLoginWithGoogle,
    });

    renderWithProviders(<Login />);

    // Décocher
    await user.click(screen.getByRole("checkbox", { name: /Rester connecté/i }));

    // Click Google login
    await user.click(
      screen.getByRole("button", { name: /Continuer avec Google/i }),
    );

    expect(mockLoginWithGoogle).toHaveBeenCalled();
    // La deadline 24h doit être posée AVANT le redirect (le mock résout
    // immédiatement, on peut donc lire la clé juste après).
    expect(localStorage.getItem("auth_session_expiry")).not.toBeNull();
  });
});

// ═══════════════════════════════════════════════════════════════════════════════
// 🎯 EDGE CASES
// ═══════════════════════════════════════════════════════════════════════════════

describe("Login Page - Edge Cases", () => {
  it("should accept email with special characters", async () => {
    const user = userEvent.setup();
    const mockLogin = vi.fn().mockResolvedValue(undefined);
    mockUseAuth.mockReturnValue({ ...defaultAuthState, login: mockLogin });

    renderWithProviders(<Login />);

    const emailInput = screen.getByPlaceholderText("you@example.com");
    const passwordInput = screen.getByPlaceholderText("••••••••");
    const button = screen.getByRole("button", { name: /Se connecter/ });

    await user.type(emailInput, "test+tag@example.co.uk");
    await user.type(passwordInput, "password123");
    await user.click(button);

    await waitFor(() => {
      expect(mockLogin).toHaveBeenCalledWith(
        "test+tag@example.co.uk",
        "password123",
      );
    });
  });

  // Typing a 108-char password char-by-char in userEvent is slow (~700-900ms
  // alone, more under parallel CI load). Raise the per-test timeout from the
  // default 5s to 15s to avoid flakiness when the suite runs concurrently.
  it("should accept very long password", { timeout: 15000 }, async () => {
    const user = userEvent.setup();
    const mockLogin = vi.fn().mockResolvedValue(undefined);
    mockUseAuth.mockReturnValue({ ...defaultAuthState, login: mockLogin });

    renderWithProviders(<Login />);

    const emailInput = screen.getByPlaceholderText("you@example.com");
    const passwordInput = screen.getByPlaceholderText("••••••••");
    const button = screen.getByRole("button", { name: /Se connecter/ });

    const longPassword = "password" + "x".repeat(100);

    await user.type(emailInput, "test@example.com");
    await user.type(passwordInput, longPassword);
    await user.click(button);

    await waitFor(() => {
      expect(mockLogin).toHaveBeenCalled();
    });
  });

  it("should show spinner (not form) when authLoading is true", () => {
    mockUseAuth.mockReturnValue({ ...defaultAuthState, isLoading: true });

    const { container } = renderWithProviders(<Login />);

    // Spinner est rendu, pas de bouton "Se connecter"
    expect(
      container.querySelector('[class*="border-accent-primary"]'),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /Se connecter/ }),
    ).not.toBeInTheDocument();
  });
});

// ═══════════════════════════════════════════════════════════════════════════════
// 🔐 DOUBLE AUTHENTIFICATION + MODE PRIVÉ
// ═══════════════════════════════════════════════════════════════════════════════

describe("Login Page - Two-factor authentication", () => {
  it("asks for the code when the password step answers mfa_required", async () => {
    const user = userEvent.setup();
    const mockLogin = vi.fn().mockRejectedValue(
      new ApiError("Code requis", 403, {
        detail: {
          code: "mfa_required",
          message: "Code requis",
          mfa_token: "mfa-token-123",
        },
      }),
    );
    const refreshUser = vi.fn().mockResolvedValue(undefined);
    mockUseAuth.mockReturnValue({
      ...defaultAuthState,
      login: mockLogin,
      refreshUser,
    });
    const verify = vi
      .spyOn(authApi, "verifyTwoFactor")
      .mockResolvedValue({ access_token: "a", refresh_token: "r" });

    renderWithProviders(<Login />);
    await user.type(
      screen.getByPlaceholderText("you@example.com"),
      "boss@example.com",
    );
    await user.type(screen.getByPlaceholderText("••••••••"), "password123");
    await user.click(screen.getByRole("button", { name: /Se connecter/ }));

    const codeInput = await screen.findByLabelText("Code de vérification");
    expect(screen.getByText("Double authentification")).toBeInTheDocument();
    // Une étape, pas un échec : aucun message d'erreur
    expect(screen.queryByText("Code requis")).not.toBeInTheDocument();

    await user.type(codeInput, "123456");
    await user.click(screen.getByRole("button", { name: /Vérifier/ }));

    await waitFor(() => {
      expect(verify).toHaveBeenCalledWith("mfa-token-123", "123456");
      expect(refreshUser).toHaveBeenCalledWith(true);
    });
  });

  it("starts at the code step when coming back from Google with ?mfa_token", async () => {
    renderWithProviders(<Login />, {
      routerProps: { initialEntries: ["/login?mfa_token=oauth-mfa"] },
    });
    expect(
      await screen.findByLabelText("Code de vérification"),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /Continuer avec Google/i }),
    ).not.toBeInTheDocument();
  });

  it("shows the wrong-code message and stays on the code step", async () => {
    const user = userEvent.setup();
    vi.spyOn(authApi, "verifyTwoFactor").mockRejectedValue(
      new ApiError("Code incorrect", 400, {
        detail: { code: "2fa_invalid_code", message: "Code incorrect" },
      }),
    );

    renderWithProviders(<Login />, {
      routerProps: { initialEntries: ["/login?mfa_token=oauth-mfa"] },
    });
    await user.type(
      await screen.findByLabelText("Code de vérification"),
      "000000",
    );
    await user.click(screen.getByRole("button", { name: /Vérifier/ }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      /Code incorrect/,
    );
    expect(screen.getByLabelText("Code de vérification")).toHaveValue("");
  });
});

describe("Login Page - Private mode", () => {
  it("closes sign-up when the API is private", async () => {
    vi.spyOn(authApi, "getAccessMode").mockResolvedValue({
      private_mode: true,
      registration_open: false,
    });

    const { container } = renderWithProviders(<Login />, {
      routerProps: { initialEntries: ["/login?tab=register"] },
    });

    expect(
      await screen.findByText(/Les inscriptions ouvriront au lancement/),
    ).toBeInTheDocument();
    expect(container.querySelector('button[type="submit"]')).toBeDisabled();
  });
});
