# Registre des traitements (RGPD, article 30)

_Tenu par le responsable du traitement. Dernière mise à jour : 3 décembre 2026._

**Responsable du traitement** : Maxime Leparc, entrepreneur individuel (Deep Sight), SIRET 994 558 898 00015, 15 rue Clément Mulat, 69350 La Mulatière.
**Contact données personnelles** : maximeleparc3@proton.me. Aucun délégué à la protection des données (DPO) n'est désigné : ce n'est pas obligatoire à cette échelle.

Textes publics associés :
- politique de confidentialité : `frontend/src/components/legal/PrivacyPolicyContent.tsx` (`/legal/privacy`) ;
- sous-traitants : `frontend/src/pages/LegalSubProcessors.tsx`, identique à `backend/src/core/subprocessors.py` (un test le vérifie) ;
- garanties et contrats : `SOUS-TRAITANTS.md` ;
- procédures : `PROCEDURES.md`.

## Mesures de sécurité communes (article 32)

- Hébergement netcup en Allemagne. PostgreSQL et Redis ne sont joignables que depuis le réseau Docker interne, et seul Caddy publie des ports.
- HTTPS partout, en-têtes de sécurité (Caddy).
- Mots de passe hachés (bcrypt) ; jetons d'accès d'une heure et sessions révocables (« Mes appareils ») ; 2FA pour les administrateurs ; mode privé avec refus par défaut.
- Sauvegardes quotidiennes chiffrées avant la copie hors du serveur (Cloudflare R2, UE), effacées après 30 jours (`deploy/vps/scripts/backup.sh`).
- Sentry sans données personnelles (`send_default_pii=False`, filtre `before_send`).
- Journaux : identifiant du compte, jamais l'e-mail ni le texte des recherches ou des dictées. Rotation des journaux Docker (5 × 20 Mo par container) ; journaux d'accès Caddy archivés par taille et supprimés après 90 jours.
- Verrou des sous-traitants : la clé d'un fournisseur non déclaré est neutralisée au démarrage (`core/subprocessors.py`).

## Traitements

### 1. Comptes et connexion
| | |
| --- | --- |
| Finalité | Créer et gérer le compte, authentifier l'utilisateur, sécuriser les sessions |
| Base légale | Exécution du contrat (art. 6.1.b) |
| Personnes | Utilisateurs |
| Données | E-mail, nom d'utilisateur, mot de passe haché, identifiants Google, Apple ou Facebook, date de dernière connexion, sessions (nom de l'appareil, navigateur, empreinte de l'IP) |
| Destinataires | netcup (hébergement), Resend (e-mails du compte) ; Google, Apple et Meta comme services de connexion, responsables de leur propre traitement |
| Transferts | Resend (États-Unis) : DPF ou clauses types, voir `SOUS-TRAITANTS.md` |
| Durée | Tant que le compte existe. Comptes gratuits sans connexion depuis 3 ans : préavis par e-mail, puis suppression 30 jours plus tard (`privacy/retention.py`) |

### 2. Analyse de vidéos
| | |
| --- | --- |
| Finalité | Produire l'analyse d'une vidéo YouTube, TikTok, Instagram ou Facebook choisie par l'utilisateur ; lui donner un titre |
| Base légale | Exécution du contrat |
| Personnes | Utilisateurs ; créateurs et personnes visibles dans les vidéos (traitement 3) |
| Données | Liens analysés (nettoyés des paramètres de suivi), analyses, notes, favoris, options |
| Destinataires | Mistral AI (analyse, titres, OCR), Supadata (transcriptions), Brave Search (vérification des faits : requêtes tirées du contenu) |
| Transferts | Supadata et Brave (États-Unis) : voir `SOUS-TRAITANTS.md` |
| Durée | Tant que le compte existe, ou jusqu'à la suppression de l'analyse par l'utilisateur |

### 3. Créateurs et personnes visibles dans les vidéos (article 14)
| | |
| --- | --- |
| Finalité | Analyser la vidéo qu'un utilisateur choisit, à des fins d'information et de vérification |
| Base légale | Intérêt légitime (art. 6.1.f), renforcé par la liberté d'information (art. 85 RGPD, art. 80 loi Informatique et Libertés) |
| Données | Paroles transcrites, texte visible à l'image, titre, description, nom et chiffres publics de la chaîne |
| Source | Plateformes vidéo publiques : sous-titres publics ; sinon transcription par Supadata, ou par Mistral (Voxtral) à partir de la piste audio, récupérée dans un dossier temporaire puis effacée |
| Durée | Cache des transcriptions : 12 mois après la dernière mise à jour (`privacy/retention.py`). Analyses : celles de l'utilisateur (traitement 2) |
| Information | Exception de l'art. 14.5.b (effort disproportionné) : information publiée dans la politique de confidentialité, section 3 |

Mise en balance de l'intérêt légitime :
- contenus publiés publiquement par leurs auteurs ;
- traitement déclenché par un utilisateur pour une vidéo précise : aucun profil des créateurs, aucune agrégation de leurs vidéos, aucun entraînement de modèle ;
- données réduites au contenu nécessaire à l'analyse, transcriptions effacées du cache après 12 mois ;
- droit d'opposition effectif (`PROCEDURES.md`).

