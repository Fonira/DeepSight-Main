/**
 * Politique de confidentialité — texte unique, affiché par /legal/privacy
 * (pages/PrivacyPolicy.tsx) et par l'onglet « Confidentialité » de /legal
 * (pages/LegalPage.tsx). L'app mobile et la fiche App Store pointent ici.
 *
 * À tenir à jour avec le registre des traitements (docs/rgpd/REGISTRE.md) et
 * la liste des sous-traitants (pages/LegalSubProcessors.tsx).
 */

import React from "react";
import { Link } from "react-router-dom";

export const PRIVACY_POLICY_LAST_UPDATE = "3 décembre 2026";
export const PRIVACY_CONTACT_EMAIL = "maximeleparc3@proton.me";

const CONTROLLER = {
  name: "Maxime Leparc",
  type: "Entrepreneur individuel",
  tradeName: "Deep Sight",
  siret: "994 558 898 00015",
  address: "15 rue Clément Mulat, 69350 La Mulatière, France",
};

const Block: React.FC<{ title: string; children: React.ReactNode }> = ({
  title,
  children,
}) => (
  <section className="rounded-xl border border-white/10 bg-white/5 p-6">
    <h3 className="mb-4 text-lg font-semibold text-white">{title}</h3>
    <div className="space-y-3 leading-relaxed text-slate-300">{children}</div>
  </section>
);

const Mail: React.FC = () => (
  <a
    href={`mailto:${PRIVACY_CONTACT_EMAIL}`}
    className="text-blue-400 hover:underline"
  >
    {PRIVACY_CONTACT_EMAIL}
  </a>
);

interface Row {
  what: string;
  data: string;
  basis: string;
}

const PROCESSING: Row[] = [
  {
    what: "Compte et connexion",
    data: "Adresse e-mail, nom d'utilisateur, mot de passe (haché, jamais en clair). Si vous choisissez Google, Apple ou Facebook : nom, e-mail et identifiant propre à Deep Sight. Appareils connectés : nom de l'appareil, navigateur et empreinte de l'adresse IP.",
    basis: "Exécution du contrat",
  },
  {
    what: "Analyses de vidéos",
    data: "Liens que vous analysez (YouTube, TikTok, Instagram, Facebook), analyses produites, titres, notes, favoris et options choisies.",
    basis: "Exécution du contrat",
  },
  {
    what: "Chat et Tuteur",
    data: "Vos questions et les réponses de l'IA, liées à l'analyse de la vidéo. Les sessions du Tuteur sont effacées une heure après leur fin.",
    basis: "Exécution du contrat",
  },
  {
    what: "Dictée au micro",
    data: "Seulement quand vous touchez le bouton de dictée : l'enregistrement est envoyé à nos serveurs, transcrit en texte par Mistral AI, puis effacé. Seul le texte revient dans votre champ de saisie ; il n'est conservé que si vous l'envoyez.",
    basis:
      "Exécution du contrat (fonction que vous déclenchez) ; accès au micro accordé dans les réglages du téléphone",
  },
  {
    what: "Révisions",
    data: "Flashcards, quiz, progression et séries de révision.",
    basis: "Exécution du contrat",
  },
  {
    what: "Notifications",
    data: "Jeton de notification de l'appareil, texte de la notification (par exemple : « Votre analyse est prête »).",
    basis:
      "Consentement (autorisation du téléphone, retirable à tout moment dans ses réglages)",
  },
  {
    what: "Paiement et facturation",
    data: "Offre, historique de facturation, identifiant client Stripe. Les données bancaires sont traitées par Stripe ; nous ne les voyons jamais.",
    basis: "Exécution du contrat ; obligation légale (comptabilité)",
  },
  {
    what: "Sécurité et prévention des abus",
    data: "Journal des actions sensibles (connexion, changement de mot de passe, suppression…) avec adresse IP et navigateur ; journaux techniques du serveur ; limites d'usage.",
    basis: "Intérêt légitime (protéger les comptes et le service)",
  },
  {
    what: "E-mails",
    data: "E-mails liés à votre compte (vérification, mot de passe, paiement, préavis de suppression) et quelques e-mails d'aide à la prise en main après l'inscription.",
    basis:
      "Exécution du contrat ; intérêt légitime pour l'aide à la prise en main (vous pouvez les refuser en nous écrivant)",
  },
  {
    what: "Statistiques du site web",
    data: "Pages vues et usage du site, via PostHog (hébergement dans l'UE), uniquement si vous l'acceptez dans le bandeau cookies. L'app mobile n'envoie aucune statistique.",
    basis: "Consentement",
  },
];

