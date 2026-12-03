# Sous-traitants : contrats et garanties

_Dernière mise à jour : 3 décembre 2026._

La liste publique (`/legal/sub-processors`) et celle du backend (`backend/src/core/subprocessors.py`, `DECLARED_SUBPROCESSORS`) sont identiques : `tests/test_subprocessors.py` échoue sinon. Les clés des fournisseurs non déclarés sont neutralisées au démarrage.

Avant d'ajouter un fournisseur :
1. vérifier son contrat de sous-traitance (DPA) et la garantie de transfert ;
2. l'ajouter au backend, à la page publique et à ce fichier ;
3. mettre à jour `REGISTRE.md` et la politique de confidentialité ;
4. prévenir les utilisateurs si le changement est important.

## Sous-traitants déclarés

La colonne « À faire » liste ce qui reste à vérifier ou signer, hors code.

| Prestataire | Rôle | Données | Pays | Garantie de transfert | À faire |
| --- | --- | --- | --- | --- | --- |
| netcup | Hébergement (site, API, base, Redis) | Toutes les données du service | Allemagne | Aucun transfert | Signer l'AVV (contrat de sous-traitance) dans l'espace client netcup |
| Cloudflare R2 | Sauvegardes chiffrées, miniatures | Sauvegardes (chiffrées avant envoi), miniatures publiques | UE (stockage) ; société américaine | Clauses types du DPA ; DPF à confirmer | Vérifier que les buckets sont en juridiction UE |
| Mistral AI | Analyses, chat, Tuteur, titres, OCR, transcription (Voxtral) | Contenu des vidéos, questions, dictées | France | Aucun transfert | Vérifier le DPA, et que les données ne servent pas à l'entraînement (réglage de l'organisation ou offre payante) |
| Supadata | Transcriptions YouTube, TikTok, Instagram, Facebook | Adresse de la vidéo | États-Unis | À vérifier : DPF ou clauses types | Obtenir le DPA |
| Stripe | Paiements, factures | E-mail, offre, paiement | Irlande ; transferts possibles aux États-Unis | Clauses types du DPA ; DPF à confirmer | — |
| Resend | E-mails du compte | E-mail, contenu des e-mails | États-Unis | À vérifier : DPF ou clauses types | Accepter le DPA |
| Expo | Relais des notifications push | Jeton de l'appareil, texte de la notification | États-Unis | À vérifier : DPF ou clauses types | Accepter le DPA |
| Brave Search | Recherche web pour vérifier les faits | Requêtes tirées du contenu des vidéos | États-Unis | À vérifier : DPF ou clauses types | Vérifier que l'offre couvre l'usage commercial |
| Sentry | Suivi des erreurs | Rapports d'erreur filtrés | États-Unis | Clauses types du DPA ; DPF à confirmer | Accepter le DPA |
| PostHog | Statistiques du site, avec accord | Usage du site | UE (eu.i.posthog.com) | Hébergement UE | Accepter le DPA |

Pour vérifier une certification DPF : https://www.dataprivacyframework.gov/list. Une fois vérifiée, mettre la garantie exacte dans ce tableau.

## Services de connexion (responsables distincts)

Google, Apple et Meta (« Continuer avec… ») ne sont pas des sous-traitants : ils identifient l'utilisateur selon leur propre politique, puis transmettent nom et e-mail. Ils sont mentionnés dans la politique de confidentialité.

## Services consultés sans données personnelles des utilisateurs

Tournesol, OpenAlex, Semantic Scholar, arXiv, Crossref, pages publiques des plateformes vidéo (oEmbed, métadonnées). Les requêtes viennent du contenu des vidéos, jamais du compte.

## Fournisseurs bloqués

Leurs clés sont neutralisées au démarrage, même si elles restent dans `.env.production` : ElevenLabs, DeepSeek, Groq, OpenAI, Anthropic, Google Gemini, Together AI, Fal, Deepgram, AssemblyAI, Perplexity AI, Decodo, Miro, Axiom, AWS S3.

Cas d'ElevenLabs (ancien sous-traitant, jusqu'au 3 décembre 2026) :
- par défaut, ElevenLabs gardait 2 ans l'audio et la transcription des appels ;
- au premier démarrage après le déploiement, `privacy/elevenlabs_purge.py` efface chez lui les conversations et agents DeepSight, puis les données vocales en base, et l'écrit dans le journal d'audit (`privacy.elevenlabs_purged`) ;
- ensuite : retirer `ELEVENLABS_API_KEY` de `.env.production`, résilier l'abonnement et supprimer le compte ElevenLabs.
