# Mobile DeepSight — Contexte Claude

## Stack

Expo SDK 54 + React Native 0.81 + React 19 + TypeScript strict.
Déployé via EAS Build (App Store ascAppId: 6758403428 + Play Store).

## Rôle stratégique

Depuis décembre 2026, l'app mobile est le **produit principal** (web et extension en maintenance).
Principe : une app épurée. On analyse en collant un lien ou depuis le bouton « Partager » de
YouTube, TikTok, Instagram ou Facebook ; l'analyse continue en arrière-plan ; on révise avec le Tuteur.
Pas de recherche de vidéos ni de Hub ; seule recommandation : le florilège Tournesol de l'accueil
(`components/tournesol/TournesolRecommendations`, proxy `/api/tournesol/recommendations/raw`, requête
authentifiée). Features complexes (mind maps, playlists, debate) → absentes de l'UI.

Chaque écran a l'en-tête commun `components/navigation/AppHeader` : logo DeepSight en haut à gauche
(retour à l'accueil, `utils/goHome`), flèche de retour sur les sous-pages, actions à droite
(« Paramètres » sur l'accueil). Logos des plateformes : `components/brand/BrandLogos`.

### Navigation (4 onglets)

| Route | Rôle |
| --- | --- |
| `(tabs)/index` | Accueil : logos, coller un lien, « En cours », florilège Tournesol, astuce Partager, récentes |
| `(tabs)/library` | Bibliothèque : liste, filtres, recherche titres + contenu (recherche sémantique) |
| `(tabs)/tutor` | Tuteur : stats, reprendre, vidéos à réviser (le Tuteur part de l'analyse de chaque vidéo) |
| `(tabs)/profile` | Profil et paramètres (lien vers l'abonnement) |
| `(tabs)/analysis/[id]` (cachée) | Analyse : Résumé · Sources · Visuel, barre « Pose une question » + micro ; en lisant, la vidéo et les barres du bas se replient |
| `(tabs)/revise/[id]` (cachée) | Réviser une vidéo : flashcards, quiz, Tuteur de la vidéo (dialogue écrit, avec dictée) |
| `(tabs)/subscription` (cachée) | Abonnement (ouvert depuis Profil et les offres) |
| `conversation` (modale) | Chat de la vidéo, avec dictée (`src/utils/appRoutes.ts` → `conversationRoute`, `dictate`) |
| `share-target` (modale) | Arrivée d'un partage : lance l'analyse |

### Options avant chaque analyse

Chaque lancement (lien collé, partage, florilège Tournesol) passe par « Options de l'analyse »
(`components/analysis/LaunchOptionsForm` ; feuille `LaunchOptionsSheet` sur l'accueil, intégrée à
`share-target`) : mode, langue de la synthèse, recherche approfondie (`deep_research`, Expert) et
options exécutées après l'analyse — sources scientifiques OpenAlex/Semantic Scholar/arXiv, vérification
des faits, définitions enrichies (`utils/launchOptions`, `services/analysisExtras`,
`stores/analysisExtrasStore`). L'onglet Sources les affiche sans attendre le bouton. Les derniers
choix servent de valeurs par défaut (analysisStore).

### Dictée et Tuteur (plus d'appels vocaux)

- Décembre 2026 (RGPD) : les appels vocaux ElevenLabs, le Tuteur oral, la lecture audio (TTS) et
  les statistiques d'usage ont été retirés de l'app. Ne pas les réintroduire, ni de SDK de voix
  ou de traceur, sans mettre à jour la politique de confidentialité et
  `backend/src/core/subprocessors.py`.
- Dictée (`hooks/useDictation`, `components/conversation/DictationButton`) : toucher pour
  dicter, toucher pour arrêter (2 min max). L'enregistrement m4a mono part à
  `POST /api/dictation/transcribe` (Voxtral, Mistral UE, 20 min par jour), le fichier est
  effacé du téléphone, et le texte s'ajoute au champ sans être envoyé. Mention à la première
  utilisation (AsyncStorage `deepsight_dictation_notice_seen`). Présente dans le chat
  (`ConversationInput`), le Tuteur écrit (`TutorMiniChat`) et via le micro de `AskBar`
  (`conversationRoute(id, { dictate: true })`).
- iOS : le micro n'est ouvert que pendant l'enregistrement (`allowsRecording` remis à false
  juste après). Seule autorisation demandée : le micro (texte FR par défaut, `locales/en.json`).
- Profil : « Télécharger mes données » (ZIP de `GET /api/auth/me/export`), liens vers
  `/legal/privacy`, `/legal/cgu`, `/legal` (`constants/legal.ts`), contact RGPD. Connexion et
  inscription : `components/auth/LegalNotice`.
- Flashcards et quiz : mode d'emploi à la première utilisation (`study/StudyCoachMarks`, clés
  AsyncStorage `deepsight_flashcards_help_seen` / `deepsight_quiz_help_seen`), bouton « ? ».
  Flashcards : toucher = retourner, glisser → = je savais, ← = à revoir. Quiz : plus de passage
  automatique, « Question suivante » ou glisser la question ; le geste (RNGH Pan,
  `failOffsetY`) est sur le contenu, à l'intérieur de la ScrollView, jamais autour.

### Écran d'analyse et défilement

- Écran d'analyse : aucune vue autour du texte ne doit changer de taille pendant le scroll (iOS
  compense le déplacement et le défilement se bloque).
- Jamais de Pressable / Touchable autour d'une ScrollView ou d'une liste : sur iOS (Fabric), une
  ScrollView ne défile plus quand un ancêtre est le répondeur JS
  (`RCTScrollViewComponentView._shouldDisableScrollInteraction`). `DismissKeyboardView`, à la
  racine, ne prend le toucher que clavier ouvert.

### Titres des vidéos

Chaque analyse a un vrai titre : YouTube garde le sien ; TikTok, Instagram et Facebook (une
légende) reçoivent un titre inventé d'après l'analyse (`backend/src/videos/title_generation.py`,
colonnes `summaries.title_source` / `original_title`, alembic 038). Rien à faire côté mobile.

### Analyse en arrière-plan

`useLaunchAnalysis` lance l'analyse et l'inscrit dans `stores/analysisTasksStore` (persisté).
`components/analysis/AnalysisTaskRunner` (monté à la racine) suit chaque tâche avec `statusPoller`
au premier plan ; le serveur envoie une notification push à la fin (`useNotificationNavigation`
ouvre l'analyse au tap). L'écran de progression (`StreamingOverlay`) ne fait plus de polling.

### Android

- **Pas de dossier `android/` committé** (ignoré par git) : EAS Build le génère depuis `app.json` +
  `app.config.js` (Continuous Native Generation). L'ancien dossier, figé en février 2026, faisait
  ignorer `app.json` à EAS : les filtres de partage (`SEND text/*`) n'arrivaient pas dans les builds.
  Vérifier en local : `npx expo prebuild -p android --no-install`, lire `android/app/src/main/AndroidManifest.xml`, puis supprimer `android/`.
- **Notifications push** : Expo passe par Firebase (FCM). `app.config.js` ajoute
  `android.googleServicesFile` depuis la variable EAS de type fichier `GOOGLE_SERVICES_JSON`
  (ou un `./google-services.json` local, ignoré par git). Sans ce fichier, le build passe mais
  Android ne reçoit pas de push. Il faut aussi la clé de compte de service FCM V1 dans les
  identifiants EAS (`eas credentials` → Android → Push Notifications).
- Les push d'analyse partent sur le canal `analysis` (créé par `setupNotificationChannels`).
- Edge-to-edge (SDK 54) : la barre d'onglets réserve `insets.bottom` sur Android aussi.
- Test hors Play Store : profil `preview` (APK, distribution interne).

## Structure

| Dossier                   | Rôle                                         | Fichiers clés                                                                                      |
| ------------------------- | -------------------------------------------- | -------------------------------------------------------------------------------------------------- |
| `app/`                    | Expo Router v2 (file-based routing)          | `(auth)/`, `(tabs)/`, `_layout.tsx`                                                                |
| `app/(tabs)/`             | Onglets principaux                           | `index.tsx` (Home), `library.tsx`, `study.tsx`, `profile.tsx`, `subscription.tsx`                  |
| `app/(tabs)/analysis/`    | Détail analyse                               | `[id].tsx` (4 tabs)                                                                                |
| `src/components/`         | 110+ composants                              | Sous-dossiers : `analysis/`, `chat/`, `study/`, `ui/`, `tournesol/`, `backgrounds/`                |
| `src/services/api.ts`     | Client API (1722 lines — mirror du frontend) | Modules : authApi, videoApi, chatApi, billingApi, studyApi, etc.                                   |
| `src/contexts/`           | 8 React Contexts                             | `AuthContext.tsx`, `PlanContext.tsx`, `ThemeContext.tsx`, `ErrorContext.tsx`, `OfflineContext.tsx` |
| `src/stores/`             | Zustand stores                               | `analysisStore.ts`, `studyStore.ts`, `authStore.ts`                                                |
| `src/hooks/`              | 9 custom hooks                               | —                                                                                                  |
| `src/theme/`              | Design system                                | Colors, spacing, typography, shadows                                                               |
| `src/constants/config.ts` | Config                                       | API URL, Google Client IDs (web, Android, iOS), timeouts                                           |
| `src/types/`              | TypeScript definitions                       | —                                                                                                  |
| `src/i18n/`               | FR + EN                                      | —                                                                                                  |

## Conventions obligatoires

- **Expo Router v2** (file-based routing dans `app/`)
- **StyleSheet.create** pour tous les styles (pas de Tailwind en RN)
- **react-native-reanimated 4.1** pour les animations
- **@shopify/flash-list** pour les listes longues (pas FlatList)
- **expo-secure-store** pour les tokens, **AsyncStorage** pour le reste
- **@gorhom/bottom-sheet** pour les bottom sheets
- TypeScript strict, zéro `any`
- Tester la compatibilité iOS ET Android

## Auth

```typescript
// Contexte : src/contexts/AuthContext.tsx
// Google OAuth : @react-native-google-signin + expo-auth-session
// Flow : Google token → POST /api/auth/google/token → JWT session
// Tokens stockés dans expo-secure-store
```

## Feature gating

```typescript
// src/contexts/PlanContext.tsx
// Vérifie plan + platform=mobile via l'API
// Les features non disponibles affichent un CTA vers l'app web
```

## API sync ⚠️

`src/services/api.ts` doit rester **synchronisé** avec `frontend/src/services/api.ts`.
Mêmes endpoints, mêmes types de retour. Si on ajoute un endpoint au frontend, l'ajouter aussi ici.

## Build & test

```bash
npx expo start              # Dev server (Expo Go)
npx expo start --clear      # Avec cache clear
npm run typecheck            # tsc --noEmit
npm run test                 # Jest + Testing Library RN
eas build --platform ios --profile production    # Build prod iOS
eas build --platform android --profile production # Build prod Android
eas update                   # OTA update (sans rebuild)
```

## ⚠️ Pièges courants

- `expo-secure-store` a des limites de taille (2048 bytes par clé) — ne pas stocker de gros objets
- Expo Go ne supporte pas tous les modules natifs — tester sur un dev build si besoin
- Les images SVG nécessitent `react-native-svg` + `react-native-svg-transformer`
- Le hot reload peut casser l'état des contexts → redémarrer le serveur si comportement bizarre

_Mis à jour : avril 2026_
