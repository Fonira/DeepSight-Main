import type { GlobalSearchResponse } from "./search";

// ── User & Auth ──

export interface User {
  id: number;
  username: string;
  email: string;
  avatar_url?: string;
  /** "unlimited" = compte admin (seul autorisé en mode privé). */
  plan:
    | "free"
    | "starter"
    | "pro"
    | "expert"
    | "student"
    | "team"
    | "unlimited";
  credits: number;
  credits_monthly: number;
  default_lang?: string;
  default_mode?: string;
  /**
   * Couche visuelle (frames + Mistral Vision) activée sur le serveur
   * (`VISUAL_ANALYSIS_ENABLED`). Champ calculé de `UserResponse`, renvoyé
   * par login, refresh et /auth/me.
   */
  visual_analysis_available?: boolean;
  /**
   * Appels vocaux ElevenLabs utilisables sur le serveur : clé configurée et
   * kill switch `VOICE_CALL_DISABLED` coupé (l'admin garde l'accès). Champ
   * calculé de `UserResponse`. Ne dit rien du plan, vérifié à /voice/session.
   */
  voice_available?: boolean;
}

export interface AuthTokens {
  accessToken: string | null;
  refreshToken: string | null;
}

export interface LoginResponse {
  access_token: string;
  refresh_token: string;
  user: User;
}

// ── Analysis ──

export interface AnalyzeOptions {
  mode?: "accessible" | "standard" | "expert";
  lang?: "fr" | "en" | "es" | "de";
  category?: string;
  model?: string;
  force_refresh?: boolean;
}

export interface AnalyzeResponse {
  task_id: string;
}

export interface TaskStatus {
  status: "pending" | "processing" | "completed" | "failed" | "cancelled";
  progress: number;
  message: string;
  result?: {
    summary_id: number;
    video_title?: string;
  };
  error?: string;
}

export interface TournesolData {
  found: boolean;
  tournesol_score: number | null; // Score brut (-100 à +100)
  n_comparisons: number;
  n_contributors: number;
  criteria_scores?: { criteria: string; score: number }[];
}

export interface Summary {
  id: number;
  video_title: string;
  video_channel: string;
  video_url: string;
  thumbnail_url: string;
  category: string;
  reliability_score: number;
  summary_content: string;
  concepts?: Concept[];
  key_points?: string[];
  facts_to_verify?: string[];
  created_at: string;
  tournesol?: TournesolData;
  // 📊 Engagement metadata
  view_count?: number;
  like_count?: number;
  content_type?: "video" | "carousel" | "short" | "live";
  // 💬 Community analysis (2026-05-17 — alembic 029, sprint Comments PR4 ext).
  community_analysis?: CommunityTake | null;

  // 🔗 External pages (2026-05-17 — alembic 031, sprint External Pages PR4 ext).
  // Pages externes citées dans la description vidéo, scrapées + résumées par
  // Mistral. NULL = pas analysé (free plan, description vide, aucune URL
  // exploitable, toutes les pages ont échoué, etc.).
  external_pages?: ExternalPagesData | null;
}

// ─── Community Take (verdict communauté) ──────────────────────────────────────
// Mirror frontend/mobile et backend `comments/schemas.py::CommunityTake`.

export type CommunityAgreementSignal =
  | "agree"
  | "disagree"
  | "mixed"
  | "unclear";

export type CommunityVoiceStance =
  | "agree"
  | "disagree"
  | "neutral"
  | "question";

export interface CommunityTopVoice {
  author: string;
  excerpt: string;
  stance: CommunityVoiceStance;
  like_count: number;
}

export interface CommunitySentimentDistribution {
  positive: number;
  neutral: number;
  negative: number;
}

export interface CommunityTake {
  agreement_signal: CommunityAgreementSignal;
  sentiment_distribution: CommunitySentimentDistribution;
  controversies: string[];
  community_summary: string;
  top_voices: CommunityTopVoice[];
  comments_analyzed: number;
  model_used: string;
  generated_at?: string;
  is_truncated?: boolean;
  disabled?: boolean;
  insufficient_data?: boolean;
}

