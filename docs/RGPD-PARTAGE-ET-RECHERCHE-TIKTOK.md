# Partage TikTok/YouTube et recherche TikTok : note RGPD

_30 novembre 2026, branche `feat/social-share-search` ; mise à jour le 1er décembre 2026 (vidéos sans sous-titres, branche `feat/voxtral-stt`) et le 2 décembre 2026 (Instagram et Facebook, branche `feature/mobile-epure`)_

## Ce que fait la fonctionnalité

1. **Partage vers l'analyse (mobile).** Dans TikTok ou YouTube : Partager → (TikTok : « Plus ») → DeepSight. L'app nettoie le lien et lance l'analyse complète, sans écran intermédiaire. Si la vidéo a déjà été analysée dans les 7 jours, c'est gratuit (cache).
2. **Recherche TikTok (mobile).** La requête part vers l'API Brave Search avec `site:tiktok.com`. On n'affiche que des pages vidéo publiques : titre, extrait, @pseudo, durée, vues, et la miniature servie par le proxy d'images de Brave.
3. **Instagram et Facebook (2 décembre 2026).** Le partage et le lien collé acceptent aussi les vidéos Instagram (Reels, publications vidéo) et Facebook (vidéos, Reels, liens `fb.watch` et `facebook.com/share`). Tout passe par Supadata : DeepSight ne contacte jamais Meta.
4. **Reddit : supprimé.** Depuis fin 2025, l'API Reddit exige l'approbation de Reddit, et un accord écrit pour un usage commercial. L'onglet a été supprimé de l'app et, depuis le 1er décembre 2026, l'API refuse `platform=reddit` (422).

## Verdict

