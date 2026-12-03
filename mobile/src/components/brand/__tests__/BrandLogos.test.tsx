/**
 * Logos : les 4 plateformes analysées (dont Instagram et Facebook) et
 * « Propulsé par » Mistral AI · Tournesol.
 */
import React from "react";
import { render } from "@testing-library/react-native";

jest.mock("@/contexts/LanguageContext", () => ({
  useLanguage: () => ({ language: "fr", tr: (fr: string) => fr }),
}));

jest.mock("@/contexts/ThemeContext", () => ({
  useTheme: () => ({
    colors: new Proxy({}, { get: () => "#000000" }),
    isDark: true,
  }),
}));

import { BRAND_PLATFORMS, PlatformLogoRow, PoweredByRow } from "../BrandLogos";

describe("BrandLogos", () => {
  it("lists the four platforms DeepSight analyses", () => {
    expect(BRAND_PLATFORMS.map((p) => p.id)).toEqual([
      "youtube",
      "tiktok",
      "instagram",
      "facebook",
    ]);
  });

  it("shows each platform logo with its name", () => {
    const screen = render(<PlatformLogoRow />);

    for (const name of ["YouTube", "TikTok", "Instagram", "Facebook"]) {
      expect(screen.getByText(name)).toBeTruthy();
    }
    expect(
      screen.getByLabelText("Vidéos YouTube, TikTok, Instagram et Facebook"),
    ).toBeTruthy();
  });

  it("credits Mistral AI and Tournesol", () => {
    const screen = render(<PoweredByRow />);

    expect(screen.getByText("Propulsé par")).toBeTruthy();
    expect(screen.getByText("Tournesol")).toBeTruthy();
    expect(
      screen.getByLabelText("Propulsé par Mistral AI et Tournesol"),
    ).toBeTruthy();
  });
});