interface Retention {
  what: string;
  how_long: string;
}

const RETENTION: Retention[] = [
  {
    what: "Compte, analyses, conversations, révisions",
    how_long:
      "Tant que le compte existe. Vous pouvez supprimer une analyse ou tout le compte à tout moment.",
  },
  {
    what: "Comptes gratuits inactifs",
    how_long:
      "Supprimés après 3 ans sans connexion, après un e-mail de préavis envoyé 30 jours avant.",
  },
  {
    what: "Dictée",
    how_long: "L'audio est effacé dès la transcription ; rien n'est conservé.",
  },
  {
    what: "Sessions du Tuteur",
    how_long: "1 heure après la fin de la session.",
  },
  {
    what: "Transcriptions mises en cache",
    how_long: "12 mois après leur dernière utilisation.",
  },
  {
    what: "Journal des actions sensibles",
    how_long: "12 mois.",
  },
  {
    what: "Journaux techniques du serveur",
    how_long:
      "Effacés par rotation automatique : en général quelques semaines, 90 jours au plus pour les archives.",
  },
  {
    what: "Statistiques du site (avec accord)",
    how_long: "13 mois.",
  },
  {
    what: "Sauvegardes chiffrées",
    how_long: "30 jours.",
  },
  {
    what: "Factures",
    how_long: "10 ans (obligation comptable).",
  },
];

