/**
 * Tests — SidePanel principal (App.tsx)
 * Fichier source : src/sidepanel/App.tsx
 */

import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { resetChromeMocks } from "../setup/chrome-api-mock";
import { App } from "../../src/sidepanel/App";
import { FEATURES } from "../../src/utils/features";

// Mock useTranslation to avoid chrome.storage.sync dependency in tests
jest.mock("../../src/i18n/useTranslation", () => ({
  // Vraies traductions FR : un dictionnaire partiel cassait le rendu dès
  // qu'un composant lisait une clé absente.
  useTranslation: () => ({
    t: jest.requireActual("../../src/i18n/fr.json"),
    language: "fr",
    setLanguage: jest.fn(),
  }),
}));

const fr = jest.requireActual("../../src/i18n/fr.json") as {
  login: { guestButton: string };
  guest: { banner: string };
  errors: { privateMode: string };
};

beforeEach(() => {
  resetChromeMocks();
});

// ── Render sans crash ──
describe("App — rendering", () => {
  it("renders without crashing", () => {
    // Mock CHECK_AUTH to return not authenticated
    (chrome.runtime.sendMessage as jest.Mock).mockResolvedValue({
      authenticated: false,
    });

    const { container } = render(<App />);
    expect(container.querySelector(".app-container")).toBeTruthy();
  });

  it("shows loading state initially", () => {
    // Make sendMessage hang so we stay in loading
    (chrome.runtime.sendMessage as jest.Mock).mockReturnValue(
      new Promise(() => {}),
    );

    const { container } = render(<App />);
    expect(container.querySelector(".loading-view")).toBeTruthy();
  });
});

// ── État non-connecté → login view ──
describe("App — unauthenticated state", () => {
  beforeEach(() => {
    (chrome.runtime.sendMessage as jest.Mock).mockResolvedValue({
      authenticated: false,
    });
  });

  it("shows login view when not authenticated", async () => {
    render(<App />);

    await waitFor(() => {
      expect(screen.getByText("Se connecter")).toBeInTheDocument();
    });
  });

  it("shows email and password inputs", async () => {
    render(<App />);

    await waitFor(() => {
      expect(screen.getByPlaceholderText("Adresse e-mail")).toBeInTheDocument();
      expect(screen.getByPlaceholderText("Mot de passe")).toBeInTheDocument();
    });
  });

  it("shows Google login button", async () => {
    render(<App />);

    await waitFor(() => {
      expect(screen.getByText("Continuer avec Google")).toBeInTheDocument();
    });
  });

  it("shows guest mode button", async () => {
    render(<App />);

    await waitFor(() => {
      expect(
        screen.getByText(fr.login.guestButton),
      ).toBeInTheDocument();
    });
  });

  it("shows tagline", async () => {
    render(<App />);

    await waitFor(() => {
      expect(
        screen.getByText("Ne subissez plus vos vidéos — interrogez-les."),
      ).toBeInTheDocument();
    });
  });
});

// ── Login flow ──
/** Réponses du SW par action (l'ordre des appels varie selon les vues). */
function mockSwByAction(responses: Record<string, unknown>): void {
  (chrome.runtime.sendMessage as jest.Mock).mockImplementation(
    (msg: { action?: string }) =>
      Promise.resolve(responses[msg?.action ?? ""] ?? {}),
  );
}

describe("App — login flow", () => {
  it("transitions to main view on successful login", async () => {
    const user = userEvent.setup();

    mockSwByAction({
      CHECK_AUTH: { authenticated: false },
      LOGIN: {
        success: true,
        user: {
          id: 1,
          username: "alice",
          email: "a@b.com",
          plan: "free",
          credits: 100,
          credits_monthly: 150,
        },
      },
      GET_PLAN: {
        success: true,
        plan: {
          plan_name: "Gratuit",
          plan_id: "free",
          monthly_analyses: 3,
          analyses_this_month: 0,
          credits: 100,
          credits_monthly: 150,
          features: {},
        },
      },
    });

    render(<App />);

    // Wait for login view
    await waitFor(() => {
      expect(screen.getByPlaceholderText("Adresse e-mail")).toBeInTheDocument();
    });

    // Fill form
    await user.type(
      screen.getByPlaceholderText("Adresse e-mail"),
      "alice@test.com",
    );
    await user.type(screen.getByPlaceholderText("Mot de passe"), "password123");

    // Submit
    const submitBtn = screen.getByText("Se connecter");
    await user.click(submitBtn);

    // Should transition to main view
    await waitFor(() => {
      // Main view has the logout button or video detection
      expect(
        screen.queryByPlaceholderText("Adresse e-mail"),
      ).not.toBeInTheDocument();
    });
  });

  it("shows error on failed login", async () => {
    const user = userEvent.setup();

    mockSwByAction({
      CHECK_AUTH: { authenticated: false },
      LOGIN: { success: false, error: "Invalid credentials" },
    });

    render(<App />);

    await waitFor(() => {
      expect(screen.getByPlaceholderText("Adresse e-mail")).toBeInTheDocument();
    });

    await user.type(
      screen.getByPlaceholderText("Adresse e-mail"),
      "bad@test.com",
    );
    await user.type(screen.getByPlaceholderText("Mot de passe"), "wrong");
    await user.click(screen.getByText("Se connecter"));

    await waitFor(() => {
      expect(screen.getByText("Invalid credentials")).toBeInTheDocument();
    });
  });
});

