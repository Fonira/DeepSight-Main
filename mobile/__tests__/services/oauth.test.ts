/**
 * Tests — services/oauth (connexion Google / Facebook : PKCE, URL de départ, lien de retour)
 */

jest.mock("expo-web-browser", () => ({
  openAuthSessionAsync: jest.fn(),
}));

jest.mock("expo-crypto", () => ({
  CryptoDigestAlgorithm: { SHA256: "SHA-256" },
  CryptoEncoding: { BASE64: "base64" },
  getRandomBytes: jest.fn(),
  digestStringAsync: jest.fn(async (_algorithm: string, value: string) =>
    require("crypto").createHash("sha256").update(value).digest("base64"),
  ),
}));

import * as Crypto from "expo-crypto";
import * as WebBrowser from "expo-web-browser";
import {
  OAUTH_REDIRECT_URI,
  OAuthError,
  base64UrlEncode,
  buildOAuthStartUrl,
  createPkcePair,
  oauthErrorMessage,
  parseQueryParams,
  runOAuthSession,
} from "../../src/services/oauth";

// RFC 7636, annexe B : octets aléatoires → verifier → challenge S256.
// Même paire que backend/tests/auth/test_mobile_oauth.py.
const RFC_BYTES = new Uint8Array([
  116, 24, 223, 180, 151, 153, 224, 37, 79, 250, 96, 125, 216, 173, 187, 186,
  22, 212, 37, 77, 105, 214, 191, 240, 91, 88, 5, 88, 83, 132, 141, 121,
]);
const RFC_VERIFIER = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk";
const RFC_CHALLENGE = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM";

const mockOpenAuthSession = WebBrowser.openAuthSessionAsync as jest.Mock;
const mockGetRandomBytes = Crypto.getRandomBytes as jest.Mock;

beforeEach(() => {
  jest.clearAllMocks();
  mockGetRandomBytes.mockReturnValue(RFC_BYTES);
});

describe("PKCE", () => {
  it("encodes bytes as unpadded base64url", () => {
    expect(base64UrlEncode(new Uint8Array([]))).toBe("");
    expect(base64UrlEncode(new Uint8Array([0xfb]))).toBe("-w");
    expect(base64UrlEncode(new Uint8Array([0xfb, 0xff]))).toBe("-_8");
    expect(base64UrlEncode(RFC_BYTES)).toBe(RFC_VERIFIER);
  });

  it("derives the RFC 7636 challenge", async () => {
    await expect(createPkcePair()).resolves.toEqual({
      verifier: RFC_VERIFIER,
      challenge: RFC_CHALLENGE,
    });
  });
});

describe("URLs", () => {
  it("builds the mobile start URL without any return address", () => {
    const url = buildOAuthStartUrl("facebook", RFC_CHALLENGE);
    expect(url).toContain("/api/auth/facebook/login?");
    expect(parseQueryParams(url)).toEqual({
      redirect: "true",
      client: "mobile",
      code_challenge: RFC_CHALLENGE,
    });
  });

  it("parses the app callback link", () => {
    expect(
      parseQueryParams("deepsight://oauth-callback?login_code=a.b.c#frag"),
    ).toEqual({ login_code: "a.b.c" });
    expect(parseQueryParams("deepsight://oauth-callback")).toEqual({});
    expect(parseQueryParams("x://y?msg=deux+mots%21")).toEqual({
      msg: "deux mots!",
    });
  });
});

describe("runOAuthSession", () => {
  it("returns the login code and the verifier on success", async () => {
    mockOpenAuthSession.mockResolvedValue({
      type: "success",
      url: `${OAUTH_REDIRECT_URI}?login_code=the.code.jwt`,
    });

    await expect(runOAuthSession("google")).resolves.toEqual({
      loginCode: "the.code.jwt",
      codeVerifier: RFC_VERIFIER,
    });
    expect(mockOpenAuthSession).toHaveBeenCalledWith(
      expect.stringContaining(`code_challenge=${RFC_CHALLENGE}`),
      OAUTH_REDIRECT_URI,
    );
  });

  it("returns null when the user closes the browser or cancels", async () => {
    mockOpenAuthSession.mockResolvedValueOnce({ type: "cancel" });
    await expect(runOAuthSession("google")).resolves.toBeNull();

    mockOpenAuthSession.mockResolvedValueOnce({
      type: "success",
      url: `${OAUTH_REDIRECT_URI}?error=access_denied`,
    });
    await expect(runOAuthSession("facebook")).resolves.toBeNull();
  });

  it("raises a readable error sent back by the API", async () => {
    mockOpenAuthSession.mockResolvedValue({
      type: "success",
      url: `${OAUTH_REDIRECT_URI}?error=account_exists`,
    });

    const error = await runOAuthSession("facebook").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(OAuthError);
    expect((error as OAuthError).code).toBe("account_exists");
    expect((error as OAuthError).message).toBe(
      oauthErrorMessage("account_exists", "facebook"),
    );
  });

  it("raises no_code when the link carries neither code nor error", async () => {
    mockOpenAuthSession.mockResolvedValue({
      type: "success",
      url: OAUTH_REDIRECT_URI,
    });
    await expect(runOAuthSession("google")).rejects.toMatchObject({
      code: "no_code",
    });
  });

  it("names the provider in generic errors", () => {
    expect(oauthErrorMessage("oauth_disabled", "facebook")).toContain(
      "Facebook",
    );
    expect(oauthErrorMessage("unknown_code", "google")).toBe(
      "La connexion a échoué. Réessayez.",
    );
  });
});
