/**
 * Tests for ConversationHeader.
 * Verifies callbacks + haptics on close + title rendering (no voice controls).
 */
import React from "react";
import { render, fireEvent } from "@testing-library/react-native";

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

jest.mock("../../../src/utils/haptics", () => ({
  haptics: {
    selection: jest.fn(() => Promise.resolve()),
    light: jest.fn(() => Promise.resolve()),
    medium: jest.fn(() => Promise.resolve()),
    heavy: jest.fn(() => Promise.resolve()),
    success: jest.fn(() => Promise.resolve()),
    warning: jest.fn(() => Promise.resolve()),
    error: jest.fn(() => Promise.resolve()),
  },
}));

import { ConversationHeader } from "../../../src/components/conversation/ConversationHeader";
import { haptics } from "../../../src/utils/haptics";

const baseProps = {
  videoTitle: "Comment programmer en TypeScript",
  channelName: "Tech Channel",
  platform: "youtube" as const,
  onClose: jest.fn(),
};

describe("ConversationHeader", () => {
  beforeEach(() => {
    jest.clearAllMocks();
  });

  it("renders title + channel", () => {
    const { getByText } = render(<ConversationHeader {...baseProps} />);
    expect(getByText("Comment programmer en TypeScript")).toBeTruthy();
    expect(getByText("Tech Channel")).toBeTruthy();
  });

  it("renders YT badge for youtube platform", () => {
    const { getByText } = render(<ConversationHeader {...baseProps} />);
    expect(getByText("YT")).toBeTruthy();
  });

  it("renders TikTok badge for tiktok platform", () => {
    const { getByText } = render(
      <ConversationHeader {...baseProps} platform="tiktok" />,
    );
    expect(getByText("TikTok")).toBeTruthy();
  });

  it("has no voice minutes nor voice settings any more", () => {
    const { queryByTestId, queryByLabelText } = render(
      <ConversationHeader {...baseProps} />,
    );
    expect(queryByTestId("header-settings")).toBeNull();
    expect(queryByLabelText("Paramètres vocaux")).toBeNull();
  });

  it("fires haptics.light + onClose on close tap", () => {
    const onClose = jest.fn();
    const { getByTestId } = render(
      <ConversationHeader {...baseProps} onClose={onClose} />,
    );
    fireEvent.press(getByTestId("header-close"));
    expect(haptics.light).toHaveBeenCalled();
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
