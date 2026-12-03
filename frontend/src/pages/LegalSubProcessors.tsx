import { motion } from "framer-motion";
import { ExternalLink } from "lucide-react";
import { SEO } from "../components/SEO";
import { useLanguage } from "../contexts/LanguageContext";

// ─────────────────────────────────────────────────────────────────────────────
// Sous-traitants — RGPD articles 28 et 30
//
// Cette liste doit rester identique à celle du backend
// (backend/src/core/subprocessors.py, DECLARED_SUBPROCESSORS) : un test
// (backend/tests/test_subprocessors.py) échoue sinon. Tout fournisseur absent
// de cette liste a ses clés neutralisées au démarrage du backend.
// Pour en ajouter un : backend, cette page, registre (docs/rgpd/), puis
// information des utilisateurs avant la mise en service.
// ─────────────────────────────────────────────────────────────────────────────

const PRIVACY_CONTACT = "maximeleparc3@proton.me";
const LAST_UPDATE = "2026-12-03";

interface SubProcessor {
  name: string;
  purposeFr: string;
  purposeEn: string;
  regionFr: string;
  regionEn: string;
  /** "eu" : données traitées dans l'UE. "outside_eu" : transfert encadré (DPF ou CCT). */
  transfer: "eu" | "outside_eu";
  dpaUrl: string;
}

const SUB_PROCESSORS: SubProcessor[] = [
  {
    name: "netcup",
    purposeFr:
      "Hébergement du serveur : site, API, base de données et cache (Redis)",
    purposeEn: "Server hosting: website, API, database and cache (Redis)",
    regionFr: "Allemagne 🇩🇪",
    regionEn: "Germany 🇩🇪",
    transfer: "eu",
    dpaUrl: "https://www.netcup.com/en/contact/data-privacy",
  },
  {
    name: "Cloudflare R2",
    purposeFr:
      "Sauvegardes chiffrées de la base de données, miniatures des vidéos",
    purposeEn: "Encrypted database backups, video thumbnails",
    regionFr: "Union européenne 🇪🇺 (société américaine)",
    regionEn: "European Union 🇪🇺 (US company)",
    transfer: "outside_eu",
    dpaUrl: "https://www.cloudflare.com/cloudflare-customer-dpa/",
  },
  {
    name: "Mistral AI",
    purposeFr:
      "Modèles d'IA : analyses, chat, Tuteur, titres des vidéos ; transcription de l'audio des vidéos et de la dictée (Voxtral)",
    purposeEn:
      "AI models: analyses, chat, Tutor, video titles; transcription of video audio and dictation (Voxtral)",
    regionFr: "France 🇫🇷",
    regionEn: "France 🇫🇷",
    transfer: "eu",
    dpaUrl: "https://mistral.ai/terms#data-processing-agreement",
  },
  {
    name: "Supadata",
    purposeFr:
      "Transcriptions des vidéos YouTube, TikTok, Instagram et Facebook (adresse de la vidéo, sans donnée de compte)",
    purposeEn:
      "Transcripts of YouTube, TikTok, Instagram and Facebook videos (video address, no account data)",
    regionFr: "États-Unis 🇺🇸",
    regionEn: "United States 🇺🇸",
    transfer: "outside_eu",
    dpaUrl: "https://supadata.ai/privacy",
  },
  {
    name: "Stripe",
    purposeFr: "Paiements, facturation et abonnements",
    purposeEn: "Payments, invoicing and subscriptions",
    regionFr: "Irlande 🇮🇪 (transferts possibles aux États-Unis)",
    regionEn: "Ireland 🇮🇪 (possible transfers to the United States)",
    transfer: "outside_eu",
    dpaUrl: "https://stripe.com/legal/dpa",
  },
  {
    name: "Resend",
    purposeFr:
      "E-mails liés au compte (vérification, mot de passe, préavis de suppression)",
    purposeEn: "Account e-mails (verification, password, deletion notice)",
    regionFr: "États-Unis 🇺🇸",
    regionEn: "United States 🇺🇸",
    transfer: "outside_eu",
    dpaUrl: "https://resend.com/legal/dpa",
  },
  {
    name: "Expo",
    purposeFr:
      "Envoi des notifications de l'app vers Apple et Google (jeton de l'appareil, texte de la notification)",
    purposeEn:
      "Delivery of app notifications through Apple and Google (device token, notification text)",
    regionFr: "États-Unis 🇺🇸",
    regionEn: "United States 🇺🇸",
    transfer: "outside_eu",
    dpaUrl: "https://expo.dev/privacy",
  },
  {
    name: "Brave Search",
    purposeFr:
      "Recherche web pour vérifier les faits (requêtes tirées du contenu des vidéos, sans donnée de compte)",
    purposeEn:
      "Web search for fact-checking (queries drawn from video content, no account data)",
    regionFr: "États-Unis 🇺🇸",
    regionEn: "United States 🇺🇸",
    transfer: "outside_eu",
    dpaUrl: "https://api-dashboard.search.brave.com/privacy-policy",
  },
  {
    name: "Sentry",
    purposeFr:
      "Suivi des erreurs du serveur et du site (données personnelles filtrées avant envoi)",
    purposeEn:
      "Server and website error monitoring (personal data filtered before sending)",
    regionFr: "États-Unis 🇺🇸",
    regionEn: "United States 🇺🇸",
    transfer: "outside_eu",
    dpaUrl: "https://sentry.io/legal/dpa/",
  },
  {
    name: "PostHog",
    purposeFr:
      "Statistiques du site web, seulement avec votre accord (l'app mobile n'en envoie pas)",
    purposeEn:
      "Website statistics, only with your consent (the mobile app sends none)",
    regionFr: "Union européenne 🇪🇺 (eu.i.posthog.com)",
    regionEn: "European Union 🇪🇺 (eu.i.posthog.com)",
    transfer: "eu",
    dpaUrl: "https://posthog.com/dpa",
  },
];