// ─── External Pages (PR3 backend / PR4 UI extension) ──────────────────────────
// Mirror backend `videos/external_pages/orchestrator.py` (statuts canoniques)
// et `frontend/src/services/api.ts` (types web). Persisté JSONB dans
// `Summary.external_pages` depuis alembic 031.

export type ExternalPageStatus =
  | "ok"
  | "error"
  | "paywall"
  | "non_html"
  | "http_error"
  | "timeout"
  | "empty";

export interface ExternalPageCitation {
  url: string;
  final_url: string;
  title: string;
  summary: string;
  key_claims: string[];
  status: ExternalPageStatus;
  fetched_via_proxy: boolean;
  bytes_fetched: number;
}

export interface ExternalPagesStats {
  candidates_found: number;
  after_dedup: number;
  after_blacklist: number;
  after_cap: number;
  successful: number;
  paywalled: number;
  errored: number;
}

export interface ExternalPagesData {
  extracted_at: string;
  schema_version: number;
  stats: ExternalPagesStats;
  pages: ExternalPageCitation[];
}

export interface Concept {
  name: string;
  definition: string;
}

export interface RecentAnalysis {
  videoId: string;
  summaryId: number;
  title: string;
  timestamp: number;
  platform?: "youtube" | "tiktok";
}

// ── Chat ──

export interface ChatMessage {
  /** Identifiant stable côté backend (ChatHistoryItem.id) — optionnel pour
   *  rétrocompat avec les bulles fabriquées localement avant ack serveur. */
  id?: string;
  role: "user" | "assistant";
  content: string;
  /** ISO 8601 timestamp from backend ChatHistoryItem.timestamp. */
  timestamp?: string;
  /**
   * Date de création renvoyée par GET /chat/{id}/history (`ChatMessage`
   * backend) : ISO 8601 en UTC, sans suffixe de fuseau.
   */
  created_at?: string;
  web_search_used?: boolean;
  /** Source du message — "text" pour un chat clavier, "voice" pour un
   *  transcript ElevenLabs persisté côté backend. Défaut "text" si omis
   *  (rétrocompat avec les payloads ChatView v1 qui n'ont pas le champ). */
  source?: "text" | "voice";
  /** Speaker du message voice (uniquement quand source="voice"). */
  voice_speaker?: "user" | "agent" | null;
  /** Identifiant de la session voice ElevenLabs liée au transcript. */
  voice_session_id?: string | null;
  /** Décalage en secondes depuis le début de la session voice. */
  time_in_call_secs?: number | null;
}

export interface ChatOptions {
  mode?: string;
  use_web_search?: boolean;
}

export interface ChatResponse {
  response: string;
  web_search_used: boolean;
}

// ── Guest (mode découverte) ──

/** Réponse de POST /api/videos/analyze/guest (éphémère, non sauvegardée). */
export interface GuestAnalyzeResponse {
  video_title: string;
  video_channel: string;
  video_duration: number;
  thumbnail_url: string;
  summary_content: string;
  category: string;
  word_count: number;
  mode: string;
  lang: string;
  remaining_analyses: number;
}

// ── Quick Chat ──

export interface QuickChatResponse {
  summary_id: number;
  video_title: string;
  word_count: number;
  message: string;
}

// ── Plan Info ──

export interface PlanFeatures {
  analysis: boolean;
  synthesis: boolean;
  chat: boolean;
  flashcards: boolean;
  mind_maps: boolean;
  web_search: boolean;
  playlists: boolean;
  exports: boolean;
}

export interface VoiceQuotaInfo {
  /** Free : essai gratuit lifetime déjà consommé ? */
  trial_used: boolean;
  /** Expert : minutes de voice call utilisées dans le mois courant. */
  monthly_minutes_used: number;
}

export interface PlanInfo {
  plan_name: string;
  plan_id: User["plan"];
  /** -1 = illimité. */
  monthly_analyses: number;
  analyses_this_month: number;
  credits: number;
  credits_monthly: number;
  features: PlanFeatures;
  /** Quick Voice Call quota (I4) — exposé par /api/billing/my-plan. */
  voice_quota?: VoiceQuotaInfo;
}

