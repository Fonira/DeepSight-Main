/**
 * useVoiceChat.test.ts — Tests pour le hook useVoiceChat (React Native)
 *
 * Couvre : permissions micro, création session API, démarrage/arrêt ElevenLabs,
 * gestion quota, AppState background, timer, mute, cleanup.
 */

import { renderHook, act } from "@testing-library/react-native";
import { AppState } from "react-native";

// ─── Mocks ──────────────────────────────────────────────────────────────────

// Mock expo-av
const mockRequestPermissions = jest.fn();
const mockSetAudioMode = jest.fn();
jest.mock("expo-av", () => ({
  Audio: {
    requestPermissionsAsync: () => mockRequestPermissions(),
    setAudioModeAsync: (opts: unknown) => mockSetAudioMode(opts),
  },
  InterruptionModeIOS: { DoNotMix: 1, MixWithOthers: 0, DuckOthers: 2 },
  InterruptionModeAndroid: { DoNotMix: 1, MixWithOthers: 0, DuckOthers: 2 },
}));

// Mock expo-haptics
jest.mock("expo-haptics", () => ({
  impactAsync: jest.fn(),
  notificationAsync: jest.fn(),
  ImpactFeedbackStyle: { Light: "light", Medium: "medium", Heavy: "heavy" },
  NotificationFeedbackType: { Success: "success", Warning: "warning" },
}));

// Mock ElevenLabs React Native SDK
const mockStartSession = jest.fn();
const mockEndSession = jest.fn();
const mockSetMicMuted = jest.fn();
const mockConversation = {
  startSession: mockStartSession,
  endSession: mockEndSession,
  setMicMuted: mockSetMicMuted,
  status: "connected" as string,
  isSpeaking: false,
  canSendFeedback: false,
  getId: () => "test-conv-id",
  sendFeedback: jest.fn(),
  sendContextualUpdate: jest.fn(),
  sendUserMessage: jest.fn(),
  sendUserActivity: jest.fn(),
  sendMultimodalMessage: jest.fn(),
};

let capturedCallbacks: Record<string, Function> = {};

jest.mock("@elevenlabs/react-native", () => ({
  useConversation: (options?: Record<string, unknown>) => {
    // Capture callbacks for testing
    if (options) {
      capturedCallbacks = options as Record<string, Function>;
    }
    return mockConversation;
  },
  ElevenLabsProvider: ({ children }: { children: React.ReactNode }) => children,
}));

// Mock voiceApi
const mockCreateSession = jest.fn();
const mockAppendTranscript = jest.fn();
jest.mock("../../../services/api", () => ({
  voiceApi: {
    createSession: (...args: unknown[]) => mockCreateSession(...args),
    appendTranscript: (...args: unknown[]) => mockAppendTranscript(...args),
    getQuota: jest.fn(),
    getHistory: jest.fn(),
    getTranscript: jest.fn(),
  },
}));

// Mock AppState
let appStateCallback: ((state: string) => void) | null = null;
const mockRemove = jest.fn();
jest.spyOn(AppState, "addEventListener").mockImplementation(((
  _type: string,
  callback: (state: string) => void,
) => {
  appStateCallback = callback;
  return { remove: mockRemove } as unknown as ReturnType<
    typeof AppState.addEventListener
  >;
}) as any);

import { useVoiceChat, resetVoiceAvailabilityMemo } from "../useVoiceChat";

// ─── Helpers ────────────────────────────────────────────────────────────────

const defaultSessionResponse = {
  session_id: "sess_123",
  signed_url: "wss://api.elevenlabs.io/test",
  agent_id: "agent_abc",
  conversation_token: "livekit-jwt-token-test",
  expires_at: "2026-04-15T12:00:00Z",
  quota_remaining_minutes: 30,
  max_session_minutes: 10,
};

// ─── Tests ──────────────────────────────────────────────────────────────────

