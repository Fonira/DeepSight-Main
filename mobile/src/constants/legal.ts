/**
 * Pages légales et contact RGPD.
 *
 * Une seule politique de confidentialité, sur le site (aussi donnée à Apple :
 * /privacy redirige vers /legal/privacy).
 */

const WEB_URL = "https://www.deepsightsynthesis.com";

export const LEGAL_LINKS = {
  privacy: `${WEB_URL}/legal/privacy`,
  terms: `${WEB_URL}/legal/cgu`,
  legal: `${WEB_URL}/legal`,
} as const;

/** Adresse pour les questions sur les données personnelles. */
export const PRIVACY_CONTACT_EMAIL = "maximeleparc3@proton.me";
