/**
 * TwoFactorStep — étape « code 2FA » de la connexion.
 */
import React from "react";
import { fireEvent, render, waitFor } from "@testing-library/react-native";

jest.mock("../../../contexts/ThemeContext", () => ({
  useTheme: () => ({
    colors: {
      textPrimary: "#fff",
      textSecondary: "#ccc",
      textTertiary: "#999",
    },
  }),
}));

jest.mock("../../ui/Input", () => {
  const { TextInput, Text, View } = jest.requireActual("react-native");
  return {
    Input: ({ error, ...props }: { error?: string }) => (
      <View>
        <TextInput {...props} />
        {error ? <Text>{error}</Text> : null}
      </View>
    ),
  };
});

jest.mock("../../ui/Button", () => {
  const { Pressable, Text } = jest.requireActual("react-native");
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
        accessibilityState={{ disabled: !!disabled }}
        onPress={disabled ? undefined : onPress}
      >
        <Text>{title}</Text>
      </Pressable>
    ),
  };
});

import { TwoFactorStep } from "../TwoFactorStep";
import { ApiError } from "../../../services/apiErrors";

describe("TwoFactorStep", () => {
  it("sends the 6-digit code", async () => {
    const onSubmit = jest.fn().mockResolvedValue(undefined);
    const screen = render(
      <TwoFactorStep onSubmit={onSubmit} onCancel={jest.fn()} />,
    );

    fireEvent.changeText(
      screen.getByLabelText("Code de vérification"),
      "12 34-56",
    );
    fireEvent.press(screen.getByText("Vérifier"));

    await waitFor(() => expect(onSubmit).toHaveBeenCalledWith("123456"));
  });

  it("does not send an incomplete code", () => {
    const onSubmit = jest.fn();
    const screen = render(
      <TwoFactorStep onSubmit={onSubmit} onCancel={jest.fn()} />,
    );

    fireEvent.changeText(screen.getByLabelText("Code de vérification"), "123");
    fireEvent.press(screen.getByText("Vérifier"));

    expect(onSubmit).not.toHaveBeenCalled();
  });

  it("shows a readable message for a wrong code and clears the field", async () => {
    const onSubmit = jest
      .fn()
      .mockRejectedValue(
        new ApiError("Code incorrect", 400, "2fa_invalid_code"),
      );
    const screen = render(
      <TwoFactorStep onSubmit={onSubmit} onCancel={jest.fn()} />,
    );

    fireEvent.changeText(
      screen.getByLabelText("Code de vérification"),
      "000000",
    );
    fireEvent.press(screen.getByText("Vérifier"));

    expect(
      await screen.findByText(
        "Code incorrect. Vérifiez l'heure de votre téléphone et réessayez.",
      ),
    ).toBeTruthy();
    expect(screen.getByLabelText("Code de vérification").props.value).toBe("");
  });

  it("accepts a recovery code", async () => {
    const onSubmit = jest.fn().mockResolvedValue(undefined);
    const screen = render(
      <TwoFactorStep onSubmit={onSubmit} onCancel={jest.fn()} />,
    );

    fireEvent.press(screen.getByText("Utiliser un code de secours"));
    fireEvent.changeText(
      screen.getByLabelText("Code de vérification"),
      "abcde-fghjk",
    );
    fireEvent.press(screen.getByText("Vérifier"));

    await waitFor(() => expect(onSubmit).toHaveBeenCalledWith("abcde-fghjk"));
  });

  it("goes back to the sign-in form", () => {
    const onCancel = jest.fn();
    const screen = render(
      <TwoFactorStep onSubmit={jest.fn()} onCancel={onCancel} />,
    );

    fireEvent.press(screen.getByText("Retour"));
    expect(onCancel).toHaveBeenCalled();
  });
});
