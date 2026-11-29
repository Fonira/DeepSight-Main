import { base64UrlToBase64, installBase64UrlAtob } from "../atobBase64Url";

// atob strict comme celui de Hermes : refuse `-`, `_` et une longueur
// sans ses `=`.
const strictAtob = (data: string): string => {
  if (!/^[A-Za-z0-9+/]*={0,2}$/.test(data) || data.length % 4 !== 0) {
    throw new Error("Found invalid character when decoding base64 string");
  }
  return Buffer.from(data, "base64").toString("binary");
};

const toBase64Url = (text: string): string =>
  Buffer.from(text, "utf8")
    .toString("base64")
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");

describe("atobBase64Url", () => {
  it("convertit le base64url en base64 complété", () => {
    expect(base64UrlToBase64("a-b_c")).toBe("a+b/c===");
    expect(base64UrlToBase64("abcd")).toBe("abcd");
  });

  it("décode le payload d'un JWT LiveKit refusé par un atob strict", () => {
    const payload = JSON.stringify({
      video: { room: "room_agent_9x>?_conv_01jabcdEFGH", roomJoin: true },
      sub: "user~?>",
    });
    const segment = toBase64Url(payload);
    expect(segment).toMatch(/[-_]/);

    const host: { atob?: (d: string) => string } = { atob: strictAtob };
    installBase64UrlAtob(host);

    const decoded = JSON.parse(host.atob!(segment));
    expect(decoded.video.room).toContain("conv_01jabcdEFGH");
  });

  it("laisse passer le base64 standard et les vraies erreurs", () => {
    const host: { atob?: (d: string) => string } = { atob: strictAtob };
    installBase64UrlAtob(host);

    expect(host.atob!(Buffer.from("bonjour").toString("base64"))).toBe(
      "bonjour",
    );
    expect(() => host.atob!("abc$")).toThrow();
  });

  it("ne s'installe qu'une fois", () => {
    const host: { atob?: (d: string) => string } = { atob: strictAtob };
    installBase64UrlAtob(host);
    const first = host.atob;
    installBase64UrlAtob(host);
    expect(host.atob).toBe(first);
  });
});
