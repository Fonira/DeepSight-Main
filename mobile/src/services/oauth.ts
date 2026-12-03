/**
 * Connexion Google / Facebook par le flux OAuth du serveur (navigateur sécurisé).
 *
 * 1. On génère un secret PKCE (code_verifier) gardé en mémoire et on ouvre
 *    /api/auth/{provider}/login?client=mobile dans le navigateur
 *    d'authentification (ASWebAuthenticationSession / Custom Tabs) avec son
 *    empreinte (code_challenge).
 * 2. Le fournisseur revient sur l'API, qui renvoie vers deepsight://oauth-callback
 *    avec un `login_code` à usage unique (ou `error`).
 * 3. On échange ce code + le verifier contre les jetons (authApi.oauthExchange).
 *    Une autre app qui intercepterait le lien ne pourrait rien en faire.
 *
 * Apple passe par Sign in with Apple natif (SocialAuthButtons), pas par ici.
 * Seuls expo-web-browser et expo-crypto sont utilisés, aucun SDK Google/Facebook.
 */
import * as Crypto from "expo-crypto";
import * as WebBrowser from "expo-web-browser";
import { API_BASE_URL } from "../constants/config";

export type OAuthProvider = "google" | "facebook";

/** Adresse de retour fixe, choisie par le serveur (auth/mobile_oauth.py). */
export const OAUTH_REDIRECT_URI = "deepsight://oauth-callback";

export const OAUTH_PROVIDER_LABELS: Record<OAuthProvider, string> = {
  google: "Google",
  facebook: "Facebook",
};

const BASE64_ALPHABET =
  "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

/** base64url sans padding (sans dépendre de btoa, absent ou partiel sous Hermes). */
export function base64UrlEncode(bytes: Uint8Array): string {
  let output = "";
  for (let i = 0; i < bytes.length; i += 3) {
    const b0 = bytes[i];
    const b1 = i + 1 < bytes.length ? bytes[i + 1] : 0;
    const b2 = i + 2 < bytes.length ? bytes[i + 2] : 0;
    const triple = (b0 << 16) | (b1 << 8) | b2;
    output += BASE64_ALPHABET[(triple >> 18) & 63];
    output += BASE64_ALPHABET[(triple >> 12) & 63];
    if (i + 1 < bytes.length) output += BASE64_ALPHABET[(triple >> 6) & 63];
    if (i + 2 < bytes.length) output += BASE64_ALPHABET[triple & 63];
  }
  return output.replace(/\+/g, "-").replace(/\//g, "_");
}

/** Empreinte S256 (RFC 7636) d'un verifier : base64url(sha256(verifier)) sans « = ». */
export async function pkceChallengeFor(verifier: string): Promise<string> {
  const digest = await Crypto.digestStringAsync(
    Crypto.CryptoDigestAlgorithm.SHA256,
    verifier,
    { encoding: Crypto.CryptoEncoding.BASE64 },
  );
  return digest.replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

/** Paire PKCE S256 : verifier aléatoire de 43 caractères + son empreinte. */
export async function createPkcePair(): Promise<{
  verifier: string;
  challenge: string;
}> {
  const verifier = base64UrlEncode(Crypto.getRandomBytes(32));
  return { verifier, challenge: await pkceChallengeFor(verifier) };
}

export function buildOAuthStartUrl(
  provider: OAuthProvider,
  codeChallenge: string,
): string {
  const query = [
    ["redirect", "true"],
    ["client", "mobile"],
    ["code_challenge", codeChallenge],
  ]
    .map(([key, value]) => `${key}=${encodeURIComponent(value)}`)
    .join("&");
  return `${API_BASE_URL}/api/auth/${provider}/login?${query}`;
}

/** Lit la query string d'une URL (y compris deepsight://…), sans URL/URLSearchParams. */
export function parseQueryParams(url: string): Record<string, string> {
  const queryStart = url.indexOf("?");
  if (queryStart === -1) return {};
  const hashStart = url.indexOf("#", queryStart);
  const query = url.slice(
    queryStart + 1,
    hashStart === -1 ? undefined : hashStart,
  );
  const decode = (value: string): string => {
    try {
      return decodeURIComponent(value.replace(/\+/g, " "));
    } catch {
      return value;
    }
  };
  const params: Record<string, string> = {};
  for (const pair of query.split("&")) {
    if (!pair) continue;
    const [rawKey, ...rest] = pair.split("=");
    params[decode(rawKey)] = decode(rest.join("="));
  }
  return params;
}

export class OAuthError extends Error {
  code: string;

  constructor(code: string, message: string) {
    super(message);
    this.name = "OAuthError";
    this.code = code;
  }
}

/** Codes renvoyés par l'API sur deepsight://oauth-callback?error=… */
const ERROR_MESSAGES: Record<string, (label: string) => string> = {
  oauth_disabled: (label) =>
    `La connexion avec ${label} n'est pas disponible pour le moment.`,
  oauth_config: (label) =>
    `La connexion avec ${label} n'est pas disponible pour le moment.`,
  invalid_request: () => "La connexion n'a pas pu démarrer. Réessayez.",
  invalid_state: () => "La connexion a expiré. Réessayez.",
  no_code: () => "Réponse de connexion incomplète. Réessayez.",
  token_exchange_failed: (label) =>
    `Échec de l'authentification ${label}. Réessayez.`,
  userinfo_failed: (label) =>
    `Impossible de récupérer vos informations ${label}.`,
  auth_failed: (label) => `${label} a refusé la connexion. Réessayez.`,
  account_exists: () =>
    "Un compte DeepSight existe déjà avec cette adresse e-mail. Connectez-vous avec votre méthode habituelle.",
  facebook_email_required: () =>
    "Facebook n'a pas partagé votre adresse e-mail : autorisez l'accès à l'e-mail ou utilisez une autre méthode.",
  disposable_email: () => "Les adresses e-mail jetables ne sont pas acceptées.",
  private_mode: () =>
    "DeepSight est temporairement en accès privé (maintenance).",
  database_error: () => "Service temporairement indisponible. Réessayez.",
};

export function oauthErrorMessage(
  code: string,
  provider: OAuthProvider,
): string {
  const build = ERROR_MESSAGES[code];
  return build
    ? build(OAUTH_PROVIDER_LABELS[provider])
    : "La connexion a échoué. Réessayez.";
}

/**
 * Ouvre le fournisseur dans le navigateur d'authentification.
 * Retourne le login code et le verifier, null si l'utilisateur annule,
 * ou lève une OAuthError (compte existant, mode privé…).
 */
export async function runOAuthSession(
  provider: OAuthProvider,
): Promise<{ loginCode: string; codeVerifier: string } | null> {
  const { verifier, challenge } = await createPkcePair();
  const result = await WebBrowser.openAuthSessionAsync(
    buildOAuthStartUrl(provider, challenge),
    OAUTH_REDIRECT_URI,
  );
  if (result.type !== "success") return null;

  const params = parseQueryParams(result.url);
  if (params.error === "access_denied") return null;
  if (params.error) {
    throw new OAuthError(
      params.error,
      oauthErrorMessage(params.error, provider),
    );
  }
  if (!params.login_code) {
    throw new OAuthError("no_code", oauthErrorMessage("no_code", provider));
  }
  return { loginCode: params.login_code, codeVerifier: verifier };
}
