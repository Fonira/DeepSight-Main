# Procédures RGPD

_Dernière mise à jour : 3 décembre 2026. Contact public : maximeleparc3@proton.me._

## 1. Demandes des utilisateurs (articles 15 à 22)

**Délai** : un mois à compter de la réception, prolongeable de deux mois pour une demande complexe, à condition de prévenir la personne dans le premier mois.

**Vérifier l'identité** : répondre seulement à l'adresse e-mail du compte. En cas de doute, demander de se connecter et d'agir depuis l'app.

| Demande | Ce qu'on fait |
| --- | --- |
| Accès ou portabilité | L'utilisateur télécharge ses données lui-même (app : Profil → « Télécharger mes données » ; site : compte). Sinon, lancer l'export pour lui : `GET /api/auth/me/export` (ZIP) |
| Rectification | Profil dans l'app ou sur le site ; sinon corriger en base |
| Effacement | « Supprimer mon compte » (immédiat). Sauvegardes : effacées sous 30 jours. Factures : gardées 10 ans (obligation comptable), à préciser dans la réponse |
| Opposition (intérêt légitime) | E-mails de prise en main : ne plus les envoyer à cette adresse. Autres traitements : examiner la demande et répondre avec la décision motivée |
| Retrait du consentement | Notifications : réglages du téléphone. Statistiques du site : bandeau cookies |

Garder une trace de chaque demande (date, objet, réponse, date de réponse) dans un fichier hors du dépôt public.

## 2. Opposition d'un créateur de vidéo (article 21)

1. Identifier la ou les vidéos (adresses) et la chaîne.
2. Effacer leurs transcriptions du cache : lignes `transcript_cache` (et leurs `transcript_cache_chunks`) dont `video_id` correspond.
3. Les analyses déjà faites appartiennent aux utilisateurs qui les ont demandées. Les effacer seulement si l'intérêt du créateur l'emporte : contenu retiré par son auteur, données sensibles, personne privée. Sinon, expliquer la décision et le droit de saisir la CNIL.
4. Répondre dans le mois.

## 3. Violation de données (articles 33 et 34)

1. **Contenir** : couper l'accès (clé révoquée, mot de passe changé, interrupteur de la fonction, serveur isolé), puis préserver les traces.
2. **Évaluer** dans la journée :
   - quelles données sont concernées, combien de personnes ;
   - les conséquences possibles ;
   - si les données étaient chiffrées.
3. **Notifier la CNIL sous 72 h** après en avoir pris connaissance, sauf si la violation ne présente aucun risque pour les personnes. Téléservice : https://notifications.cnil.fr. On peut compléter plus tard.
4. **Prévenir les personnes** si le risque est élevé : e-mail clair, avec ce qui s'est passé, les données touchées, les mesures prises et ce qu'elles peuvent faire (changer de mot de passe…).
5. **Prévenir un sous-traitant** concerné, ou attendre son alerte : le contrat l'oblige à prévenir sans délai.
6. **Consigner dans le registre des incidents** (hors du dépôt public) : faits, effets, mesures prises, et pourquoi la CNIL a été ou non notifiée. Toute violation y figure, même non notifiée.

## 4. Changement de sous-traitant

Voir `SOUS-TRAITANTS.md` : contrat et garantie d'abord, puis code, page publique, registre, politique, et information des utilisateurs si le changement est important.

## 5. Revue périodique

Une fois par an, ou à chaque nouvelle fonction qui touche des données personnelles :
- relire le registre et la politique ;
- vérifier que les durées de conservation tournent (journal de `privacy_retention`) ;
- vérifier les étiquettes de confidentialité d'App Store Connect.
