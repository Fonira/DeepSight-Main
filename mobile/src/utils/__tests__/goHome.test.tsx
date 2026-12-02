/**
 * Le logo DeepSight de l'en-tête ramène à l'accueil depuis n'importe quel
 * écran, avec le vrai routeur (expo-router/testing-library).
 */

import React from "react";
import { Text } from "react-native";

// Le setup global remplace la navigation et les zones sûres par des
// maquettes : ce test utilise les vraies.
jest.unmock("@react-navigation/native");
jest.mock(
  "react-native-safe-area-context",
  () => jest.requireActual("react-native-safe-area-context/jest/mock").default,
);
import { act } from "@testing-library/react-native";
import { renderRouter } from "expo-router/testing-library";
import { router, Stack, Tabs } from "expo-router";
import { goHome, isInTabs } from "../goHome";

function appRoutes() {
  return {
    _layout: () => <Stack screenOptions={{ headerShown: false }} />,
    "(tabs)/_layout": () => (
      <Tabs backBehavior="history" screenOptions={{ headerShown: false }} />
    ),
    "(tabs)/index": () => <Text>accueil</Text>,
    "(tabs)/library": () => <Text>bibliotheque</Text>,
    "(tabs)/analysis/[id]": () => <Text>analyse</Text>,
    conversation: () => <Text>conversation</Text>,
  };
}

describe("goHome", () => {
  it("tells tab screens from root screens", () => {
    expect(isInTabs(["(tabs)", "analysis", "[id]"])).toBe(true);
    expect(isInTabs(["conversation"])).toBe(false);
    expect(isInTabs([])).toBe(false);
  });

  it("switches to the Home tab from a screen inside the tabs", () => {
    const app = renderRouter(appRoutes(), { initialUrl: "/library" });
    act(() => router.push("/analysis/42"));
    expect(app.getPathname()).toBe("/analysis/42");

    act(() => goHome(["(tabs)", "analysis", "[id]"]));

    expect(app.getPathname()).toBe("/");
    expect(app.getByText("accueil")).toBeTruthy();
  });

  it("closes a root screen above the tabs and shows Home", () => {
    const app = renderRouter(appRoutes(), { initialUrl: "/library" });
    act(() => router.push("/conversation"));
    expect(app.getPathname()).toBe("/conversation");

    act(() => goHome(["conversation"]));

    expect(app.getPathname()).toBe("/");
    // La conversation est fermée, pas recouverte par une 2e copie des onglets.
    expect(app.queryByText("conversation")).toBeNull();
    // État : __root → pile racine → [(tabs)] seulement.
    const rootStack = app.getRouterState()?.routes[0]?.state;
    expect(
      rootStack?.routes.map((route: { name: string }) => route.name),
    ).toEqual(["(tabs)"]);
  });
});