export default function LegalSubProcessors() {
  const { language } = useLanguage();
  const t = (fr: string, en: string) => (language === "fr" ? fr : en);

  return (
    <>
      <SEO
        title={t("Sous-traitants RGPD", "GDPR Sub-processors")}
        description={t(
          "Liste des sous-traitants utilisés par DeepSight pour traiter vos données.",
          "List of sub-processors used by DeepSight to process your data.",
        )}
      />
      <div className="min-h-screen bg-bg-primary p-4 md:p-8">
        <motion.div
          initial={{ opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.4 }}
          className="mx-auto max-w-4xl"
        >
          <header className="mb-8">
            <h1 className="text-4xl font-bold text-text-primary">
              {t("Sous-traitants", "Sub-processors")}
            </h1>
            <p className="mt-3 text-text-secondary">
              {t(
                "DeepSight confie certaines opérations aux prestataires ci-dessous. Conformément au RGPD (article 28), cette liste est publique et tenue à jour. Aucun autre prestataire ne reçoit vos données.",
                "DeepSight relies on the providers below for some operations. In line with GDPR Article 28, this list is public and kept up to date. No other provider receives your data.",
              )}
            </p>
            <p className="mt-2 text-sm text-text-tertiary">
              {t("Dernière mise à jour : ", "Last updated: ")}
              <time dateTime={LAST_UPDATE}>{LAST_UPDATE}</time>
            </p>
          </header>

          <div className="overflow-x-auto rounded-lg border border-white/5 bg-bg-secondary/50">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-white/10 bg-bg-secondary text-xs uppercase tracking-wider text-text-tertiary">
                <tr>
                  <th className="px-4 py-3">{t("Nom", "Name")}</th>
                  <th className="px-4 py-3">{t("Finalité", "Purpose")}</th>
                  <th className="px-4 py-3">{t("Région", "Region")}</th>
                  <th className="px-4 py-3">{t("Transfert", "Transfer")}</th>
                  <th className="px-4 py-3">DPA</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/5">
                {SUB_PROCESSORS.map((sp) => (
                  <tr
                    key={sp.name}
                    className="transition-colors hover:bg-white/5"
                  >
                    <td className="px-4 py-3 font-medium text-text-primary">
                      {sp.name}
                    </td>
                    <td className="px-4 py-3 text-text-secondary">
                      {t(sp.purposeFr, sp.purposeEn)}
                    </td>
                    <td className="px-4 py-3 text-text-secondary">
                      {t(sp.regionFr, sp.regionEn)}
                    </td>
                    <td className="px-4 py-3 text-text-secondary">
                      {sp.transfer === "eu"
                        ? t("Données dans l'UE", "Data in the EU")
                        : t("Hors UE : DPF ou CCT", "Outside EU: DPF or SCCs")}
                    </td>
                    <td className="px-4 py-3">
                      <a
                        href={sp.dpaUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 text-accent-primary hover:underline"
                      >
                        {t("Voir", "View")}
                        <ExternalLink className="h-3 w-3" />
                      </a>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <section className="mt-10 space-y-4 text-text-secondary">
            <h2 className="text-2xl font-semibold text-text-primary">
              {t("Transferts hors de l'UE", "Transfers outside the EU")}
            </h2>
            <p>
              {t(
                "Quand un prestataire traite des données hors de l'Union européenne, le transfert repose sur le Data Privacy Framework UE–États-Unis si le prestataire y est certifié, sinon sur les clauses contractuelles types (CCT) de la Commission européenne prévues dans son contrat (DPA). Les analyses, le chat, le Tuteur et la dictée reposent exclusivement sur Mistral AI, en France.",
                "When a provider handles data outside the European Union, the transfer relies on the EU–U.S. Data Privacy Framework when the provider is certified, otherwise on the European Commission's Standard Contractual Clauses (SCCs) in its contract (DPA). Analyses, chat, the Tutor and dictation run exclusively on Mistral AI, in France.",
              )}
            </p>

            <h2 className="text-2xl font-semibold text-text-primary">
              {t(
                "Connexion avec Google, Apple ou Facebook",
                "Sign-in with Google, Apple or Facebook",
              )}
            </h2>
            <p>
              {t(
                "Si vous choisissez de vous connecter avec Google, Apple ou Facebook, ce service vous identifie puis nous transmet votre nom et votre adresse e-mail (ou une adresse relais chez Apple). Il agit comme responsable de son propre traitement, selon sa politique de confidentialité.",
                "If you choose to sign in with Google, Apple or Facebook, that service identifies you and then sends us your name and e-mail address (or a relay address with Apple). It acts as the controller of its own processing, under its privacy policy.",
              )}
            </p>

            <h2 className="text-2xl font-semibold text-text-primary">
              {t(
                "Services consultés sans vos données",
                "Services queried without your data",
              )}
            </h2>
            <p>
              {t(
                "Pour enrichir les analyses, le serveur interroge aussi des sources publiques, sans aucune donnée de compte : Tournesol, OpenAlex, Semantic Scholar, arXiv, Crossref et les pages publiques des plateformes vidéo.",
                "To enrich analyses, the server also queries public sources, without any account data: Tournesol, OpenAlex, Semantic Scholar, arXiv, Crossref and the public pages of video platforms.",
              )}
            </p>

            <h2 className="text-2xl font-semibold text-text-primary">
              {t("Changements", "Changes")}
            </h2>
            <p>
              {t(
                "Cette page est mise à jour avant la mise en service de tout nouveau sous-traitant. Un changement important vous est aussi annoncé par e-mail.",
                "This page is updated before any new sub-processor starts handling data. Significant changes are also announced by e-mail.",
              )}
            </p>

            <h2 className="text-2xl font-semibold text-text-primary">
              {t("Hébergement des données", "Data hosting")}
            </h2>
            <p>
              {t(
                "Vos données (compte, analyses, conversations) sont stockées sur un serveur netcup en Allemagne. Les sauvegardes sont chiffrées avant d'être copiées chez Cloudflare R2, dans l'Union européenne, et effacées après 30 jours.",
                "Your data (account, analyses, conversations) is stored on a netcup server in Germany. Backups are encrypted before being copied to Cloudflare R2, in the European Union, and deleted after 30 days.",
              )}
            </p>

            <h2 className="text-2xl font-semibold text-text-primary">
              {t("Vos droits", "Your rights")}
            </h2>
            <p>
              {t(
                "Vous pouvez télécharger vos données ou supprimer votre compte depuis l'app (Profil) ou ",
                "You can download your data or delete your account from the app (Profile) or ",
              )}
              <a
                href="/account"
                className="text-accent-primary hover:underline"
              >
                {t("votre compte sur le site", "your account on the website")}
              </a>
              {t(", ou écrire à ", ", or write to ")}
              <a
                href={`mailto:${PRIVACY_CONTACT}`}
                className="text-accent-primary hover:underline"
              >
                {PRIVACY_CONTACT}
              </a>
              .
            </p>
          </section>

          <footer className="mt-12 border-t border-white/5 pt-6 text-sm text-text-tertiary">
            <a href="/legal/privacy" className="hover:underline">
              ←{" "}
              {t(
                "Retour à la politique de confidentialité",
                "Back to Privacy Policy",
              )}
            </a>
          </footer>
        </motion.div>
      </div>
    </>
  );
}