| Traitement | RGPD | Conditions des plateformes |
| --- | --- | --- |
| Partage → analyse YouTube/TikTok | Compatible (même base que l'analyse YouTube existante) | YouTube : OK via Supadata. TikTok : zone grise, voir les risques résiduels |
| Partage → analyse Instagram/Facebook | Compatible (même base) | Zone grise comme TikTok : c'est Supadata qui accède à Meta, voir les risques résiduels |
| Recherche TikTok via Brave | Compatible : résultats éphémères, aucune donnée de compte envoyée | Aucun appel à TikTok. Usage d'une API sous contrat |
| Recherche TikTok via tikwm (ancien code) | Non : scraper tiers sans contrat qui recevait les requêtes | Non conforme aux CGU TikTok. **Supprimé** |
| Recherche Reddit | Possible techniquement | Non, faute d'accord avec Reddit. **Supprimée** |

## Base légale

- **Utilisateurs DeepSight** : exécution du contrat (art. 6.1.b). Ils demandent l'analyse ou la recherche.
- **Créateurs des vidéos** (personnes non utilisatrices) : intérêt légitime (art. 6.1.f). La vidéo est analysée parce qu'un utilisateur la choisit, à des fins d'information et de vérification. La mise en balance tient compte des points suivants : contenus publiés publiquement, pas de profilage des créateurs, pas d'entraînement de modèle, données réduites au minimum, droit d'opposition effectif. L'article 85 du RGPD et l'article 80 de la loi Informatique et Libertés (liberté d'information) renforcent cette base.
- **Information des créateurs (art. 14)** : exception de l'art. 14.5.b (effort disproportionné), à condition de publier l'information dans la politique de confidentialité (voir « À faire »).

## Mesures en place dans le code

- **Liens nettoyés.** Les paramètres de suivi (`si`, `_t`, `_r`, `u_code`, `share_app_id`…) peuvent désigner la personne qui partage. Ils sont retirés sur le téléphone, puis de nouveau par l'API. Ils ne sont ni envoyés à Supadata ni stockés.
- **Hôtes vérifiés.** Une URL n'est traitée comme TikTok ou YouTube que si son nom d'hôte figure dans une liste blanche. Les redirections des liens courts sont suivies une par une et doivent rester sur TikTok. Le serveur ne contacte jamais un autre hôte.
- **Logs.** Ils ne contiennent plus l'e-mail ni le texte des recherches (une requête peut révéler la santé ou les opinions d'une personne), seulement l'identifiant du compte, la plateforme et la longueur de la requête.
- **Cache de recherche.** Il dure 10 minutes dans Redis, ce qui correspond au stockage transitoire autorisé par Brave. Rien n'est stocké en base.
- **Droit d'opposition.** La variable `SOCIAL_SEARCH_OPTOUT` (pseudos TikTok séparés par des virgules) retire ces comptes des résultats.
- **Abus.** `/api/videos/analyze/hybrid`, la route du partage mobile, applique désormais la limite quotidienne d'analyses, comme `/api/videos/analyze`. La recherche reste soumise à la limite par compte de la famille « search ».
- **Instagram et Facebook (2 décembre 2026).** Hôtes en liste blanche (`instagram.com`, `facebook.com`, `fb.watch`…), paramètres de suivi retirés (`igsh`, `mibextid`…). DeepSight ne suit aucune redirection vers Meta et ne télécharge rien : pas de yt-dlp ni de Voxtral pour ces plateformes. Supadata fournit les sous-titres existants, sinon sa transcription IA (2 crédits par minute), seulement jusqu'à `SOCIAL_GENERATE_MAX_MINUTES` (20 min) et si le solde garde la réserve des transcripts. Interrupteur : `SOCIAL_ANALYSIS_ENABLED=false`. Pas de recherche Instagram ou Facebook dans l'app.
- **Vidéos sans sous-titres (1er décembre 2026).** Exception décidée à la règle « pas de scraping » (`PUBLIC_DATA_ONLY`). Supadata ne cherche plus que les sous-titres existants. Faute de sous-titres, le serveur récupère la piste audio avec yt-dlp : sans proxy, sans cookies, et seulement jusqu'au plafond du plan (20, 40 ou 60 min). Voxtral (Mistral, UE) la transcrit. Pour TikTok, qui ne sert pas l'audio séparément, le serveur récupère le plus petit fichier vidéo et n'en garde que le son. Tout vit dans un dossier temporaire, supprimé à la fin de la transcription ; seul le texte est conservé (cache de transcription). Interrupteur : `VOXTRAL_STT_ENABLED=false`.

## Risques résiduels

- **Supadata et TikTok.** Pour TikTok, la transcription est récupérée par Supadata, qui accède à TikTok pour notre compte. Côté RGPD, c'est un sous-traitant (DPA à vérifier). Côté CGU de TikTok, c'est une zone grise portée d'abord par Supadata. Seule alternative propre : ne pas analyser TikTok.
- **Supadata et Meta.** Même situation pour Instagram et Facebook : Supadata accède aux publications pour notre compte (zone grise des CGU de Meta, portée d'abord par Supadata). Les miniatures Instagram et Facebook sont des liens temporaires vers les serveurs de Meta : l'app affiche une vignette de repli quand elles expirent.
- **Audio récupéré par DeepSight.** Pour les vidéos sans sous-titres, c'est DeepSight lui-même qui récupère l'audio sur YouTube ou TikTok. La zone grise des CGU n'est donc plus portée par Supadata seul. Côté RGPD, la voix du créateur part chez Mistral, sous-traitant déjà utilisé pour l'analyse (UE). `VOXTRAL_STT_ENABLED=false` rétablit l'ancien fonctionnement : génération par Supadata.
- **Transferts hors UE.** Brave (requête de recherche, sans donnée de compte) et Supadata (URL de la vidéo) sont aux États-Unis. Il faut vérifier le mécanisme de transfert de chacun : Data Privacy Framework ou clauses contractuelles types.
- **Données sensibles (art. 9).** Une vidéo peut en contenir, par exemple sur la santé ou les opinions. Le traitement ne vise pas les personnes : ne pas ajouter de fonction qui profile un créateur ou agrège ses vidéos.
- **Fraîcheur.** Les résultats TikTok dépendent de l'index de Brave : ils sont moins frais et moins complets que la recherche dans l'app TikTok.

## À faire hors code

1. **Pages légales.** La branche `relaunch/rgpd-minimal`, non fusionnée, les modifie déjà : y intégrer les points suivants.
   - Supadata : « Récupération de transcriptions YouTube, TikTok, **Instagram et Facebook** ».
   - Brave Search : ajouter « recherche de vidéos TikTok ».
   - Mistral : ajouter « transcription de l'audio des vidéos sans sous-titres (Voxtral) ».
   - Politique de confidentialité : liens partagés nettoyés ; créateurs de vidéos (catégories de données, base légale, opposition via l'adresse de contact RGPD).
2. **Registre des traitements** : ajouter « Analyse de vidéos partagées depuis TikTok/YouTube/Instagram/Facebook » et « Recherche de vidéos TikTok ».
3. **Procédure d'opposition** : à réception d'une demande, ajouter le pseudo avec `set-env.sh SOCIAL_SEARCH_OPTOUT`, puis redémarrer l'API. Délai légal : 1 mois.
4. **Contrats** : vérifier que le plan Brave couvre un usage commercial dans l'app et le DPA de Supadata.
