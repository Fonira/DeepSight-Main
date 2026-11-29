/**
 * atob tolérant au base64url (alphabet `-` `_`, sans `=` final).
 *
 * @elevenlabs/react-native 0.5.x lit l'identifiant de conversation dans le
 * JWT LiveKit avec `atob(token.split(".")[1])`. Un JWT est encodé en
 * base64url, que l'atob de Hermes refuse : l'identifiant reste vide, le SDK
 * ne réinitialise plus son état entre deux appels (le deuxième appel ne se
 * connecte jamais côté UI) et n'ouvre pas sa session audio.
 *
 * Le base64 standard passe toujours par l'atob d'origine ; on ne réessaie
 * qu'après un refus, en base64 standard complété de ses `=`.
 */

type Atob = (data: string) => string;

const ORIGINAL_ATOB = Symbol.for("deepsight.atob.original");

type AtobHost = {
  atob?: Atob;
  [ORIGINAL_ATOB]?: Atob;
};

export function base64UrlToBase64(input: string): string {
  const standard = input.replace(/-/g, "+").replace(/_/g, "/");
  const missing = (4 - (standard.length % 4)) % 4;
  return standard + "=".repeat(missing);
}

export function installBase64UrlAtob(
  host: AtobHost = globalThis as unknown as AtobHost,
): void {
  const original = host[ORIGINAL_ATOB] ?? host.atob;
  if (typeof original !== "function" || host[ORIGINAL_ATOB]) return;

  host[ORIGINAL_ATOB] = original;
  host.atob = (data: string): string => {
    try {
      return original(data);
    } catch (error) {
      const normalized = base64UrlToBase64(String(data));
      if (normalized === data) throw error;
      return original(normalized);
    }
  };
}

installBase64UrlAtob();
