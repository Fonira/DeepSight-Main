/**
 * Tests for ConversationContent — chat d'une vidéo, avec dictée.
 *
 * Covers :
 * - rendu sans Modal (header + fil + saisie)
 * - compteur de questions selon le plan
 * - bulles texte, et répliques d'anciens appels vocaux (badge micro)
 * - plus de commandes d'appel vocal : le micro dicte
 * - le texte dicté s'ajoute au brouillon, sans être envoyé
 * - dictée lancée à l'ouverture depuis la barre « Pose une question »
 * - saisie verrouillée sans analyse
 * - onMenuPress (mode embarqué)
 */
import React from "react";
import { render, fireEvent } from "@testing-library/react-native";

// ─── Mocks ───
const mockSendMessage = jest.fn();
const mockUseConversation = jest.fn();
const mockStartDictation = jest.fn();
let mockDictatedText = "texte dicté";

jest.mock("../../../src/hooks/useConversation", () => ({
  useConversation: (...args: unknown[]) => mockUseConversation(...args),
}));

jest.mock("../../../src/hooks/useDictation", () => {
  const actual = jest.requireActual("../../../src/hooks/useDictation");
  return {
    appendDictation: actual.appendDictation,
    useDictation: ({ onText }: { onText: (text: string) => void }) => ({
      state: "idle",
      seconds: 0,
      start: mockStartDictation,
      stop: jest.fn(),
      toggle: () => onText(mockDictatedText),
    }),
  };
});

// Mock ThemeContext
jest.mock("../../../src/contexts/ThemeContext", () => {
  const { darkColors } = jest.requireActual("../../../src/theme/colors");
  return {
    useTheme: () => ({
      colors: darkColors,
      isDark: true,
      theme: "dark" as const,
      setTheme: jest.fn(),
      toggleTheme: jest.fn(),
    }),
  };
});

// Mock react-native-markdown-display
jest.mock("react-native-markdown-display", () => {
  const React = require("react");
  const { Text } = require("react-native");
  return {
    __esModule: true,
    default: ({ children }: { children: string }) =>
      React.createElement(Text, null, children),
  };
});

// Mock AnalysisSheet (uses useQuery + bottom-sheet)
jest.mock("../../../src/components/conversation/AnalysisSheet", () => {
  const React = require("react");
  const { View } = require("react-native");
  return {
    AnalysisSheet: React.forwardRef(() => React.createElement(View, null)),
  };
});

import { ConversationContent } from "../../../src/components/conversation/ConversationContent";
import type { UnifiedMessage } from "../../../src/hooks/useConversation";
import { useAuthStore } from "../../../src/stores/authStore";
import type { User } from "../../../src/types";

const baseTimestamp = Date.now();

const defaultReturn = (overrides = {}) => ({
  messages: [] as UnifiedMessage[],
  summaryId: "1",
  sendMessage: mockSendMessage,
  isLoading: false,
  canSendText: true,
  ...overrides,
});