Points de vigilance :
- Données sensibles (art. 9) : une vidéo peut parler de santé ou d'opinions. Le traitement ne vise pas les personnes ; ne jamais ajouter de fonction qui profile un créateur ou agrège ses vidéos.
- Conditions des plateformes : pour TikTok, Instagram et Facebook, Supadata accède aux publications pour notre compte (zone grise des CGU, portée d'abord par Supadata). Pour les vidéos sans sous-titres, DeepSight récupère lui-même l'audio (exception à `PUBLIC_DATA_ONLY`, interrupteur `VOXTRAL_STT_ENABLED`). Instagram et Facebook : interrupteur `SOCIAL_ANALYSIS_ENABLED`.
- La recherche TikTok (Brave) a été retirée le 3 décembre 2026 : plus aucune requête tapée par un utilisateur n'est envoyée à Brave.

### 4. Chat et Tuteur
| | |
| --- | --- |
| Finalité | Répondre aux questions sur une vidéo ; faire réviser avec le Tuteur (Pro et Expert) |
| Base légale | Exécution du contrat |
| Données | Questions et réponses, liées à l'analyse ; anciens tours d'appels vocaux conservés dans l'historique du chat |
| Destinataires | Mistral AI |
| Durée | Chat : tant que le compte existe. Sessions du Tuteur : Redis, effacées 1 h après la fin |

### 5. Dictée au micro
| | |
| --- | --- |
| Finalité | Transcrire en texte une question dictée, que l'utilisateur relit avant de l'envoyer |
| Base légale | Exécution du contrat (fonction déclenchée par l'utilisateur) ; accès au micro accordé dans les réglages du téléphone |
| Données | Enregistrement de la voix (2 min au plus), texte transcrit |
| Destinataires | Mistral AI (Voxtral) |
| Durée | Aucune conservation : l'audio vit en mémoire et dans un dossier temporaire le temps de la transcription, le fichier est effacé du téléphone, le texte n'est pas journalisé. Il n'est gardé que si l'utilisateur l'envoie (traitement 4). Compteur de secondes par jour dans Redis (2 jours) |
| Information | Mention à la première utilisation, texte de l'autorisation micro, politique de confidentialité |

### 6. Notifications
| | |
| --- | --- |
| Finalité | Prévenir qu'une analyse est prête |
| Base légale | Consentement (autorisation du téléphone, retirable dans les réglages) |
| Données | Jeton de notification, plateforme, texte de la notification |
| Destinataires | Expo (relais), puis Apple (APNs) et Google (FCM) |
| Transferts | Expo (États-Unis) : voir `SOUS-TRAITANTS.md` |
| Durée | Jeton : tant que l'appareil est inscrit et le compte existe |

### 7. Paiement et facturation
| | |
| --- | --- |
| Finalité | Abonnements, paiements, factures |
| Base légale | Exécution du contrat ; obligation légale (comptabilité) |
| Données | Offre, historique de facturation, identifiant client Stripe ; les données bancaires restent chez Stripe |
| Destinataires | Stripe |
| Durée | Factures : 10 ans. Achats de packs : conservés comme pièces de facturation |

### 8. Sécurité et prévention des abus
| | |
| --- | --- |
| Finalité | Protéger les comptes et le service, détecter les attaques |
| Base légale | Intérêt légitime |
| Données | Journal des actions sensibles (action, IP, navigateur), limites d'usage par compte ou par IP (Redis, quelques minutes à une journée), journaux techniques |
| Durée | Journal d'audit : 12 mois. Journaux techniques : rotation, 90 jours au plus |

### 9. Statistiques du site web
| | |
| --- | --- |
| Finalité | Mesurer l'usage du site |
| Base légale | Consentement (bandeau cookies) |
| Données | Usage du site (PostHog, UE) ; raison d'annulation d'un paiement, si l'utilisateur la donne |
| Durée | 13 mois. L'app mobile n'envoie plus aucune statistique depuis décembre 2026 : les événements mobiles collectés avant ont été effacés et l'IP n'est plus enregistrée (alembic 039) |

### 10. E-mails
| | |
| --- | --- |
| Finalité | E-mails liés au compte ; aide à la prise en main les premiers jours |
| Base légale | Exécution du contrat ; intérêt légitime pour la prise en main (opposition par e-mail) |
| Destinataires | Resend |
| Durée | Le temps de l'envoi ; journaux de Resend selon ses conditions |

## Historique

- 3 décembre 2026 : fin des appels vocaux ElevenLabs. ElevenLabs n'est plus un sous-traitant : clé neutralisée, conversations et agents DeepSight effacés chez lui par une tâche unique (`privacy/elevenlabs_purge.py`), données vocales locales effacées. Dictée transcrite par Mistral. Statistiques de l'app supprimées. Durées de conservation appliquées. Remplace la note `docs/RGPD-PARTAGE-ET-RECHERCHE-TIKTOK.md`.
- 30 novembre au 2 décembre 2026 : partage depuis TikTok, YouTube, Instagram et Facebook ; transcription Voxtral des vidéos sans sous-titres ; retrait de tikwm et de Reddit.
