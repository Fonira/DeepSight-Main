/**
 * La racine ne prend le toucher que pour fermer le clavier ouvert : sinon,
 * sur iOS, toute ScrollView en dessous refusait de défiler (un ancêtre
 * « répondeur » JS désactive le défilement natif).
 */
import React from "react";
import { Keyboard, Text } from "react-native";
import { render } from "@testing-library/react-native";
import {
  DismissKeyboardView,
  shouldCaptureTouchForKeyboard,
} from "../DismissKeyboardView";

describe("DismissKeyboardView", () => {
  afterEach(() => {
    jest.restoreAllMocks();
  });

  it("never takes a touch while the keyboard is closed", () => {
    jest.spyOn(Keyboard, "isVisible").mockReturnValue(false);
    expect(shouldCaptureTouchForKeyboard()).toBe(false);
  });

  it("takes a touch on empty space while the keyboard is open", () => {
    jest.spyOn(Keyboard, "isVisible").mockReturnValue(true);
    expect(shouldCaptureTouchForKeyboard()).toBe(true);
  });

  it("closes the keyboard when the captured touch ends", () => {
    const dismiss = jest
      .spyOn(Keyboard, "dismiss")
      .mockImplementation(() => undefined);
    const screen = render(
      <DismissKeyboardView testID="root">
        <Text>contenu</Text>
      </DismissKeyboardView>,
    );

    screen.getByTestId("root").props.onResponderRelease();

    expect(dismiss).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId("root").props.onStartShouldSetResponder).toBe(
      shouldCaptureTouchForKeyboard,
    );
  });
});