const PrivacyPolicyContent: React.FC = () => (
  <div className="space-y-6">
    <Block title="1. Qui est responsable de vos données ?">
      <p>
        Le responsable du traitement est{" "}
        <strong className="text-white">{CONTROLLER.name}</strong>,{" "}
        {CONTROLLER.type} exploitant {CONTROLLER.tradeName}, SIRET{" "}
        {CONTROLLER.siret}, {CONTROLLER.address}.
      </p>
      <p>
        Pour toute question sur vos données ou pour exercer vos droits :{" "}
        <Mail />. Nous répondons dans un délai d'un mois.
      </p>
    </Block>

    <Block title="2. Données traitées, finalités et bases légales">
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-white/10 text-white">
            <tr>
              <th className="py-2 pr-4">Pour quoi</th>
              <th className="py-2 pr-4">Données</th>
              <th className="py-2">Base légale</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-white/5">
            {PROCESSING.map((row) => (
              <tr key={row.what} className="align-top">
                <td className="py-3 pr-4 font-medium text-white">{row.what}</td>
                <td className="py-3 pr-4">{row.data}</td>
                <td className="py-3">{row.basis}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p>
        Nous ne vendons pas vos données, nous ne faisons pas de publicité et
        nous n'utilisons pas vos données pour entraîner des modèles d'IA.
      </p>
    </Block>

    <Block title="3. Personnes qui apparaissent dans les vidéos analysées">
      <p>
        Quand vous analysez une vidéo publique, nous traitons aussi des données
        de son créateur et des personnes qui y apparaissent : paroles
        transcrites, texte visible à l'image, titre, description et nom de la
        chaîne. Ces données viennent de la plateforme vidéo (sous-titres
        publics, ou transcription par Supadata ou par Mistral AI quand la vidéo
        n'a pas de sous-titres ; l'audio récupéré est alors effacé dès la
        transcription).
      </p>
      <p>
        Finalité : produire l'analyse que l'utilisateur demande, à des fins
        d'information. Base légale : intérêt légitime (liberté d'information).
        Nous ne dressons aucun profil des créateurs et n'utilisons pas leurs
        contenus pour entraîner des modèles. Une personne concernée peut
        s'opposer à ce traitement ou demander l'effacement des transcriptions en
        écrivant à <Mail />.
      </p>
    </Block>

    <Block title="4. Destinataires et sous-traitants">
      <p>
        Vos données sont hébergées en Allemagne (netcup). Les analyses, le chat,
        le Tuteur et la dictée reposent sur Mistral AI, en France. Les autres
        prestataires (paiement, e-mails, notifications, transcriptions, suivi
        des erreurs) n'accèdent qu'aux données nécessaires à leur mission, sous
        contrat de sous-traitance.
      </p>
      <p>
        La liste complète, avec le pays et la garantie de transfert de chacun,
        est publique :{" "}
        <Link
          to="/legal/sub-processors"
          className="text-blue-400 hover:underline"
        >
          sous-traitants
        </Link>
        .
      </p>
      <p>
        Si vous vous connectez avec Google, Apple ou Facebook, ce service vous
        identifie selon sa propre politique de confidentialité, puis nous
        transmet votre nom et votre adresse e-mail.
      </p>
    </Block>

    <Block title="5. Transferts hors de l'Union européenne">
      <p>
        Certains prestataires sont établis aux États-Unis. Ces transferts
        reposent sur le Data Privacy Framework UE–États-Unis quand le
        prestataire y est certifié, sinon sur les clauses contractuelles types
        de la Commission européenne prévues dans son contrat. Vous pouvez en
        obtenir une copie en écrivant à <Mail />.
      </p>
    </Block>

    <Block title="6. Durées de conservation">
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <tbody className="divide-y divide-white/5">
            {RETENTION.map((row) => (
              <tr key={row.what} className="align-top">
                <td className="py-2 pr-4 font-medium text-white">{row.what}</td>
                <td className="py-2">{row.how_long}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Block>

    <Block title="7. Vos droits">
      <ul className="list-disc space-y-1.5 pl-6">
        <li>
          <strong className="text-white">Accès et portabilité</strong> :
          téléchargez vos données (Profil, puis « Télécharger mes données » dans
          l'app, ou depuis votre compte sur le site).
        </li>
        <li>
          <strong className="text-white">Rectification</strong> : modifiez votre
          profil dans l'app ou sur le site.
        </li>
        <li>
          <strong className="text-white">Effacement</strong> : « Supprimer mon
          compte » dans l'app ou sur le site. La suppression est immédiate ; les
          sauvegardes disparaissent sous 30 jours. Les factures restent
          conservées 10 ans.
        </li>
        <li>
          <strong className="text-white">Opposition et limitation</strong> :
          écrivez-nous, notamment pour les traitements fondés sur l'intérêt
          légitime.
        </li>
        <li>
          <strong className="text-white">Retrait du consentement</strong> :
          notifications dans les réglages du téléphone, statistiques du site
          dans le bandeau cookies, à tout moment.
        </li>
      </ul>
      <p>
        Pour toute demande : <Mail />. Vous pouvez aussi adresser une
        réclamation à la CNIL (
        <a
          href="https://www.cnil.fr"
          target="_blank"
          rel="noopener noreferrer"
          className="text-blue-400 hover:underline"
        >
          www.cnil.fr
        </a>
        ).
      </p>
    </Block>

    <Block title="8. Sécurité">
      <ul className="list-disc space-y-1.5 pl-6">
        <li>Chiffrement HTTPS de toutes les communications.</li>
        <li>Mots de passe hachés avec bcrypt.</li>
        <li>
          Sessions limitées dans le temps (jeton d'accès d'une heure, sessions
          qui expirent sans activité), révocables depuis « Mes appareils ».
        </li>
        <li>Base de données accessible uniquement depuis le serveur.</li>
        <li>Sauvegardes chiffrées avant leur copie hors du serveur.</li>
      </ul>
      <p>
        En cas de violation de données présentant un risque, nous prévenons la
        CNIL sous 72 heures et, si le risque est élevé, les personnes
        concernées.
      </p>
    </Block>

    <Block title="9. Âge minimum">
      <p>
        Deep Sight s'adresse aux personnes de 15 ans et plus. En dessous,
        l'accord d'un parent est nécessaire. Si vous pensez qu'un enfant nous a
        confié des données sans cet accord, écrivez-nous : nous les
        supprimerons.
      </p>
    </Block>

    <Block title="10. Intelligence artificielle et décisions automatisées">
      <p>
        Les analyses, réponses du chat et du Tuteur sont produites par des
        modèles d'IA (Mistral AI) et peuvent contenir des erreurs. Aucune
        décision produisant des effets juridiques à votre égard n'est prise de
        façon automatisée.
      </p>
    </Block>

    <Block title="11. Cookies et stockage sur l'appareil">
      <p>
        Le site utilise des cookies nécessaires à la connexion et à vos
        préférences, et, seulement avec votre accord, PostHog pour les
        statistiques. L'app mobile ne contient aucun traceur : elle garde sur le
        téléphone ce qui est nécessaire à son fonctionnement (session,
        préférences, aides déjà vues). L'extension Chrome n'agit que sur les
        pages YouTube et TikTok, à votre demande.
      </p>
    </Block>

    <Block title="12. Modifications">
      <p>
        Nous pouvons faire évoluer cette politique. En cas de changement
        important, nous vous prévenons par e-mail ou dans l'application.
        Dernière mise à jour : {PRIVACY_POLICY_LAST_UPDATE}.
      </p>
    </Block>
  </div>
);

export default PrivacyPolicyContent;