// ── Settings ──

export interface ExtensionSettings {
  defaultMode: "accessible" | "standard" | "expert";
  defaultLang: "fr" | "en" | "es" | "de";
  showNotifications: boolean;
}

export const DEFAULT_SETTINGS: ExtensionSettings = {
  defaultMode: "standard",
  defaultLang: "fr",
  showNotifications: true,
};

// ── Message Passing ──

export type MessageAction =
  | "CHECK_AUTH"
  | "GET_USER"
  | "LOGIN"
  | "GOOGLE_LOGIN"
  | "VERIFY_2FA"
  | "GET_AUTH_PROVIDERS"
  | "LOGOUT"
  | "START_ANALYSIS"
  | "ANALYZE_VIDEO"
  | "GET_TASK_STATUS"
  | "GET_SUMMARY"
  | "ASK_QUESTION"
  | "GET_CHAT_HISTORY"
  | "CLEAR_CHAT_HISTORY"
  | "OPEN_POPUP"
  | "SYNC_AUTH_FROM_WEBSITE"
  | "ANALYSIS_PROGRESS"
  | "GET_PLAN"
  | "START_GUEST_ANALYSIS"
  | "SHARE_ANALYSIS"
  | "QUICK_CHAT"
  | "CANCEL_ANALYSIS"
  | "OPEN_VOICE_PANEL"
  // Sprint Auth V2 — révocation des sessions
  | "REVOKE_ALL_OTHER_SESSIONS"
  | "VOICE_CREATE_SESSION"
  | "VOICE_APPEND_TRANSCRIPT"
  | "VOICE_GET_PREFERENCES"
  | "VOICE_UPDATE_PREFERENCES"
  | "VOICE_GET_CATALOG"
  | "GET_VOICE_BUTTON_STATE"
  | "GET_AUTH_TOKEN"
  // Recherche sémantique V1 (Phase 4 extension)
  | "SEARCH_GLOBAL"
  | "GET_RECENT_QUERIES";

export interface ExtensionMessage {
  action: MessageAction;
  data?: Record<string, unknown>;
}

/** État renvoyé au content script YouTube par GET_VOICE_BUTTON_STATE. */
export interface VoiceButtonState {
  plan: "free" | "pro" | "expert";
  trialUsed: boolean;
  monthlyMinutesUsed: number;
  /** Couche visuelle activée côté API (`user.visual_analysis_available`). */
  visualAnalysisAvailable: boolean;
  /** Voix compilée dans ce build et branchée côté API (`isVoiceEnabled`). */
  voiceAvailable: boolean;
}

export interface MessageResponse {
  success?: boolean;
  authenticated?: boolean;
  user?: User;
  status?: TaskStatus;
  summary?: Summary;
  plan?: PlanInfo;
  result?: unknown;
  error?: string;
  /** Code machine de l'erreur (`private_mode`, `rate_limited`…), cf. apiError.ts. */
  errorCode?: string;
  /** Statut HTTP de l'erreur API (0 = erreur réseau). */
  httpStatus?: number;
  /** Secondes à attendre avant de réessayer (429). */
  retryAfter?: number;
  /** `detail` objet renvoyé par l'API (ex. quota voice 402). */
  errorDetail?: Record<string, unknown>;
  share_url?: string;
  state?: VoiceButtonState;
  // Phase 4 — Semantic Search V1
  searchResults?: GlobalSearchResponse;
  recentQueries?: string[];
}

// ── Category Icons ──

export const CATEGORY_ICONS: Record<string, string> = {
  tech: "\u{1F4BB}",
  science: "\u{1F52C}",
  education: "\u{1F4DA}",
  news: "\u{1F4F0}",
  entertainment: "\u{1F3AC}",
  gaming: "\u{1F3AE}",
  music: "\u{1F3B5}",
  sports: "\u26BD",
  business: "\u{1F4BC}",
  lifestyle: "\u{1F31F}",
  other: "\u{1F4CB}",
};