// ── État connecté → main view ──
describe("App — authenticated state", () => {
  beforeEach(() => {
    const mockUser = {
      id: 1,
      username: "alice",
      email: "alice@test.com",
      plan: "pro",
      credits: 12000,
      credits_monthly: 15000,
    };

    (chrome.runtime.sendMessage as jest.Mock)
      .mockResolvedValueOnce({ authenticated: true, user: mockUser }) // CHECK_AUTH
      .mockResolvedValueOnce({
        success: true,
        plan: {
          plan_name: "Pro",
          plan_id: "pro",
          monthly_analyses: 200,
          analyses_this_month: 42,
          credits: 12000,
          credits_monthly: 15000,
          features: {},
        },
      }); // GET_PLAN

    // Mock tabs.query — supporte Promise pattern (Browser polyfill MV3) ET
    // legacy callback pattern. Sans la garde `if (cb)`, l'appel Browser
    // polyfill (sans callback) crashait le process Node entier sur
    // `cb is not a function` après le merge PR #147 SidePanel V3.
    (chrome.tabs.query as jest.Mock).mockImplementation(
      (_q: unknown, cb?: (tabs: unknown[]) => void) => {
        const tabs = [
          {
            id: 1,
            url: "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            title: "Test Video",
          },
        ];
        if (typeof cb === "function") cb(tabs);
        return Promise.resolve(tabs);
      },
    );
  });

  it("shows main view with video detection", async () => {
    render(<App />);

    await waitFor(() => {
      // Should show the video title or related content
      expect(
        screen.queryByPlaceholderText("Adresse e-mail"),
      ).not.toBeInTheDocument();
    });
  });
});

describe("App — private mode", () => {
  it("shows the private-mode message instead of [object Object]", async () => {
    const user = userEvent.setup();
    mockSwByAction({
      CHECK_AUTH: { authenticated: false },
      LOGIN: {
        success: false,
        error: "DeepSight est temporairement en accès privé (maintenance).",
        errorCode: "private_mode",
        httpStatus: 403,
      },
    });

    render(<App />);
    await waitFor(() => {
      expect(screen.getByPlaceholderText("Adresse e-mail")).toBeInTheDocument();
    });
    await user.type(screen.getByPlaceholderText("Adresse e-mail"), "a@b.c");
    await user.type(screen.getByPlaceholderText("Mot de passe"), "secret");
    await user.click(screen.getByText("Se connecter"));

    await waitFor(() => {
      expect(screen.getByText(fr.errors.privateMode)).toBeInTheDocument();
    });
    expect(screen.queryByText(/object Object/)).not.toBeInTheDocument();
  });
});

describe("App — two-factor authentication", () => {
  const mfaRequired = {
    success: false,
    error: "Saisissez le code à 6 chiffres de votre application d'authentification.",
    errorCode: "mfa_required",
    httpStatus: 403,
    errorDetail: { code: "mfa_required", mfa_token: "mfa-token-1" },
  };

  async function signInWithPassword(
    user: ReturnType<typeof userEvent.setup>,
  ): Promise<void> {
    render(<App />);
    await waitFor(() => {
      expect(screen.getByPlaceholderText("Adresse e-mail")).toBeInTheDocument();
    });
    await user.type(screen.getByPlaceholderText("Adresse e-mail"), "a@b.c");
    await user.type(screen.getByPlaceholderText("Mot de passe"), "secret");
    await user.click(screen.getByText("Se connecter"));
  }

  it("asks for the code, then sends VERIFY_2FA with the mfa_token", async () => {
    const user = userEvent.setup();
    mockSwByAction({
      CHECK_AUTH: { authenticated: false },
      LOGIN: mfaRequired,
      VERIFY_2FA: {
        success: true,
        user: { id: 1, username: "boss", email: "a@b.c", plan: "expert", credits: 1 },
      },
    });

    await signInWithPassword(user);
    const codeInput = await screen.findByLabelText("Code de vérification");
    // Une étape, pas une erreur
    expect(document.querySelector(".login-error")).toBeNull();

    await user.type(codeInput, "123456");
    await user.click(screen.getByText("Vérifier"));

    await waitFor(() => {
      expect(chrome.runtime.sendMessage).toHaveBeenCalledWith({
        action: "VERIFY_2FA",
        data: { mfaToken: "mfa-token-1", code: "123456" },
      });
    });
    await waitFor(() => {
      expect(screen.queryByLabelText("Code de vérification")).not.toBeInTheDocument();
    });
  });

  it("shows the wrong-code message and lets the user retry", async () => {
    const user = userEvent.setup();
    mockSwByAction({
      CHECK_AUTH: { authenticated: false },
      LOGIN: mfaRequired,
      VERIFY_2FA: {
        success: false,
        error: "Code incorrect.",
        errorCode: "2fa_invalid_code",
        httpStatus: 400,
      },
    });

    await signInWithPassword(user);
    await user.type(await screen.findByLabelText("Code de vérification"), "000000");
    await user.click(screen.getByText("Vérifier"));

    expect(
      await screen.findByText(
        "Code incorrect. Vérifiez l'heure de votre téléphone et réessayez.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Code de vérification")).toHaveValue("");
  });

  it("goes back to the sign-in form", async () => {
    const user = userEvent.setup();
    mockSwByAction({ CHECK_AUTH: { authenticated: false }, LOGIN: mfaRequired });

    await signInWithPassword(user);
    await screen.findByLabelText("Code de vérification");
    await user.click(screen.getByText("Retour"));

    expect(await screen.findByPlaceholderText("Adresse e-mail")).toBeInTheDocument();
  });
});