describe("useVoiceChat", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    jest.useFakeTimers();
    capturedCallbacks = {};
    resetVoiceAvailabilityMemo();

    // Default: permissions granted
    mockRequestPermissions.mockResolvedValue({ granted: true });
    mockSetAudioMode.mockResolvedValue(undefined);

    // Default: session created OK
    mockCreateSession.mockResolvedValue(defaultSessionResponse);
    mockAppendTranscript.mockResolvedValue({ ok: true });

    // Default: startSession resolves
    mockStartSession.mockResolvedValue(undefined);
    mockEndSession.mockResolvedValue(undefined);
  });

  afterEach(() => {
    jest.useRealTimers();
  });

  // ── Initial state ──

  it("retourne l'état initial idle", () => {
    const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

    expect(result.current.status).toBe("idle");
    expect(result.current.isSpeaking).toBe(false);
    expect(result.current.isMuted).toBe(false);
    expect(result.current.messages).toEqual([]);
    expect(result.current.elapsedSeconds).toBe(0);
    expect(result.current.error).toBeNull();
  });

  // ── start() flow ──

  it("demande la permission micro au start", async () => {
    const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

    await act(async () => {
      await result.current.start();
    });

    expect(mockRequestPermissions).toHaveBeenCalledTimes(1);
  });

  it("passe en erreur si permission micro refusée", async () => {
    mockRequestPermissions.mockResolvedValue({ granted: false });

    const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

    await act(async () => {
      await result.current.start();
    });

    expect(result.current.status).toBe("error");
    expect(result.current.error).toContain("micro");
  });

  it("crée une session API avec le bon summaryId", async () => {
    const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

    await act(async () => {
      await result.current.start();
    });

    expect(mockCreateSession).toHaveBeenCalledWith(
      expect.objectContaining({ summary_id: 42, language: "fr" }),
    );
  });

  it("démarre la session ElevenLabs avec le conversation_token LiveKit du backend", async () => {
    const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

    await act(async () => {
      await result.current.start();
    });

    // Quand le backend fournit un JWT LiveKit, le SDK RN doit le recevoir
    // directement (et pas l'agentId qui pointe vers l'endpoint public).
    expect(mockStartSession).toHaveBeenCalledWith(
      expect.objectContaining({
        conversationToken: "livekit-jwt-token-test",
      }),
    );
  });

  it("n'ouvre pas l'appel sans conversation_token (agents privés)", async () => {
    mockCreateSession.mockResolvedValueOnce({
      session_id: "sess_123",
      signed_url:
        "wss://api.elevenlabs.io/v1/convai/conversation?agent_id=agent_abc",
      agent_id: "agent_abc",
      conversation_token: null,
      expires_at: "2026-01-01T00:00:00Z",
      quota_remaining_minutes: 10,
      max_session_minutes: 5,
    });

    const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

    await act(async () => {
      await result.current.start();
    });

    expect(mockStartSession).not.toHaveBeenCalled();
    expect(result.current.status).toBe("error");
    expect(result.current.error).toBe(
      "Impossible de démarrer la session vocale. Réessayez. (jeton LiveKit absent)",
    );
  });

  it("démarre sans override client : l'agent n'en autorise aucun", async () => {
    const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

    await act(async () => {
      await result.current.start();
    });

    expect(mockStartSession).toHaveBeenCalledWith({
      conversationToken: "livekit-jwt-token-test",
    });
  });

  it("montre à l'admin la raison donnée par ElevenLabs", async () => {
    mockCreateSession.mockRejectedValue({
      status: 503,
      message: "Voice service is not configured properly.",
      detail: {
        code: "voice_service_unavailable",
        provider_error: {
          operation: "create_agent",
          status: 401,
          code: "missing_permissions",
          message: "missing the permission convai_write",
        },
      },
    });

    const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

    await act(async () => {
      await result.current.start();
    });

    expect(result.current.error).toBe(
      "Impossible de démarrer la session vocale. Réessayez. (ElevenLabs : 401 missing_permissions - missing the permission convai_write)",
    );
    expect(mockStartSession).not.toHaveBeenCalled();
  });

  it("dit quand les appels sont coupés côté serveur", async () => {
    mockCreateSession.mockRejectedValue({
      status: 503,
      detail: { code: "voice_call_disabled", message: "indisponible" },
    });

    const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

    await act(async () => {
      await result.current.start();
    });

    expect(result.current.error).toBe(
      "Les appels vocaux sont coupés pour le moment.",
    );
  });

  it("passe en quota_exceeded sur erreur 403", async () => {
    mockCreateSession.mockRejectedValue({ status: 403, message: "forbidden" });

    const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

    await act(async () => {
      await result.current.start();
    });

    expect(result.current.status).toBe("quota_exceeded");
    expect(result.current.error).toContain("Quota");
  });

  it("passe en erreur réseau sur TypeError", async () => {
    mockCreateSession.mockRejectedValue(new TypeError("Network error"));

    const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

    await act(async () => {
      await result.current.start();
    });

    expect(result.current.status).toBe("error");
    expect(result.current.error).toContain("connexion internet");
  });

  it("refuse de démarrer si summaryId invalide (NaN explicite)", async () => {
    const { result } = renderHook(() =>
      useVoiceChat({ summaryId: "not-a-number" }),
    );

    await act(async () => {
      await result.current.start();
    });

    // summaryId fourni mais non parseable → erreur ; sans summaryId du tout
    // → mode companion, c'est OK. Ici on teste l'invalidité explicite.
    expect(result.current.status).toBe("error");
    expect(mockCreateSession).not.toHaveBeenCalled();
  });

  // ── stop() ──

  it("appelle endSession et reset l'état au stop", async () => {
    const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

    // Start first
    await act(async () => {
      await result.current.start();
    });

    // Stop
    await act(async () => {
      await result.current.stop();
    });

    expect(mockEndSession).toHaveBeenCalled();
    expect(result.current.status).toBe("idle");
    expect(result.current.isMuted).toBe(false);
    expect(result.current.elapsedSeconds).toBe(0);
  });

  // ── toggleMute() ──

  it("toggle le mute et appelle setMicMuted du SDK", () => {
    const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

    act(() => {
      result.current.toggleMute();
    });

    expect(result.current.isMuted).toBe(true);
    expect(mockSetMicMuted).toHaveBeenCalledWith(true);

    act(() => {
      result.current.toggleMute();
    });

    expect(result.current.isMuted).toBe(false);
    expect(mockSetMicMuted).toHaveBeenCalledWith(false);
  });

  // ── Timer ──

  it("incrémente le timer chaque seconde", async () => {
    const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

    await act(async () => {
      await result.current.start();
    });

    act(() => {
      jest.advanceTimersByTime(3000);
    });

    expect(result.current.elapsedSeconds).toBe(3);
  });

  // ── AppState background ──

  it("arrête la session quand l'app passe en background", async () => {
    const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

    await act(async () => {
      await result.current.start();
    });

    // Simulate app going to background
    act(() => {
      appStateCallback?.("background");
    });

    expect(result.current.error).toContain("arrière-plan");
  });

  // ── onError callback ──

  it("appelle onError callback sur erreur", async () => {
    mockRequestPermissions.mockResolvedValue({ granted: false });
    const onError = jest.fn();

    const { result } = renderHook(() =>
      useVoiceChat({ summaryId: "42", onError }),
    );

    await act(async () => {
      await result.current.start();
    });

    expect(onError).toHaveBeenCalledWith(
      expect.stringContaining("micro"),
      "MICROPHONE_DENIED",
    );
  });

  // ── Service vocal indisponible (ElevenLabs non configuré → 503) ──

  it("crée la session AVANT de demander le micro", async () => {
    const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

    await act(async () => {
      await result.current.start();
    });

    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    expect(mockRequestPermissions).toHaveBeenCalledTimes(1);
    expect(mockCreateSession.mock.invocationCallOrder[0]).toBeLessThan(
      mockRequestPermissions.mock.invocationCallOrder[0],
    );
  });

  it("503 voice_service_unavailable : état unavailable, ni micro ni mode audio", async () => {
    mockCreateSession.mockRejectedValue({
      status: 503,
      code: "voice_service_unavailable",
      message: "Le service vocal est indisponible.",
    });
    const onError = jest.fn();

    const { result } = renderHook(() =>
      useVoiceChat({ summaryId: "42", onError }),
    );

    await act(async () => {
      await result.current.start();
    });

    expect(result.current.status).toBe("unavailable");
    expect(result.current.error).toContain("indisponible");
    expect(mockRequestPermissions).not.toHaveBeenCalled();
    expect(mockSetAudioMode).not.toHaveBeenCalled();
    expect(mockStartSession).not.toHaveBeenCalled();
    expect(onError).toHaveBeenCalledWith(
      expect.stringContaining("indisponible"),
      "SERVICE_UNAVAILABLE",
    );
  });

  it("mémorise l'indisponibilité : un second appel ne relance pas l'API", async () => {
    mockCreateSession.mockRejectedValue({ status: 503, code: "voice_service_unavailable" });

    const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

    await act(async () => {
      await result.current.start();
    });
    await act(async () => {
      await result.current.start();
    });

    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    expect(mockRequestPermissions).not.toHaveBeenCalled();
    expect(result.current.status).toBe("unavailable");
  });

  it("erreur réseau remontée par api.ts (ApiError status 0) → message réseau", async () => {
    mockCreateSession.mockRejectedValue({
      status: 0,
      code: "NETWORK_ERROR",
      message: "Network request failed",
    });

    const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

    await act(async () => {
      await result.current.start();
    });

    expect(result.current.status).toBe("error");
    expect(result.current.error).toContain("connexion internet");
  });

  // ── SDK callbacks ──

  it("ajoute un message quand le SDK émet onMessage", async () => {
    const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

    await act(async () => {
      await result.current.start();
    });

    // Simulate SDK message callback
    act(() => {
      capturedCallbacks.onMessage?.({
        message: "Bonjour !",
        source: "ai",
      });
    });

    expect(result.current.messages).toHaveLength(1);
    // timestamp + session : le fil du chat place la réplique et la retrouve
    // une fois persistée (cf. hooks/conversationFeed).
    expect(result.current.messages[0]).toEqual({
      text: "Bonjour !",
      source: "ai",
      timestamp: expect.any(Number),
      voiceSessionId: "sess_123",
    });
  });

  // ── Quota remaining ──

  it("stocke les minutes restantes depuis la réponse API", async () => {
    const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

    await act(async () => {
      await result.current.start();
    });

    expect(result.current.remainingMinutes).toBe(30);
  });

  // ── Prevents double start ──

  // ── Appel coupé : dire qui a raccroché (2026-12-02) ──
  it("dit que l'agent a raccroché quand l'appel se coupe tout seul", async () => {
    const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));
    await act(async () => {
      await result.current.start();
    });
    act(() => {
      capturedCallbacks.onConnect?.();
    });

    act(() => {
      capturedCallbacks.onDisconnect?.({ reason: "agent" });
    });

    expect(result.current.status).toBe("error");
    expect(result.current.error).toContain("L'agent a raccroché");
  });

  it("ne signale rien quand l'utilisateur raccroche", async () => {
    mockEndSession.mockImplementation(async () => {
      capturedCallbacks.onDisconnect?.({ reason: "user" });
    });
    const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));
    await act(async () => {
      await result.current.start();
    });
    act(() => {
      capturedCallbacks.onConnect?.();
    });

    await act(async () => {
      await result.current.stop();
    });

    expect(result.current.status).toBe("idle");
    expect(result.current.error).toBeNull();
    mockEndSession.mockReset();
  });

  it("garde l'appel ouvert après une erreur du SDK pendant la conversation", async () => {
    const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));
    await act(async () => {
      await result.current.start();
    });
    act(() => {
      capturedCallbacks.onConnect?.();
    });

    act(() => {
      capturedCallbacks.onError?.("Client tool with name x is not defined on client");
    });

    expect(result.current.status).toBe("listening");
    expect(result.current.error).toBeNull();
  });

  it("coupe et rouvre le micro pour le push-to-talk", async () => {
    const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

    act(() => {
      result.current.setMuted(true);
    });
    expect(mockSetMicMuted).toHaveBeenLastCalledWith(true);
    expect(result.current.isMuted).toBe(true);

    act(() => {
      result.current.setMuted(false);
    });
    expect(mockSetMicMuted).toHaveBeenLastCalledWith(false);
    expect(result.current.isMuted).toBe(false);
  });

  it("empêche le double démarrage", async () => {
    const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

    await act(async () => {
      await result.current.start();
    });

    // Simulate SDK callback → listening
    act(() => {
      capturedCallbacks.onConnect?.();
    });

    // Try to start again while listening
    await act(async () => {
      await result.current.start();
    });

    // Should only have called createSession once
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
  });

  // ════════════════════════════════════════════════════════════════════════
  // Spec #3 — agent_type, summaryId optionnel, sync bidir transcripts
  // ════════════════════════════════════════════════════════════════════════

  describe("Spec #3 — agent_type & summaryId optionnel", () => {
    it("transmet agent_type=companion sans summaryId au backend", async () => {
      const { result } = renderHook(() =>
        useVoiceChat({ agentType: "companion" }),
      );

      await act(async () => {
        await result.current.start();
      });

      expect(mockCreateSession).toHaveBeenCalledWith(
        expect.objectContaining({
          agent_type: "companion",
          summary_id: undefined,
          language: "fr",
        }),
      );
    });

    it("transmet agent_type=explorer + summary_id quand summaryId fourni", async () => {
      const { result } = renderHook(() =>
        useVoiceChat({ summaryId: "42", agentType: "explorer" }),
      );

      await act(async () => {
        await result.current.start();
      });

      expect(mockCreateSession).toHaveBeenCalledWith(
        expect.objectContaining({
          agent_type: "explorer",
          summary_id: 42,
          language: "fr",
        }),
      );
    });

    it("démarre en mode companion sans summaryId (FAB Library)", async () => {
      const { result } = renderHook(() =>
        useVoiceChat({ agentType: "companion" }),
      );

      await act(async () => {
        await result.current.start();
      });

      // Pas de summaryId → ne doit PAS échouer
      expect(result.current.status).not.toBe("error");
      expect(mockCreateSession).toHaveBeenCalled();
    });

    it("default agent_type = explorer si summaryId présent", async () => {
      const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

      await act(async () => {
        await result.current.start();
      });

      expect(mockCreateSession).toHaveBeenCalledWith(
        expect.objectContaining({ agent_type: "explorer", summary_id: 42 }),
      );
    });

    it("default agent_type = companion si summaryId absent", async () => {
      const { result } = renderHook(() => useVoiceChat({}));

      await act(async () => {
        await result.current.start();
      });

      expect(mockCreateSession).toHaveBeenCalledWith(
        expect.objectContaining({ agent_type: "companion" }),
      );
    });
  });

  describe("Spec #3 — sync bidir onMessage → appendTranscript", () => {
    it("appelle voiceApi.appendTranscript après réception d'un message user", async () => {
      const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

      await act(async () => {
        await result.current.start();
      });

      mockAppendTranscript.mockClear();

      // Simulate user transcript from SDK
      await act(async () => {
        capturedCallbacks.onMessage?.({
          message: "Bonjour assistant",
          source: "user",
        });
      });

      // Wait for async transcript append
      await act(async () => {
        await Promise.resolve();
      });

      expect(mockAppendTranscript).toHaveBeenCalledWith(
        expect.objectContaining({
          voice_session_id: "sess_123",
          speaker: "user",
          content: "Bonjour assistant",
          time_in_call_secs: expect.any(Number),
        }),
      );
    });

    it("appelle voiceApi.appendTranscript après réception d'un message agent", async () => {
      const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

      await act(async () => {
        await result.current.start();
      });

      mockAppendTranscript.mockClear();

      await act(async () => {
        capturedCallbacks.onMessage?.({
          message: "Bonjour, comment puis-je vous aider ?",
          source: "ai",
        });
      });

      await act(async () => {
        await Promise.resolve();
      });

      expect(mockAppendTranscript).toHaveBeenCalledWith(
        expect.objectContaining({
          voice_session_id: "sess_123",
          speaker: "agent",
          content: "Bonjour, comment puis-je vous aider ?",
          time_in_call_secs: expect.any(Number),
        }),
      );
    });

    it("ne crash pas si appendTranscript échoue (fire-and-forget)", async () => {
      mockAppendTranscript.mockRejectedValueOnce(new Error("network down"));

      const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

      await act(async () => {
        await result.current.start();
      });

      await act(async () => {
        capturedCallbacks.onMessage?.({
          message: "Test",
          source: "user",
        });
        await Promise.resolve();
      });

      // L'état du hook ne doit PAS basculer en erreur juste parce que
      // l'append a échoué — c'est bestbestebest-effort.
      expect(result.current.status).not.toBe("error");
    });

    it("n'envoie pas appendTranscript si pas de session_id (avant start)", async () => {
      const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

      // Pas de start → pas d'appel : l'événement n'appartient à aucun écran
      await act(async () => {
        capturedCallbacks.onMessage?.({
          message: "Test",
          source: "user",
        });
        await Promise.resolve();
      });

      expect(mockAppendTranscript).not.toHaveBeenCalled();
      expect(result.current.messages).toHaveLength(0);
    });
  });

  describe("événements du SDK partagé et fin d'appel", () => {
    it("sert l'écran qui a lancé l'appel, même si un autre a été rendu après", async () => {
      const caller = renderHook(() => useVoiceChat({ summaryId: "42" }));
      const other = renderHook(() => useVoiceChat({ summaryId: "7" }));

      await act(async () => {
        await caller.result.current.start();
      });
      // L'autre écran (onglet Hub monté) se re-rend après le lancement.
      other.rerender({});

      act(() => {
        capturedCallbacks.onConnect?.();
      });

      expect(caller.result.current.status).toBe("listening");
      expect(other.result.current.status).toBe("idle");
    });

    it("un nouvel appel remet au repos l'écran de l'appel précédent", async () => {
      const first = renderHook(() => useVoiceChat({ summaryId: "42" }));
      const second = renderHook(() => useVoiceChat({ summaryId: "7" }));

      await act(async () => {
        await first.result.current.start();
      });
      act(() => {
        capturedCallbacks.onConnect?.();
      });
      await act(async () => {
        await second.result.current.start();
      });

      expect(first.result.current.status).toBe("idle");
      expect(second.result.current.status).toBe("connecting");
    });

    it("raccroche quand l'écran de l'appel est fermé", async () => {
      const { result, unmount } = renderHook(() =>
        useVoiceChat({ summaryId: "42" }),
      );

      await act(async () => {
        await result.current.start();
      });
      mockEndSession.mockClear();

      await act(async () => {
        unmount();
        await Promise.resolve();
      });

      expect(mockEndSession).toHaveBeenCalledTimes(1);
    });

    it("ne raccroche rien au démontage sans appel en cours", async () => {
      const { unmount } = renderHook(() => useVoiceChat({ summaryId: "42" }));

      await act(async () => {
        unmount();
        await Promise.resolve();
      });

      expect(mockEndSession).not.toHaveBeenCalled();
    });

    it("garde l'erreur affichée quand LiveKit coupe après un échec de connexion", async () => {
      const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

      await act(async () => {
        await result.current.start();
      });
      act(() => {
        capturedCallbacks.onError?.("could not establish signal connection");
        capturedCallbacks.onDisconnect?.({ reason: "user" });
      });

      expect(result.current.status).toBe("error");
      expect(result.current.error).toBe(
        "Connexion à l'appel impossible. (could not establish signal connection)",
      );
    });

    it("clearError efface l'erreur et remet l'appel au repos", async () => {
      mockRequestPermissions.mockResolvedValue({ granted: false });
      const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

      await act(async () => {
        await result.current.start();
      });
      act(() => {
        result.current.clearError();
      });

      expect(result.current.error).toBeNull();
      expect(result.current.status).toBe("idle");
    });

    it("ne coupe pas l'appel quand iOS passe l'app en inactive", async () => {
      const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

      await act(async () => {
        await result.current.start();
      });
      mockEndSession.mockClear();

      act(() => {
        appStateCallback?.("inactive");
      });

      expect(mockEndSession).not.toHaveBeenCalled();
      expect(result.current.error).toBeNull();
    });
  });

  describe("refus de POST /api/voice/session", () => {
    const refuse = async (error: unknown) => {
      mockCreateSession.mockRejectedValue(error);
      const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));
      await act(async () => {
        await result.current.start();
      });
      return result;
    };

    it("plan sans appels vocaux (403 voice_not_available)", async () => {
      const result = await refuse({
        status: 403,
        detail: { code: "voice_not_available", message: "not available" },
      });
      expect(result.current.status).toBe("quota_exceeded");
      expect(result.current.error).toBe(
        "Les appels vocaux ne sont pas inclus dans votre plan.",
      );
    });

    it("essai déjà utilisé (402 voice_quota_blocked)", async () => {
      const result = await refuse({
        status: 402,
        detail: { code: "voice_quota_blocked", reason: "trial_used" },
      });
      expect(result.current.status).toBe("quota_exceeded");
      expect(result.current.error).toContain("essai");
    });

    it("service ElevenLabs indisponible sans détail (503)", async () => {
      const result = await refuse({
        status: 503,
        detail: { code: "voice_service_error", message: "unavailable" },
      });
      expect(result.current.status).toBe("error");
      expect(result.current.error).toBe(
        "Le service vocal est indisponible pour le moment. Réessayez dans quelques minutes.",
      );
    });

    it("délai dépassé (408 TIMEOUT de l'ApiError)", async () => {
      const result = await refuse({ status: 408, code: "TIMEOUT" });
      expect(result.current.error).toContain("trop de temps");
    });

    it("hors ligne (ApiError OFFLINE)", async () => {
      const result = await refuse({ status: 0, code: "OFFLINE" });
      expect(result.current.error).toContain("connexion internet");
    });

    it("session expirée (401)", async () => {
      const result = await refuse({ status: 401, code: "SESSION_EXPIRED" });
      expect(result.current.error).toContain("Reconnectez-vous");
    });
  });

  describe("Spec #3 — sendUserMessage (injection chat texte → voix)", () => {
    it("expose sendUserMessage qui appelle conversation.sendUserMessage", async () => {
      const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

      await act(async () => {
        await result.current.start();
      });

      act(() => {
        result.current.sendUserMessage?.("Question texte injectée");
      });

      expect(mockConversation.sendUserMessage).toHaveBeenCalledWith(
        "Question texte injectée",
      );
    });

    it("sendUserMessage est no-op si pas démarré", () => {
      const { result } = renderHook(() => useVoiceChat({ summaryId: "42" }));

      // Pas de start → pas de session → no-op
      expect(() => {
        result.current.sendUserMessage?.("Texte");
      }).not.toThrow();
    });
  });
});
