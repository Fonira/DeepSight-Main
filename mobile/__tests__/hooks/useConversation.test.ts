/**
 * useConversation — chat écrit d'une vidéo (les appels vocaux ont été retirés).
 *
 * 1. charge l'historique une fois par analyse
 * 2. envoie les questions au chat de l'analyse
 * 3. sans analyse : rien n'est envoyé ni chargé
 * 4. masque la voix transcrite de l'utilisateur des anciens appels
 */
import { renderHook, act } from "@testing-library/react-native";

const mockSendMessage = jest.fn();
const mockLoadHistory = jest.fn();
const mockUseChat = jest.fn();

jest.mock("../../src/hooks/useChat", () => ({
  useChat: (...args: unknown[]) => mockUseChat(...args),
}));

import { useConversation } from "../../src/hooks/useConversation";

const chatReturn = (messages: unknown[] = []) => ({
  messages,
  isLoading: false,
  sendMessage: mockSendMessage,
  loadHistory: mockLoadHistory,
});

describe("useConversation", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockUseChat.mockReturnValue(chatReturn());
  });

  it("charge l'historique une seule fois pour l'analyse", () => {
    const { rerender } = renderHook(() => useConversation({ summaryId: "42" }));
    rerender({});
    expect(mockUseChat).toHaveBeenCalledWith("42");
    expect(mockLoadHistory).toHaveBeenCalledTimes(1);
  });

  it("envoie la question au chat de l'analyse", () => {
    const { result } = renderHook(() => useConversation({ summaryId: "42" }));
    expect(result.current.canSendText).toBe(true);
    act(() => result.current.sendMessage("Pourquoi ?"));
    expect(mockSendMessage).toHaveBeenCalledWith("Pourquoi ?");
  });

  it("sans analyse, n'envoie et ne charge rien", () => {
    const { result } = renderHook(() => useConversation({}));
    expect(result.current.canSendText).toBe(false);
    expect(result.current.summaryId).toBeNull();
    act(() => result.current.sendMessage("Bonjour"));
    expect(mockSendMessage).not.toHaveBeenCalled();
    expect(mockLoadHistory).not.toHaveBeenCalled();
  });

  it("masque la voix transcrite de l'utilisateur des anciens appels", () => {
    mockUseChat.mockReturnValue(
      chatReturn([
        {
          id: "u",
          role: "user",
          content: "dit à voix haute",
          source: "voice",
          voice_speaker: "user",
          timestamp: "2026-12-01T09:00:00",
        },
        {
          id: "a",
          role: "assistant",
          content: "réponse",
          source: "voice",
          voice_speaker: "agent",
          timestamp: "2026-12-01T09:00:05",
        },
      ]),
    );
    const { result } = renderHook(() => useConversation({ summaryId: "1" }));
    expect(result.current.messages.map((m) => m.id)).toEqual(["a"]);
  });
});