describe("ConversationContent", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockDictatedText = "texte dicté";
  });

  it("renders without Modal wrapper (embedded-friendly)", () => {
    mockUseConversation.mockReturnValue(defaultReturn());
    const { getByText, queryByLabelText } = render(
      <ConversationContent summaryId="1" videoTitle="Some video" />,
    );
    expect(getByText("Conversation")).toBeTruthy();
    expect(getByText("Pose une question sur cette vidéo...")).toBeTruthy();
    expect(queryByLabelText("Fermer")).toBeNull();
  });

  describe("compteur de questions selon le plan", () => {
    const oneUserMessage = () =>
      defaultReturn({
        messages: [
          {
            id: "u1",
            role: "user",
            content: "Question 1",
            source: "text",
            timestamp: baseTimestamp,
          },
        ] as UnifiedMessage[],
      });

    afterEach(() => {
      useAuthStore.setState({ user: null });
    });

    it("plan Free : 1/5 questions", () => {
      useAuthStore.setState({ user: { plan: "free" } as unknown as User });
      mockUseConversation.mockReturnValue(oneUserMessage());
      const { getByText } = render(
        <ConversationContent summaryId="1" videoTitle="V" />,
      );
      expect(getByText("1/5 questions")).toBeTruthy();
    });

    it("plan unlimited (admin) : pas de plafond affiché", () => {
      useAuthStore.setState({ user: { plan: "unlimited" } as unknown as User });
      mockUseConversation.mockReturnValue(oneUserMessage());
      const { getByText } = render(
        <ConversationContent summaryId="1" videoTitle="V" />,
      );
      expect(getByText("1 question")).toBeTruthy();
    });
  });

  it("renders chat bubbles with user/assistant differentiation", () => {
    mockUseConversation.mockReturnValue(
      defaultReturn({
        messages: [
          {
            id: "u1",
            role: "user",
            content: "Hi",
            source: "text",
            timestamp: baseTimestamp,
          },
          {
            id: "a1",
            role: "assistant",
            content: "Hello back",
            source: "text",
            timestamp: baseTimestamp + 1000,
          },
        ] as UnifiedMessage[],
      }),
    );
    const { getByText } = render(
      <ConversationContent summaryId="1" videoTitle="Some video" />,
    );
    expect(getByText("Hi")).toBeTruthy();
    expect(getByText("Hello back")).toBeTruthy();
  });

  it("still shows replies from old voice calls, with the mic badge", () => {
    mockUseConversation.mockReturnValue(
      defaultReturn({
        messages: [
          {
            id: "av1",
            role: "assistant",
            content: "Voiced reply",
            source: "voice",
            voiceSpeaker: "agent",
            timestamp: baseTimestamp,
          },
        ] as UnifiedMessage[],
      }),
    );
    const { getByTestId } = render(
      <ConversationContent summaryId="1" videoTitle="Some video" />,
    );
    expect(getByTestId("voice-badge-mic")).toBeTruthy();
  });

  it("has no voice call controls: the mic dictates", () => {
    mockUseConversation.mockReturnValue(defaultReturn());
    const { getByTestId, queryByLabelText } = render(
      <ConversationContent summaryId="1" videoTitle="Some video" />,
    );
    expect(getByTestId("dictation-button")).toBeTruthy();
    expect(queryByLabelText("Démarrer un appel vocal")).toBeNull();
    expect(queryByLabelText("Paramètres vocaux")).toBeNull();
  });

  it("appends the dictated text to the draft without sending it", () => {
    mockUseConversation.mockReturnValue(defaultReturn());
    const { getByTestId, getByLabelText } = render(
      <ConversationContent
        summaryId="1"
        videoTitle="Some video"
        prefillQuery="Explique"
      />,
    );
    fireEvent.press(getByTestId("dictation-button"));
    expect(getByLabelText("Champ de message").props.value).toBe(
      "Explique texte dicté",
    );
    expect(mockSendMessage).not.toHaveBeenCalled();
  });

  it("starts dictation on open when asked (ask bar mic)", () => {
    mockUseConversation.mockReturnValue(defaultReturn());
    render(<ConversationContent summaryId="1" videoTitle="V" startDictation />);
    expect(mockStartDictation).toHaveBeenCalledTimes(1);
  });

  it("locks the input and dictation when there is no analysis", () => {
    mockUseConversation.mockReturnValue(
      defaultReturn({ summaryId: null, canSendText: false }),
    );
    const { getByLabelText, getByPlaceholderText, getByTestId } = render(
      <ConversationContent videoTitle="Discussion" startDictation />,
    );
    expect(getByLabelText("Champ de message").props.editable).toBe(false);
    expect(
      getByPlaceholderText("Ouvre une analyse pour poser une question"),
    ).toBeTruthy();
    expect(
      getByTestId("dictation-button").props.accessibilityState.disabled,
    ).toBe(true);
    expect(mockStartDictation).not.toHaveBeenCalled();
  });

  it("accepts onMenuPress callback prop (Hub tab embedded mode)", () => {
    const onMenuPress = jest.fn();
    mockUseConversation.mockReturnValue(defaultReturn());
    const { getByLabelText } = render(
      <ConversationContent
        summaryId="1"
        videoTitle="Some video"
        onMenuPress={onMenuPress}
      />,
    );
    fireEvent.press(getByLabelText("Conversations"));
    expect(onMenuPress).toHaveBeenCalled();
  });
});