// ── voice_available relu sur l'API à l'ouverture ──
describe("App — voix suivant l'API", () => {
  it("re-reads the user on open, so the call button follows voice_available", async () => {
    const storedUser = {
      id: 1,
      username: "alice",
      email: "alice@test.com",
      plan: "pro",
      credits: 12000,
      credits_monthly: 15000,
    };
    mockSwByAction({
      CHECK_AUTH: { authenticated: true, user: storedUser },
      GET_PLAN: {
        success: true,
        plan: {
          plan_name: "Pro",
          plan_id: "pro",
          monthly_analyses: 25,
          analyses_this_month: 0,
          credits: 12000,
          credits_monthly: 15000,
          features: {},
        },
      },
      // L'API a ElevenLabs branché depuis le dernier login.
      GET_USER: { success: true, user: { ...storedUser, voice_available: true } },
    });
    (chrome.tabs.query as jest.Mock).mockImplementation(
      (_q: unknown, cb?: (tabs: unknown[]) => void) => {
        const tabs = [
          {
            id: 1,
            url: "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            title: "Test Video",
          },
        ];
        if (typeof cb === "function") cb(tabs);
        return Promise.resolve(tabs);
      },
    );

    render(<App />);

    await waitFor(() => {
      expect(document.querySelector("button.voice-call-btn")).not.toBeNull();
    });
    expect(chrome.runtime.sendMessage).toHaveBeenCalledWith(
      expect.objectContaining({ action: "GET_USER" }),
    );
  });
});

// ── Build sans voix ──
describe("App — build sans voix", () => {
  beforeEach(() => {
    FEATURES.voice = false;
  });

  afterEach(() => {
    FEATURES.voice = true;
    delete (chrome.storage as unknown as { session?: unknown }).session;
  });

  it("ignores a pending voice call left in session storage and purges it", async () => {
    const get = jest.fn().mockResolvedValue({
      pendingVoiceCall: { videoId: "abc123", videoTitle: "Vidéo" },
      voicePanelContext: { summaryId: null, videoId: null },
    });
    const remove = jest.fn().mockResolvedValue(undefined);
    (chrome.storage as unknown as { session: unknown }).session = {
      get,
      remove,
    };
    mockSwByAction({ CHECK_AUTH: { authenticated: false } });

    render(<App />);

    await waitFor(() => {
      expect(screen.getByPlaceholderText("Adresse e-mail")).toBeInTheDocument();
    });
    expect(screen.queryByTestId("conversation-view")).not.toBeInTheDocument();
    expect(get).not.toHaveBeenCalledWith("pendingVoiceCall");
    expect(remove).toHaveBeenCalledWith("pendingVoiceCall");
    expect(remove).toHaveBeenCalledWith("voicePanelContext");
  });
});

// ── Guest mode ──
describe("App — guest mode", () => {
  it("enters guest mode when clicking guest button", async () => {
    const user = userEvent.setup();

    (chrome.runtime.sendMessage as jest.Mock).mockResolvedValueOnce({
      authenticated: false,
    });

    // Mock tabs.query — supporte Promise pattern (Browser polyfill MV3) ET
    // legacy callback. Garde `if (cb)` indispensable post-merge PR #147.
    (chrome.tabs.query as jest.Mock).mockImplementation(
      (_q: unknown, cb?: (tabs: unknown[]) => void) => {
        const tabs = [
          {
            id: 1,
            url: "https://www.youtube.com/watch?v=test123",
            title: "Test",
          },
        ];
        if (typeof cb === "function") cb(tabs);
        return Promise.resolve(tabs);
      },
    );

    render(<App />);

    await waitFor(() => {
      expect(
        screen.getByText(fr.login.guestButton),
      ).toBeInTheDocument();
    });

    await user.click(
      screen.getByText(fr.login.guestButton),
    );

    await waitFor(() => {
      // Should show guest banner and main view
      expect(screen.getByText(fr.guest.banner)).toBeInTheDocument();
    });
  });
});
