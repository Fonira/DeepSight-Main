import Browser, {
  type Runtime,
  type Alarms,
  type Storage,
} from "./utils/browser-polyfill";
import { API_BASE_URL, GOOGLE_CLIENT_ID, WEBAPP_URL } from "./utils/config";
import {
  getStoredTokens,
  setStoredTokens,
  setStoredUser,
  clearStoredAuth,
  getStoredUser,
  addRecentAnalysis,
} from "./utils/storage";
import { extractVideoId, toApiVideoUrl } from "./utils/video";
import {
  ApiError,
  ERROR_CODES,
  LEGACY_ERROR_MESSAGES,
  apiErrorFromResponse,
  networkError,
  toErrorResponse,
} from "./utils/apiError";
import { expiresWithin } from "./utils/jwt";
import { normalizePlanInfo } from "./utils/plan";
import { isVoiceEnabled } from "./utils/features";
import { EXTENSION_WELCOME_URL } from "./utils/webappLinks";
import { drainCrashes } from "./utils/crash-logger";
import { reportCrashes } from "./utils/sentry-reporter";
import type {
  ExtensionMessage,
  MessageResponse,
  AnalyzeOptions,
  User,
  LoginResponse,
  AnalyzeResponse,
  TaskStatus,
  Summary,
  ChatResponse,
  ChatOptions,
  ChatMessage,
  PlanInfo,
  QuickChatResponse,
  GuestAnalyzeResponse,
} from "./types";
import type {
  GlobalSearchOptions,
  GlobalSearchResponse,
  RecentQueriesResponse,
} from "./types/search";

// ─── SidePanel toggle behavior (Chrome 114+) ──────────────────────────────
// Native click-to-toggle: clicking the action icon opens the sidebar; clicking again closes it.
chrome.runtime.onInstalled.addListener(() => {
  if (typeof chrome !== "undefined" && chrome.sidePanel?.setPanelBehavior) {
    chrome.sidePanel
      .setPanelBehavior({ openPanelOnActionClick: true })
      .catch((err) =>
        console.error("[deepsight] setPanelBehavior failed", err),
      );
  }
});

// Notify the sidebar when active tab changes (sync current video).
// The sidebar subscribes to TAB_CHANGED via chrome.runtime.onMessage.
chrome.tabs.onActivated.addListener(({ tabId }) => {
  chrome.runtime.sendMessage({ action: "TAB_CHANGED", tabId }).catch(() => {
    // Sidebar may not be open — silently ignored.
  });
});

// ─── URL_CHANGED relay (content script → sidebar) ─────────────────────────
// Content script observes URL changes on YouTube/TikTok SPAs and emits URL_CHANGED.
// We re-emit as VIDEO_URL_UPDATED so the sidebar (separate context) can react.
chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (message?.action === "URL_CHANGED") {
    chrome.runtime
      .sendMessage({
        action: "VIDEO_URL_UPDATED",
        payload: message.payload,
      })
      .catch(() => {
        // Sidebar may not be open — silently ignored.
      });
    sendResponse?.({ ok: true });
    return false; // synchronous response
  }
  return undefined; // not our message — let other listeners handle
});

// ── Core API Request ──

/**
 * Status tripartite du refresh : on ne veut JAMAIS clear l'auth sur une
 * erreur transitoire (réseau coupé, 5xx serveur, timeout). Seul un 401
 * explicite du backend signifie que le refresh_token est vraiment invalide.
 */
type RefreshResult = "ok" | "invalid_token" | "transient";

// ── Rate limiting (429) ──
//
// L'API limite à 300 req/min par IP (5/min sur /auth/login, 10/min sur
// /videos/analyze) et renvoie `Retry-After`. Après une 429, on n'appelle plus
// le même endpoint avant l'échéance : l'appelant reçoit immédiatement la même
// erreur `rate_limited` (avec le délai restant) au lieu de relancer une
// requête — sinon le polling du side panel enchaînait les 429 en boucle.
// Mémoire du SW uniquement : s'il est tué, on refait au pire une requête.
const DEFAULT_RATE_LIMIT_S = 60;
const rateLimitedUntil = new Map<string, number>();

/** `/videos/status/abc?x=1` → `/videos/status` (granularité du cooldown). */
export function rateLimitKey(endpoint: string): string {
  return endpoint.split("?")[0].split("/").slice(0, 3).join("/");
}

function rateLimitedMessage(seconds: number): string {
  // Même formulation que le backend (messages API en français) ; l'UI
  // traduit via errorCode = rate_limited.
  return `Trop de requêtes. Réessayez dans ${seconds} secondes.`;
}

function assertNotRateLimited(endpoint: string): void {
  const key = rateLimitKey(endpoint);
  const until = rateLimitedUntil.get(key);
  if (until === undefined) return;
  const remainingMs = until - Date.now();
  if (remainingMs <= 0) {
    rateLimitedUntil.delete(key);
    return;
  }
  const seconds = Math.ceil(remainingMs / 1000);
  throw new ApiError({
    status: 429,
    code: ERROR_CODES.RATE_LIMITED,
    message: rateLimitedMessage(seconds),
    retryAfter: seconds,
  });
}

/** Enregistre le cooldown d'une 429 ; renvoie l'erreur à lever. */
function noteRateLimit(endpoint: string, error: ApiError): ApiError {
  if (error.status !== 429) return error;
  const seconds = error.retryAfter ?? DEFAULT_RATE_LIMIT_S;
  rateLimitedUntil.set(rateLimitKey(endpoint), Date.now() + seconds * 1000);
  if (error.retryAfter !== undefined) return error;
  return new ApiError({
    status: 429,
    code: ERROR_CODES.RATE_LIMITED,
    message: error.message,
    retryAfter: seconds,
    detail: error.detail,
  });
}

/** Réservé aux tests : vide les cooldowns 429. */
export function resetRateLimitsForTests(): void {
  rateLimitedUntil.clear();
}

async function apiRequest<T>(
  endpoint: string,
  options: RequestInit = {},
): Promise<T> {
  assertNotRateLimited(endpoint);
  const accessToken = await getFreshAccessToken();

  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string>),
  };

  if (accessToken) {
    headers["Authorization"] = `Bearer ${accessToken}`;
  }

  const response = await fetchApi(endpoint, { ...options, headers });

  if (response.status === 401) {
    if (!accessToken) {
      // Aucun compte connecté (mode découverte) : ce n'est pas une session
      // expirée, il faut se connecter. Rien à rafraîchir ni à effacer.
      throw new ApiError({
        status: 401,
        code: ERROR_CODES.AUTH_REQUIRED,
        message: LEGACY_ERROR_MESSAGES.AUTH_REQUIRED,
      });
    }
    const refreshed = await tryRefreshToken();
    if (refreshed === "ok") {
      const { accessToken: newToken } = await getStoredTokens();
      headers["Authorization"] = `Bearer ${newToken}`;
      const retryResponse = await fetchApi(endpoint, { ...options, headers });
      if (!retryResponse.ok) {
        throw noteRateLimit(endpoint, await apiErrorFromResponse(retryResponse));
      }
      return parseJsonBody<T>(retryResponse);
    }
    if (refreshed === "transient") {
      // Backend down / réseau coupé / 5xx — on ne clear PAS l'auth, l'user
      // peut retry plus tard sans avoir à se relogguer.
      console.warn("[DeepSight] Refresh transiently failed — keeping tokens.");
      throw networkError();
    }
    // refreshed === "invalid_token" → vraie expiration / révocation explicite.
    await clearStoredAuth();
    console.warn(
      "[DeepSight] Session expired, refresh failed. User needs to re-login.",
    );
    throw new ApiError({
      status: 401,
      code: ERROR_CODES.SESSION_EXPIRED,
      message: LEGACY_ERROR_MESSAGES.SESSION_EXPIRED,
    });
  }

  if (!response.ok) {
    throw noteRateLimit(endpoint, await apiErrorFromResponse(response));
  }

  return parseJsonBody<T>(response);
}

/**
 * L'access token vit 60 min (Sprint C, refresh token 30 j). On le rafraîchit
 * quand il expire dans moins d'une minute, avant d'envoyer la requête,
 * plutôt que d'attendre le 401 (l'ancienne logique supposait 7 jours et ne
 * rafraîchissait qu'au bout de 24 h). Utile aussi pour GET_AUTH_TOKEN, dont
 * le token part dans l'URL d'un EventSource sans passer par apiRequest.
 */
const ACCESS_TOKEN_REFRESH_MARGIN_MS = 60_000;

async function getFreshAccessToken(): Promise<string | null> {
  const { accessToken } = await getStoredTokens();
  if (!accessToken || !expiresWithin(accessToken, ACCESS_TOKEN_REFRESH_MARGIN_MS)) {
    return accessToken;
  }
  const refreshed = await tryRefreshToken();
  if (refreshed !== "ok") {
    // invalid_token / transient : on garde le token courant, le 401 éventuel
    // suivra le chemin habituel (refresh → SESSION_EXPIRED ou NETWORK_ERROR).
    return accessToken;
  }
  const fresh = await getStoredTokens();
  return fresh.accessToken ?? accessToken;
}

/** `fetch` vers l'API ; un rejet réseau devient une `ApiError` typée. */
async function fetchApi(
  endpoint: string,
  init: RequestInit,
): Promise<Response> {
  try {
    return await fetch(`${API_BASE_URL}${endpoint}`, init);
  } catch {
    throw networkError();
  }
}

async function parseJsonBody<T>(response: Response): Promise<T> {
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

// ── Auth API ──

// In-memory guard : déduplique les refresh dans la MÊME instance de SW
// (efficace tant que le SW ne meurt pas entre deux appels concurrents).
let inflightRefresh: Promise<RefreshResult> | null = null;

// Storage guard : survit au kill du SW MV3. Si Chrome tue le SW à mi-refresh
// et qu'un nouveau message arrive (ré-instancie le SW), le storage.session
// signale qu'un refresh est déjà en cours côté backend → on attend la fin
// au lieu de lancer un second POST /auth/refresh redondant qui pourrait
// invalider le refresh_token rotaté par le premier (race condition).
//
// `chrome.storage.session` est cleared au redémarrage de Chrome (sécurité)
// mais persiste à travers les morts/respawn du SW. La clé porte un timestamp
// pour expirer automatiquement les locks orphelins (SW mort sans cleanup).
const REFRESH_LOCK_KEY = "auth_refresh_in_flight";
const REFRESH_LOCK_TTL_MS = 15_000; // refresh API timeout 5-10s + marge

interface SessionStorageApi {
  get?: (key: string) => Promise<Record<string, unknown>>;
  set?: (data: Record<string, unknown>) => Promise<void>;
  remove?: (key: string) => Promise<void>;
}

function getSessionStorage(): SessionStorageApi | undefined {
  return (
    chrome as unknown as {
      storage?: { session?: SessionStorageApi };
    }
  ).storage?.session;
}

async function acquireRefreshLock(): Promise<boolean> {
  const store = getSessionStorage();
  if (!store?.get || !store?.set) return true; // pas de session storage → degrade gracefully
  const existing = await store.get(REFRESH_LOCK_KEY);
  const lock = existing[REFRESH_LOCK_KEY] as { startedAt?: number } | undefined;
  if (lock?.startedAt && Date.now() - lock.startedAt < REFRESH_LOCK_TTL_MS) {
    return false;
  }
  await store.set({ [REFRESH_LOCK_KEY]: { startedAt: Date.now() } });
  return true;
}

async function releaseRefreshLock(): Promise<void> {
  const store = getSessionStorage();
  if (!store?.remove) return;
  try {
    await store.remove(REFRESH_LOCK_KEY);
  } catch {
    /* ignore — TTL expirera de toute façon */
  }
}

async function tryRefreshToken(): Promise<RefreshResult> {
  if (inflightRefresh) return inflightRefresh;
  inflightRefresh = (async () => {
    try {
      const acquired = await acquireRefreshLock();
      if (!acquired) {
        // Un autre SW (ou ancien instance pre-kill) est déjà sur le coup.
        // Plutôt que de partir en parallèle, on signale "transient" : le
        // caller (apiRequest 401 path) gardera les tokens et l'user pourra
        // retry — d'ici-là, l'autre refresh aura terminé.
        return "transient";
      }
      try {
        return await doRefreshToken();
      } finally {
        await releaseRefreshLock();
      }
    } finally {
      inflightRefresh = null;
    }
  })();
  return inflightRefresh;
}

async function doRefreshToken(): Promise<RefreshResult> {
  const { refreshToken } = await getStoredTokens();
  if (!refreshToken) {
    return "invalid_token";
  }

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}/auth/refresh`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: refreshToken }),
    });
  } catch {
    // Network error (offline, DNS, fetch abort) — surtout pas clear l'auth.
    return "transient";
  }

  if (response.status === 401) {
    // Backend dit explicitement "ce refresh_token n'est plus valide".
    return "invalid_token";
  }

  if (!response.ok) {
    // 5xx / 502 Caddy / 504 timeout — transient, on retry plus tard.
    return "transient";
  }

  try {
    const data: LoginResponse = await response.json();
    if (!data.access_token) {
      return "transient";
    }
    // Bug #10: keep existing refresh_token if server doesn't send a new one
    const newRefreshToken = data.refresh_token || refreshToken;
    await setStoredTokens(data.access_token, newRefreshToken);
    await setStoredUser(data.user);
    return "ok";
  } catch {
    return "transient";
  }
}

async function login(email: string, password: string): Promise<User> {
  assertNotRateLimited("/auth/login");
  const response = await fetchApi("/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });

  if (!response.ok) {
    // 401 identifiants, 403 EMAIL_NOT_VERIFIED ou {code:"private_mode"},
    // 429 (5 tentatives/min) : toujours un message lisible.
    throw noteRateLimit(
      "/auth/login",
      await apiErrorFromResponse(response, "Login failed"),
    );
  }

  const data: LoginResponse = await response.json();
  await setStoredTokens(data.access_token, data.refresh_token);
  await setStoredUser(data.user);
  return data.user;
}

/**
 * Double authentification : échange le `mfa_token` (403 mfa_required de
 * /auth/login ou /auth/google/token) et le code contre les jetons de session.
 */
async function verifyTwoFactor(mfaToken: string, code: string): Promise<User> {
  assertNotRateLimited("/auth/2fa/verify");
  const response = await fetchApi("/auth/2fa/verify", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mfa_token: mfaToken, code }),
  });

  if (!response.ok) {
    // 400 code faux, 401 mfa_expired, 429 trop d'essais : message lisible.
    throw noteRateLimit(
      "/auth/2fa/verify",
      await apiErrorFromResponse(response, "Two-factor verification failed"),
    );
  }

  const data: LoginResponse = await response.json();
  await setStoredTokens(data.access_token, data.refresh_token);
  await setStoredUser(data.user);
  return data.user;
}

/**
 * Generate a cryptographically random nonce for OpenID Connect id_token
 * replay protection. Google embeds this nonce in the signed id_token — if an
 * attacker replays an old token it won't match our freshly generated nonce.
 */
function generateOidcNonce(): string {
  const arr = new Uint8Array(16);
  crypto.getRandomValues(arr);
  return Array.from(arr, (b) => b.toString(16).padStart(2, "0")).join("");
}

/**
 * La connexion Google est-elle configurée côté serveur ?
 *
 * `GET /auth/google/login` répond 400 (« Google OAuth non activé ») ou 500
 * (client ID absent) tant que GOOGLE_CLIENT_ID n'est pas renseigné. Sans
 * cette vérification, l'utilisateur passait par la popup Google pour finir
 * sur « Invalid Google ID token ».
 *
 * `null` = inconnu (réseau, 429, 5xx transitoire) : on laisse tenter.
 */
async function isGoogleAuthAvailable(): Promise<boolean | null> {
  if (!GOOGLE_CLIENT_ID) return false;
  let response: Response;
  try {
    response = await fetchApi("/auth/google/login", { method: "GET" });
  } catch {
    return null;
  }
  if (response.ok) return true;
  if ([400, 404, 500, 501].includes(response.status)) return false;
  return null;
}

function googleUnavailableError(): ApiError {
  return new ApiError({
    status: 503,
    code: ERROR_CODES.GOOGLE_UNAVAILABLE,
    message: "Google sign-in is not configured. Use email/password login.",
  });
}

async function loginWithGoogle(): Promise<User> {
  if ((await isGoogleAuthAvailable()) === false) {
    throw googleUnavailableError();
  }

  assertNotRateLimited("/auth/google/token");
  const redirectUrl = Browser.identity.getRedirectURL();
  const nonce = generateOidcNonce();

  // OpenID Connect hybrid flow: ask Google for a signed id_token (JWT).
  // The backend verifies the JWT signature + audience + nonce cryptographically,
  // which is more secure than trusting a bearer access_token. scope=openid is
  // required to obtain an id_token.
  const authUrl =
    `https://accounts.google.com/o/oauth2/v2/auth` +
    `?client_id=${encodeURIComponent(GOOGLE_CLIENT_ID)}` +
    `&redirect_uri=${encodeURIComponent(redirectUrl)}` +
    `&response_type=${encodeURIComponent("id_token token")}` +
    `&scope=${encodeURIComponent("openid email profile")}` +
    `&nonce=${encodeURIComponent(nonce)}` +
    `&prompt=select_account`;

  const responseUrl = await Browser.identity.launchWebAuthFlow({
    url: authUrl,
    interactive: true,
  });

  if (!responseUrl) throw new Error("Google login cancelled");

  const hashParams = new URLSearchParams(responseUrl.split("#")[1]);
  const idToken = hashParams.get("id_token");

  if (!idToken) throw new Error("No ID token received from Google");

  const response = await fetchApi("/auth/google/token", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      id_token: idToken,
      client_platform: "web",
    }),
  });

  if (!response.ok) {
    throw noteRateLimit(
      "/auth/google/token",
      await apiErrorFromResponse(response, "Google login failed on server"),
    );
  }

  const data: LoginResponse = await response.json();
  await setStoredTokens(data.access_token, data.refresh_token);
  await setStoredUser(data.user);
  return data.user;
}

async function logout(): Promise<void> {
  try {
    await apiRequest("/auth/logout", { method: "POST" });
  } catch {
    // Ignore errors on logout
  }
  await clearStoredAuth();
}

/**
 * Révoque toutes les sessions actives de l'utilisateur SAUF celle associée
 * au JWT courant (la session courante reste valide).
 *
 * Backend : DELETE /api/auth/sessions (Sprint C Wave 1 Step 3, PR #533).
 * Retour : MessageResponse{success: true, message: "✅ N sessions révoquées"}.
 *
 * En cas de 401 / SESSION_EXPIRED → apiRequest clear l'auth et throw, le
 * caller doit gérer la déconnexion. Pour toute autre erreur (réseau, 5xx) →
 * throw l'erreur normalement, le composant UI affiche un toast.
 */
async function revokeAllOtherSessions(): Promise<{
  success: boolean;
  message: string;
}> {
  return apiRequest<{ success: boolean; message: string }>("/auth/sessions", {
    method: "DELETE",
  });
}

async function getCurrentUser(): Promise<User> {
  const user = await apiRequest<User>("/auth/me");
  await setStoredUser(user);
  return user;
}

// ── Plan API ──

async function fetchPlan(): Promise<PlanInfo> {
  const raw = await apiRequest<unknown>("/billing/my-plan?platform=extension");
  return normalizePlanInfo(raw, await getStoredUser());
}

// ── Video API ──

/** URL canonique de la vidéo (ID seul) ou erreur `invalid_url`. */
function requireApiVideoUrl(url: string): string {
  const videoUrl = toApiVideoUrl(url);
  if (!videoUrl) {
    throw new ApiError({
      status: 400,
      code: "invalid_url",
      message: "Invalid YouTube or TikTok URL",
    });
  }
  return videoUrl;
}

async function analyzeVideo(
  url: string,
  options: AnalyzeOptions = {},
): Promise<AnalyzeResponse> {
  return apiRequest<AnalyzeResponse>("/videos/analyze", {
    method: "POST",
    body: JSON.stringify({
      url: requireApiVideoUrl(url),
      mode: options.mode || "standard",
      lang: options.lang || "fr",
      category: options.category || "auto",
      model: options.model,
      force_refresh: options.force_refresh || false,
    }),
  });
}

/**
 * Mode découverte (sans compte) : POST /videos/analyze/guest, la route prévue
 * pour les visiteurs (vidéos < 5 min, 3 analyses / 24 h par IP, résultat non
 * sauvegardé). Le mode invité appelait /videos/analyze, qui exige un compte :
 * il ne pouvait jamais aboutir.
 */
async function analyzeVideoAsGuest(url: string): Promise<GuestAnalyzeResponse> {
  const endpoint = "/videos/analyze/guest";
  assertNotRateLimited(endpoint);
  const response = await fetchApi(endpoint, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url: requireApiVideoUrl(url) }),
  });
  if (!response.ok) {
    const error = await apiErrorFromResponse(response);
    if (error.status === 429 && error.retryAfter === undefined) {
      // 429 sans Retry-After = quota invité de 24 h épuisé, pas un
      // rate-limit court : on invite à créer un compte.
      throw new ApiError({
        status: 429,
        code: "guest_quota_exhausted",
        message: error.message,
      });
    }
    throw noteRateLimit(endpoint, error);
  }
  return parseJsonBody<GuestAnalyzeResponse>(response);
}

async function getTaskStatus(taskId: string): Promise<TaskStatus> {
  return apiRequest<TaskStatus>(`/videos/status/${taskId}`);
}

async function cancelTask(
  taskId: string,
): Promise<{ status: string; task_id: string }> {
  return apiRequest<{ status: string; task_id: string }>(
    `/videos/cancel/${taskId}`,
    {
      method: "POST",
    },
  );
}

async function getSummary(summaryId: number): Promise<Summary> {
  const summary = await apiRequest<Summary>(`/videos/summary/${summaryId}`);

  // Enrichir avec le score Tournesol (non-bloquant)
  if (summary.video_url && !summary.tournesol) {
    try {
      const videoIdMatch = summary.video_url.match(/[?&]v=([^&]+)/);
      const videoId = videoIdMatch?.[1];
      if (videoId) {
        const tournesolData = await apiRequest<{
          found: boolean;
          data?: {
            tournesol_score: number | null;
            n_comparisons: number;
            n_contributors: number;
            criteria_scores?: { criteria: string; score: number }[];
          };
        }>(`/tournesol/video/${videoId}`);
        if (tournesolData.found && tournesolData.data) {
          summary.tournesol = {
            found: true,
            tournesol_score: tournesolData.data.tournesol_score,
            n_comparisons: tournesolData.data.n_comparisons,
            n_contributors: tournesolData.data.n_contributors,
            criteria_scores: tournesolData.data.criteria_scores,
          };
        }
      }
    } catch {
      // Tournesol fetch failed — silently continue without score
    }
  }

  return summary;
}

// ── Share API ──

async function shareAnalysis(
  videoId: string,
): Promise<{ share_url: string; share_token: string }> {
  return apiRequest<{ share_url: string; share_token: string }>("/share", {
    method: "POST",
    body: JSON.stringify({ video_id: videoId }),
  });
}

// ── Quick Chat API ──

async function quickChat(
  url: string,
  lang: string = "fr",
): Promise<QuickChatResponse> {
  return apiRequest<QuickChatResponse>("/videos/quick-chat", {
    method: "POST",
    body: JSON.stringify({ url: requireApiVideoUrl(url), lang }),
  });
}

// ── Search API (Phase 4 extension — Semantic Search V1) ──
//
// Backend Phase 1 mergée prod via PR #292. L'extension consomme uniquement
// /search/global et /search/recent-queries (light tier — pas d'intra-analyse
// search ni de tooltip IA, qui sont réservés au web tier). Le sidepanel ne
// peut pas appeler fetch() directement (CSP MV3) → tout passe par
// `apiRequest` ici qui gère le refresh JWT 401.

async function searchGlobal(
  options: GlobalSearchOptions,
): Promise<GlobalSearchResponse> {
  // limit max 10 côté extension (vs 30 web/mobile) — espace contraint sidepanel.
  const body: Record<string, unknown> = {
    query: options.query,
    limit: options.limit ?? 10,
  };
  if (options.source_types && options.source_types.length > 0) {
    body.source_types = options.source_types;
  }
  return apiRequest<GlobalSearchResponse>("/search/global", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

async function getRecentQueries(): Promise<RecentQueriesResponse> {
  return apiRequest<RecentQueriesResponse>("/search/recent-queries");
}

// ── Chat API ──

async function askQuestion(
  summaryId: number,
  question: string,
  options: ChatOptions = {},
): Promise<ChatResponse> {
  return apiRequest<ChatResponse>("/chat/ask", {
    method: "POST",
    body: JSON.stringify({
      question,
      summary_id: summaryId,
      mode: options.mode || "standard",
      use_web_search: options.use_web_search || false,
    }),
  });
}

async function getChatHistory(summaryId: number): Promise<ChatMessage[]> {
  try {
    const result = await apiRequest<{ messages: ChatMessage[] }>(
      `/chat/${summaryId}/history`,
    );
    return result.messages || [];
  } catch {
    return [];
  }
}

/**
 * Clear chat history (unified text + voice — Task 9).
 *
 * Backend `DELETE /api/chat/history/{summary_id}` accepts `?include_voice=`
 * query param (default true). When `includeVoice=true`, the backend deletes
 * both text chat messages AND voice transcripts (+ digests) for that video.
 * The UI must warn the user before calling this — see ChatView confirm dialog.
 */
async function clearChatHistory(
  summaryId: number,
  options: { includeVoice?: boolean } = {},
): Promise<{ success: boolean; deleted: number }> {
  const includeVoice = options.includeVoice ?? true;
  return apiRequest<{ success: boolean; deleted: number }>(
    `/chat/history/${summaryId}?include_voice=${includeVoice}`,
    { method: "DELETE" },
  );
}

// ── Helpers ──

async function isAuthenticated(): Promise<boolean> {
  const { accessToken } = await getStoredTokens();
  return !!accessToken;
}

async function pollAnalysis(
  taskId: string,
  originTabId?: number,
): Promise<unknown> {
  const MAX_DURATION_MS = 30 * 60 * 1000;
  const startTime = Date.now();
  let pollInterval = 2000;

  while (Date.now() - startTime < MAX_DURATION_MS) {
    const status = await getTaskStatus(taskId);

    if (
      status.status === "completed" ||
      status.status === "failed" ||
      status.status === "cancelled"
    ) {
      return status;
    }

    // Send progress only to the originating tab (Bug #8 fix)
    if (originTabId !== undefined) {
      Browser.tabs
        .sendMessage(originTabId, {
          action: "ANALYSIS_PROGRESS",
          data: { taskId, progress: status.progress, message: status.message },
        })
        .catch(() => {});
    }

    const elapsed = Date.now() - startTime;
    if (elapsed > 5 * 60 * 1000) pollInterval = 8000;
    else if (elapsed > 2 * 60 * 1000) pollInterval = 5000;
    else if (elapsed > 30 * 1000) pollInterval = 3000;

    await new Promise((resolve) => setTimeout(resolve, pollInterval));
  }

  throw new Error("Analysis timeout — video may be too long");
}

// ── Voice (ElevenLabs) API ──

async function createVoiceSession(
  payload: Record<string, unknown>,
): Promise<unknown> {
  return apiRequest<unknown>("/voice/session", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

async function appendVoiceTranscript(
  payload: Record<string, unknown>,
): Promise<unknown> {
  return apiRequest<unknown>("/voice/transcripts/append", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

async function getVoicePreferences(): Promise<unknown> {
  return apiRequest<unknown>("/voice/preferences");
}

async function updateVoicePreferences(
  payload: Record<string, unknown>,
): Promise<unknown> {
  return apiRequest<unknown>("/voice/preferences", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

async function getVoiceCatalog(): Promise<unknown> {
  return apiRequest<unknown>("/voice/catalog");
}

// ── Side Panel — handler d'ouverture ──
//
// Le side panel API n'existe que sur Chrome (≥114) et certains forks
// chromium. On feature-detect avant de tenter quoi que ce soit pour
// rester compatible avec un éventuel build Firefox/Safari (no-op).
async function openVoicePanel(
  tabId: number | undefined,
  context: Record<string, unknown>,
): Promise<void> {
  type SidePanelOptions = {
    tabId?: number;
    path?: string;
    enabled?: boolean;
  };
  type SidePanelOpenOptions = { tabId?: number; windowId?: number };
  const sidePanel = (
    chrome as unknown as {
      sidePanel?: {
        setOptions?: (opts: SidePanelOptions) => Promise<void> | void;
        open?: (opts: SidePanelOpenOptions) => Promise<void> | void;
      };
    }
  ).sidePanel;
  if (!sidePanel || typeof sidePanel.open !== "function") {
    throw new Error("Side panel API not available in this browser");
  }
  // Persiste le contexte AVANT d'ouvrir : la page sidepanel le lit dès mount.
  // chrome.storage.session est cleared au redémarrage de Chrome (sécurité).
  const sessionStore = (
    chrome as unknown as {
      storage?: { session?: { set?: (data: unknown) => Promise<void> } };
    }
  ).storage?.session;
  if (sessionStore?.set) {
    await sessionStore.set({ voicePanelContext: context });
  }
  if (sidePanel.setOptions) {
    await sidePanel.setOptions({
      tabId,
      path: "sidepanel.html",
      enabled: true,
    });
  }
  await sidePanel.open({ tabId });
}

// ── Multi-tab audio ducking (Quick Voice Call N6) ──
/**
 * Diffuse un message DUCK_AUDIO ou RESTORE_AUDIO à TOUS les onglets
 * YouTube ouverts. Utilisé pendant les voice calls pour que le ducking
 * (volume vidéo à 10%) s'applique à tous les onglets, pas seulement
 * celui qui a déclenché l'appel.
 *
 * Si `senderTabId` est fourni, on l'inclut prioritairement (best-effort
 * — il est probablement déjà dans la query result de toute façon).
 */
async function broadcastVoiceAudioMessage(
  type: "DUCK_AUDIO" | "RESTORE_AUDIO",
  senderTabId?: number,
): Promise<void> {
  const targetIds = new Set<number>();
  try {
    const tabs = await Browser.tabs.query({
      url: ["https://www.youtube.com/*", "https://youtube.com/*"],
    });
    for (const t of tabs) {
      if (typeof t.id === "number") targetIds.add(t.id);
    }
  } catch {
    /* query failed (rare) — fallback sur le seul senderTabId */
  }
  if (senderTabId !== undefined) targetIds.add(senderTabId);

  await Promise.all(
    [...targetIds].map((tabId) =>
      Browser.tabs.sendMessage(tabId, { type }).catch(() => {
        /* tab may have closed */
      }),
    ),
  );
}

// ── Message Handler ──

/**
 * [B8] Mic permission via offscreen document.
 *
 * Bug Chrome MV3 connu : `getUserMedia` appelé depuis un sidepanel/popup
 * ne déclenche pas toujours le prompt natif Chrome (cf chromium issue
 * #41497129). La solution officielle est de faire l'appel depuis un
 * offscreen document (`reasons: ["USER_MEDIA"]`), où getUserMedia se
 * comporte comme dans une page web normale. Une fois le user a accepté,
 * Chrome cache la permission pour `chrome-extension://<id>` → tous les
 * appels suivants (notamment depuis le SDK ElevenLabs côté sidepanel)
 * réutilisent la permission sans re-prompt.
 */
const OFFSCREEN_MIC_PATH = "offscreen-mic.html";

interface MicOffscreenResponse {
  granted: boolean;
  errorName?: string;
  errorMessage?: string;
}

async function ensureMicOffscreenDocument(): Promise<void> {
  const offscreenApi = (
    chrome as unknown as {
      offscreen?: {
        createDocument?: (opts: {
          url: string;
          reasons: string[];
          justification: string;
        }) => Promise<void>;
      };
      runtime: {
        getContexts?: (opts: {
          contextTypes: string[];
          documentUrls?: string[];
        }) => Promise<unknown[]>;
        getURL: (path: string) => string;
      };
    }
  ).offscreen;
  if (!offscreenApi?.createDocument) {
    throw new Error("chrome.offscreen API unavailable (Chrome <116?)");
  }
  const url = chrome.runtime.getURL(OFFSCREEN_MIC_PATH);
  const getContexts = (
    chrome.runtime as unknown as {
      getContexts?: (opts: {
        contextTypes: string[];
        documentUrls?: string[];
      }) => Promise<unknown[]>;
    }
  ).getContexts;
  if (getContexts) {
    const existing = await getContexts({
      contextTypes: ["OFFSCREEN_DOCUMENT"],
      documentUrls: [url],
    });
    if (existing.length > 0) return;
  }
  try {
    await offscreenApi.createDocument({
      url: OFFSCREEN_MIC_PATH,
      reasons: ["USER_MEDIA"],
      justification: "Voice call requires microphone access for the AI agent",
    });
  } catch (err) {
    // Race : un autre call à createDocument vient de réussir avant nous.
    // Chrome throw "Only a single offscreen document may be created" → safe.
    const msg = (err as Error).message ?? "";
    if (!msg.includes("single offscreen")) throw err;
  }
}

async function requestMicViaOffscreen(): Promise<MicOffscreenResponse> {
  await ensureMicOffscreenDocument();
  // sendMessage round-trip vers le offscreen-mic.ts qui appelle getUserMedia.
  const response = (await chrome.runtime.sendMessage({
    target: "offscreen-mic",
    action: "REQUEST_MIC",
  })) as MicOffscreenResponse | undefined;
  return response ?? { granted: false, errorMessage: "no response" };
}

/**
 * Quick Voice Call dispatcher (Task 10) — handles `{ type: "OPEN_VOICE_CALL", … }`
 * messages emitted from the YouTube widget. Stores the video context in
 * `chrome.storage.session` (cleared on Chrome restart, secure for ephemeral
 * intents) then opens the side panel on the originating window.
 */
interface VoiceCallMessage {
  type: "OPEN_VOICE_CALL" | "VOICE_CALL_STARTED" | "VOICE_CALL_ENDED";
  videoId?: string;
  videoTitle?: string;
  /** [N3] Plan utilisateur au moment du clic — propagé à VoiceView. */
  plan?: "free" | "pro" | "expert";
}

/**
 * Visual analysis badge dispatcher — handles `{ type: "OPEN_SIDEPANEL_VISUAL", ... }`
 * et `{ type: "OPEN_BILLING_UPSELL", ... }` émis par le badge "👁️ Analyse visuelle"
 * injecté sur YouTube par `content/widget.ts` (renderVisualAnalysisBadge).
 *
 * - OPEN_SIDEPANEL_VISUAL : utilisateur Pro/Expert → ouvre le side panel pour
 *   afficher l'analyse visuelle. Le contexte est stocké dans
 *   `chrome.storage.session.visualPanelContext` (mêmes garanties que voicePanelContext).
 * - OPEN_BILLING_UPSELL   : utilisateur Free → ouvre la page pricing dans un
 *   nouvel onglet avec UTM tracking pour mesurer le funnel.
 */
interface VisualAnalysisMessage {
  type: "OPEN_SIDEPANEL_VISUAL" | "OPEN_BILLING_UPSELL";
  videoId?: string;
  feature?: string;
  plan?: "free" | "pro" | "expert";
}

/** [B8] Sidepanel → background : "demande-moi le micro via offscreen". */
interface MicPermissionMessage {
  action:
    | "REQUEST_MIC_PERMISSION"
    | "OPEN_MIC_PERMISSION_POPUP"
    | "MIC_PERMISSION_GRANTED"
    | "MIC_PERMISSION_DISMISSED";
}

/**
 * [B9] Open dedicated popup window for mic permission.
 *
 * Fallback fiable au offscreen document : Chrome ouvre une vraie fenêtre
 * popup (chrome.windows.create avec type:"popup") dans laquelle
 * getUserMedia se comporte comme dans un onglet web normal — le prompt
 * natif Chrome s'affiche garanti, sans le bug du sidepanel.
 *
 * Une fois la permission accordée, la popup envoie MIC_PERMISSION_GRANTED
 * → on relaie au sidepanel qui re-bootstrap.
 */
async function openMicPermissionPopup(): Promise<void> {
  const windowsApi = (
    chrome as unknown as {
      windows?: {
        create?: (opts: {
          url: string;
          type: "popup" | "normal";
          width?: number;
          height?: number;
          focused?: boolean;
        }) => Promise<unknown>;
      };
    }
  ).windows;
  if (!windowsApi?.create) return;
  await windowsApi.create({
    url: chrome.runtime.getURL("mic-permission.html"),
    type: "popup",
    width: 460,
    height: 360,
    focused: true,
  });
}

export async function handleMessage(
  message:
    | ExtensionMessage
    | VoiceCallMessage
    | VisualAnalysisMessage
    | MicPermissionMessage,
  sender?: chrome.runtime.MessageSender | number,
): Promise<MessageResponse> {
  // Backwards compat: accept either a full sender object (preferred) or a
  // bare tabId (legacy callers that don't propagate sender).
  const senderTabId =
    typeof sender === "number"
      ? sender
      : (sender as chrome.runtime.MessageSender | undefined)?.tab?.id;

  // [B8] Messages destinés au offscreen-mic : ignore côté background, le
  // listener offscreen y répond. Sans ce guard, handleExtensionMessage
  // tombe dans default avec action=undefined.
  if ((message as { target?: string })?.target === "offscreen-mic") {
    return { success: true };
  }

  // [B8] Sidepanel demande la permission micro via offscreen document.
  if ((message as MicPermissionMessage)?.action === "REQUEST_MIC_PERMISSION") {
    try {
      const result = await requestMicViaOffscreen();
      return {
        success: true,
        result,
      } as unknown as MessageResponse;
    } catch (e) {
      return {
        success: false,
        error: (e as Error).message ?? "offscreen mic failed",
      };
    }
  }

  // [B9] Sidepanel demande l'ouverture du popup window dédié (fallback fiable
  // si offscreen échoue ou ne déclenche pas le prompt natif).
  if (
    (message as MicPermissionMessage)?.action === "OPEN_MIC_PERMISSION_POPUP"
  ) {
    try {
      await openMicPermissionPopup();
      return { success: true };
    } catch (e) {
      return {
        success: false,
        error: (e as Error).message ?? "popup open failed",
      };
    }
  }

  // [B9] Popup window notifie que le user a autorisé le micro.
  // Relais broadcast → sidepanel listener re-bootstrap le call.
  if ((message as MicPermissionMessage)?.action === "MIC_PERMISSION_GRANTED") {
    chrome.runtime
      .sendMessage({ action: "MIC_PERMISSION_GRANTED_BROADCAST" })
      .catch(() => {
        /* sidepanel may be closed */
      });
    return { success: true };
  }

  // Fenêtre micro fermée sans autorisation : le side panel reçoit le même
  // message directement (sidepanel/micPermission.ts), rien à relayer.
  if (
    (message as MicPermissionMessage)?.action === "MIC_PERMISSION_DISMISSED"
  ) {
    return { success: true };
  }

  // ── Quick Voice Call dispatch (type-based messages) ──
  const typed = message as VoiceCallMessage;
  if (typed?.type === "OPEN_VOICE_CALL") {
    // Voix absente du build ou coupée côté API : aucun appel ne démarre, même
    // depuis un bouton resté affiché sur un onglet ouvert avant la coupure.
    if (!isVoiceEnabled(await getStoredUser())) {
      return { success: false, error: "voice_unavailable" };
    }
    const fullSender = sender as chrome.runtime.MessageSender | undefined;
    // Two valid sources for OPEN_VOICE_CALL:
    //   1. Content script in a YouTube tab → sender.tab.windowId is set
    //   2. The side panel itself (VoiceCallButton.tsx) → sender.tab is
    //      undefined; we fall back to chrome.windows.getCurrent() so the
    //      message is not dropped on the floor.
    let windowId = fullSender?.tab?.windowId;
    if (!windowId) {
      try {
        const windows = (
          chrome as unknown as {
            windows?: { getCurrent?: () => Promise<{ id?: number }> };
          }
        ).windows;
        const current = await windows?.getCurrent?.();
        windowId = current?.id;
      } catch {
        // Ignore — we still set pendingVoiceCall below so an already-open
        // side panel will pick it up via the storage.onChanged listener.
      }
    }
    const sessionStore = (
      chrome as unknown as {
        storage: { session?: { set?: (data: unknown) => Promise<void> } };
      }
    ).storage.session;
    const sidePanel = (
      chrome as unknown as {
        sidePanel?: {
          open?: (opts: { windowId: number }) => Promise<void>;
        };
      }
    ).sidePanel;
    // Always store the pending call first — the side panel may already be
    // open (storage.onChanged listener in App.tsx triggers VoiceView mount)
    // even when sidePanel.open() is unavailable or has no windowId target.
    if (sessionStore?.set) {
      await sessionStore.set({
        pendingVoiceCall: {
          videoId: typed.videoId,
          videoTitle: typed.videoTitle,
          plan: typed.plan, // [N3] PostHog voice_call_started property.
        },
      });
    }
    if (sidePanel?.open && windowId) {
      await sidePanel.open({ windowId });
    }
    return { success: true };
  }
  if (typed?.type === "VOICE_CALL_STARTED") {
    // [N6] Broadcast DUCK_AUDIO à TOUS les onglets YouTube ouverts (pas
    // seulement le sender). Sinon, si user a 2 onglets YT, l'onglet B
    // continue à cracher du son par-dessus l'agent. Best-effort par tab.
    await broadcastVoiceAudioMessage("DUCK_AUDIO", senderTabId);
    return { success: true };
  }
  if (typed?.type === "VOICE_CALL_ENDED") {
    // [N6] Idem au RESTORE — restore tous les volumes.
    await broadcastVoiceAudioMessage("RESTORE_AUDIO", senderTabId);
    return { success: true };
  }

  // ── Visual analysis badge dispatch (Phase 2) ──
  // Émis par renderVisualAnalysisBadge (extension/src/content/widget.ts).
  // Payload : { type, videoId?, feature: "visual_analysis", plan }.
  const visualMsg = message as VisualAnalysisMessage;
  if (visualMsg?.type === "OPEN_SIDEPANEL_VISUAL") {
    try {
      // Le content script connaît son tab (sender.tab.id). Si absent (cas
      // improbable côté badge), on fallback sur la fenêtre courante.
      const fullSender = sender as chrome.runtime.MessageSender | undefined;
      let tabId = fullSender?.tab?.id;
      if (typeof tabId !== "number") {
        tabId = senderTabId;
      }
      // Persiste le contexte AVANT d'ouvrir : la page sidepanel le lit dès
      // mount via chrome.storage.session (même pattern que voicePanelContext).
      const sessionStore = (
        chrome as unknown as {
          storage: { session?: { set?: (data: unknown) => Promise<void> } };
        }
      ).storage.session;
      if (sessionStore?.set) {
        await sessionStore.set({
          visualPanelContext: {
            videoId: visualMsg.videoId ?? null,
            feature: visualMsg.feature ?? "visual_analysis",
            plan: visualMsg.plan ?? null,
            source: "youtube_badge",
          },
        });
      }
      // openVoicePanel() est mal nommée (héritage Spec #4) mais c'est la
      // helper canonique : feature-detect + setOptions + open. On la
      // réutilise telle quelle pour rester cohérent.
      const sidePanel = (
        chrome as unknown as {
          sidePanel?: {
            setOptions?: (opts: {
              tabId?: number;
              path?: string;
              enabled?: boolean;
            }) => Promise<void> | void;
            open?: (opts: {
              tabId?: number;
              windowId?: number;
            }) => Promise<void> | void;
          };
        }
      ).sidePanel;
      if (!sidePanel || typeof sidePanel.open !== "function") {
        return {
          success: false,
          error: "Side panel API not available in this browser",
        };
      }
      if (sidePanel.setOptions) {
        await sidePanel.setOptions({
          tabId,
          path: "sidepanel.html",
          enabled: true,
        });
      }
      await sidePanel.open({ tabId });
      return { success: true };
    } catch (e) {
      return toErrorResponse(e);
    }
  }

  if (visualMsg?.type === "OPEN_BILLING_UPSELL") {
    try {
      // Funnel tracking : utm_source/medium/campaign + feature pour
      // attribuer les conversions au badge visual analysis (vs voice,
      // popup, hub, etc.).
      const params = new URLSearchParams({
        utm_source: "extension",
        utm_medium: "visual_badge",
        utm_campaign: "visual_analysis_upsell",
        feature: visualMsg.feature ?? "visual_analysis",
      });
      if (visualMsg.videoId) {
        params.set("video_id", visualMsg.videoId);
      }
      if (visualMsg.plan) {
        params.set("from_plan", visualMsg.plan);
      }
      // /upgrade directement : l'alias /pricing redirige sans la query
      // string, ce qui perdait les UTM du funnel.
      const pricingUrl = `${WEBAPP_URL}/upgrade?${params.toString()}`;
      await Browser.tabs.create({ url: pricingUrl });
      return { success: true };
    } catch (e) {
      return toErrorResponse(e);
    }
  }

  // Narrow vers le shape ExtensionMessage classique pour la suite du switch
  // (les `case` historiques utilisent `message.data`).
  return handleExtensionMessage(message as ExtensionMessage, sender);
}

/** Message émis par un content script du site web DeepSight ? */
function isFromWebApp(sender?: chrome.runtime.MessageSender | number): boolean {
  if (!sender || typeof sender === "number") return false;
  const source = sender.origin ?? sender.url ?? sender.tab?.url;
  if (!source) return false;
  try {
    return new URL(source).origin === new URL(WEBAPP_URL).origin;
  } catch {
    return false;
  }
}

async function handleExtensionMessage(
  message: ExtensionMessage,
  sender?: chrome.runtime.MessageSender | number,
): Promise<MessageResponse> {
  const senderTabId =
    typeof sender === "number"
      ? sender
      : (sender as chrome.runtime.MessageSender | undefined)?.tab?.id;
  switch (message.action) {
    case "CHECK_AUTH": {
      if (await isAuthenticated()) {
        try {
          return {
            authenticated: true,
            user: (await getStoredUser()) ?? undefined,
          };
        } catch {
          return { authenticated: false };
        }
      }
      return { authenticated: false };
    }

    case "GET_USER": {
      try {
        const user = await getCurrentUser();
        return { success: true, user };
      } catch (e) {
        return toErrorResponse(e);
      }
    }

    case "LOGIN": {
      const { email, password } = message.data as {
        email: string;
        password: string;
      };
      try {
        const user = await login(email, password);
        return { success: true, user };
      } catch (e) {
        return toErrorResponse(e);
      }
    }

    case "GOOGLE_LOGIN": {
      try {
        const user = await loginWithGoogle();
        return { success: true, user };
      } catch (e) {
        return toErrorResponse(e);
      }
    }

    // 2e étape de connexion d'un compte avec double authentification :
    // LOGIN / GOOGLE_LOGIN ont répondu errorCode "mfa_required" + mfa_token.
    case "VERIFY_2FA": {
      const { mfaToken, code } = message.data as {
        mfaToken: string;
        code: string;
      };
      try {
        const user = await verifyTwoFactor(mfaToken, code);
        return { success: true, user };
      } catch (e) {
        return toErrorResponse(e);
      }
    }

    case "GET_AUTH_PROVIDERS": {
      // L'écran de connexion masque le bouton Google si le serveur ne le
      // propose pas (même logique que le site, cf. Login.tsx).
      return {
        success: true,
        result: { google: await isGoogleAuthAvailable() },
      };
    }

    case "START_ANALYSIS": {
      const { url, options } = message.data as {
        url: string;
        options: AnalyzeOptions;
      };
      try {
        const { task_id } = await analyzeVideo(url, options);
        return { success: true, result: { task_id } };
      } catch (e) {
        return toErrorResponse(e);
      }
    }

    case "START_GUEST_ANALYSIS": {
      const { url } = message.data as { url: string };
      try {
        const result = await analyzeVideoAsGuest(url);
        return { success: true, result };
      } catch (e) {
        return toErrorResponse(e);
      }
    }

    case "ANALYZE_VIDEO": {
      const { url, options } = message.data as {
        url: string;
        options: AnalyzeOptions;
      };
      try {
        const { task_id } = await analyzeVideo(url, options);
        const result = (await pollAnalysis(task_id, senderTabId)) as {
          status: string;
          result?: { summary_id: number; video_title?: string };
        };

        if (result.status === "completed" && result.result?.summary_id) {
          const videoId = extractVideoId(url);
          if (videoId) {
            await addRecentAnalysis({
              videoId,
              summaryId: result.result.summary_id,
              title: result.result.video_title || "Unknown",
            });
          }
        }

        return { success: true, result };
      } catch (e) {
        return toErrorResponse(e);
      }
    }

    case "GET_TASK_STATUS": {
      const { taskId } = message.data as { taskId: string };
      try {
        const status = await getTaskStatus(taskId);
        return { success: true, status };
      } catch (e) {
        return toErrorResponse(e);
      }
    }

    case "CANCEL_ANALYSIS": {
      const { taskId } = message.data as { taskId: string };
      try {
        const result = await cancelTask(taskId);
        return { success: true, result };
      } catch (e) {
        return toErrorResponse(e);
      }
    }

    case "GET_SUMMARY": {
      const { summaryId } = message.data as { summaryId: number };
      try {
        const summary = await getSummary(summaryId);
        return { success: true, summary };
      } catch (e) {
        return toErrorResponse(e);
      }
    }

    case "ASK_QUESTION": {
      const { summaryId, question, options } = message.data as {
        summaryId: number;
        question: string;
        options?: ChatOptions;
      };
      try {
        const result = await askQuestion(summaryId, question, options);
        return { success: true, result };
      } catch (e) {
        return toErrorResponse(e);
      }
    }

    case "GET_CHAT_HISTORY": {
      const { summaryId } = message.data as { summaryId: number };
      try {
        const messages = await getChatHistory(summaryId);
        return { success: true, result: messages };
      } catch (e) {
        return toErrorResponse(e);
      }
    }

    case "CLEAR_CHAT_HISTORY": {
      const { summaryId, includeVoice } = message.data as {
        summaryId: number;
        includeVoice?: boolean;
      };
      try {
        const result = await clearChatHistory(summaryId, { includeVoice });
        return { success: true, result };
      } catch (e) {
        return toErrorResponse(e);
      }
    }

    case "GET_PLAN": {
      try {
        const plan = await fetchPlan();
        return { success: true, plan };
      } catch (e) {
        return toErrorResponse(e);
      }
    }

    case "SEARCH_GLOBAL": {
      const opts = (message.data ?? {}) as unknown as GlobalSearchOptions;
      try {
        const searchResults = await searchGlobal(opts);
        return { success: true, searchResults };
      } catch (e) {
        return toErrorResponse(e);
      }
    }

    case "GET_RECENT_QUERIES": {
      try {
        const result = await getRecentQueries();
        return { success: true, recentQueries: result.queries };
      } catch (e) {
        return toErrorResponse(e);
      }
    }

    case "GET_VOICE_BUTTON_STATE": {
      // Donne au content-script ce dont il a besoin pour décider quel
      // badge afficher sur le bouton 🎙️ Quick Voice Call.
      //
      // Si non authentifié → success:false → l'injector n'affiche rien.
      // [I4] : on tente fetchPlan() pour récupérer voice_quota.{trial_used,
      // monthly_minutes_used}. Best-effort : si l'appel échoue (réseau / 401),
      // on retombe sur des valeurs pessimistes (0 / false) plutôt que
      // bloquer l'injection. Backend reste SoT au POST /voice/session.
      if (!(await isAuthenticated())) {
        return { success: false };
      }
      const stored = await getStoredUser();
      if (!stored) {
        return { success: false };
      }
      const planId = stored.plan;
      const voicePlan: "free" | "pro" | "expert" =
        planId === "expert" || planId === "unlimited"
          ? "expert"
          : planId === "pro"
            ? "pro"
            : "free";
      let trialUsed = false;
      let monthlyMinutesUsed = 0;
      try {
        const plan = await fetchPlan();
        if (plan.voice_quota) {
          trialUsed = Boolean(plan.voice_quota.trial_used);
          monthlyMinutesUsed =
            Number(plan.voice_quota.monthly_minutes_used) || 0;
        }
      } catch {
        // Best-effort : on garde les défauts.
      }
      return {
        success: true,
        state: {
          plan: voicePlan,
          trialUsed,
          monthlyMinutesUsed,
          // Couche visuelle activée côté API : champ calculé du user
          // (login, refresh, /auth/me). Absent → API plus ancienne, badge
          // masqué.
          visualAnalysisAvailable: stored.visual_analysis_available === true,
          // Voix compilée et branchée côté API (user.voice_available).
          voiceAvailable: isVoiceEnabled(stored),
        },
      };
    }

    case "SHARE_ANALYSIS": {
      const { videoId } = message.data as { videoId: string };
      try {
        const result = await shareAnalysis(videoId);
        return { success: true, share_url: result.share_url };
      } catch (e) {
        return toErrorResponse(e);
      }
    }

    case "QUICK_CHAT": {
      const { url, lang } = message.data as { url: string; lang?: string };
      try {
        const result = await quickChat(url, lang || "fr");
        return { success: true, result };
      } catch (e) {
        return toErrorResponse(e);
      }
    }

    case "LOGOUT": {
      await logout();
      return { success: true };
    }

    case "REVOKE_ALL_OTHER_SESSIONS": {
      try {
        const result = await revokeAllOtherSessions();
        return { success: true, result };
      } catch (e) {
        return toErrorResponse(e);
      }
    }

    case "OPEN_VOICE_PANEL": {
      const { summaryId, videoId, videoTitle, platform } =
        (message.data as {
          summaryId?: number | null;
          videoId?: string | null;
          videoTitle?: string | null;
          platform?: string | null;
        }) ?? {};
      try {
        await openVoicePanel(senderTabId, {
          summaryId: summaryId ?? null,
          videoId: videoId ?? null,
          videoTitle: videoTitle ?? null,
          platform: platform ?? null,
        });
        return { success: true };
      } catch (e) {
        return toErrorResponse(e);
      }
    }

    case "VOICE_CREATE_SESSION": {
      const payload = (message.data as Record<string, unknown>) ?? {};
      try {
        const result = await createVoiceSession(payload);
        return { success: true, result };
      } catch (e) {
        return toErrorResponse(e);
      }
    }

    case "VOICE_APPEND_TRANSCRIPT": {
      const payload = (message.data as Record<string, unknown>) ?? {};
      try {
        const result = await appendVoiceTranscript(payload);
        return { success: true, result };
      } catch (e) {
        return toErrorResponse(e);
      }
    }

    case "VOICE_GET_PREFERENCES": {
      try {
        const result = await getVoicePreferences();
        return { success: true, result };
      } catch (e) {
        return toErrorResponse(e);
      }
    }

    case "VOICE_UPDATE_PREFERENCES": {
      const payload = (message.data as Record<string, unknown>) ?? {};
      try {
        const result = await updateVoicePreferences(payload);
        return { success: true, result };
      } catch (e) {
        return toErrorResponse(e);
      }
    }

    case "VOICE_GET_CATALOG": {
      try {
        const result = await getVoiceCatalog();
        return { success: true, result };
      } catch (e) {
        return toErrorResponse(e);
      }
    }

    case "GET_AUTH_TOKEN": {
      // Side panel/content scripts ne peuvent pas lire les tokens directement
      // (storage.local n'est accessible qu'au SW pour des raisons de sécurité
      // de notre architecture). On expose le access_token courant pour les
      // cas où il faut l'attacher à une URL (ex: EventSource SSE qui ne peut
      // pas envoyer de header Authorization).
      try {
        const accessToken = await getFreshAccessToken();
        if (!accessToken) {
          return {
            success: false,
            error: LEGACY_ERROR_MESSAGES.AUTH_REQUIRED,
            errorCode: ERROR_CODES.AUTH_REQUIRED,
          };
        }
        return { success: true, result: { token: accessToken } };
      } catch (e) {
        return toErrorResponse(e);
      }
    }

    case "OPEN_POPUP": {
      Browser.action.setBadgeText({ text: "!" });
      Browser.action.setBadgeBackgroundColor({ color: "#6366f1" });
      return { success: true };
    }

    case "SYNC_AUTH_FROM_WEBSITE": {
      // Seul le content script injecté sur le site DeepSight peut pousser
      // des tokens (pas un autre onglet ni une page de l'extension).
      if (!isFromWebApp(sender)) {
        return { success: false, error: "Untrusted sender" };
      }
      const {
        accessToken,
        refreshToken: rt,
        user,
      } = message.data as {
        accessToken: string;
        refreshToken: string;
        user: Record<string, unknown>;
      };
      // Bug #9: validate before storing
      if (!accessToken || typeof accessToken !== "string") {
        return { success: false, error: "Invalid accessToken" };
      }
      if (
        !user ||
        typeof user.id === "undefined" ||
        typeof user.plan !== "string"
      ) {
        return { success: false, error: "Invalid user data" };
      }
      try {
        await setStoredTokens(accessToken, rt);
        await setStoredUser(user as never);
        Browser.action.setBadgeText({ text: "" });
        return { success: true };
      } catch (e) {
        return toErrorResponse(e);
      }
    }

    default:
      return { error: "Unknown action" };
  }
}

// ── Message Listener ──

Browser.runtime.onMessage.addListener(
  (
    message: unknown,
    sender: Runtime.MessageSender,
    sendResponse: (response: MessageResponse) => void,
  ) => {
    handleMessage(
      message as ExtensionMessage,
      sender as unknown as chrome.runtime.MessageSender,
    )
      .then(sendResponse)
      .catch((e) => sendResponse({ error: (e as Error).message }));
    return true;
  },
);

// ── Lifecycle Events ──

Browser.runtime.onInstalled.addListener(
  async (details: Runtime.OnInstalledDetailsType) => {
    try {
      const crashes = await drainCrashes();
      await reportCrashes(crashes);
    } catch {
      /* never block install on telemetry */
    }
    if (details.reason === "install") {
      // Page d'onboarding dédiée du site (frontend /extension-welcome).
      Browser.tabs.create({ url: EXTENSION_WELCOME_URL });
      Browser.storage.local.set({ showYouTubeRecommendation: true });
    }
  },
);

Browser.runtime.onStartup.addListener(async () => {
  try {
    const crashes = await drainCrashes();
    await reportCrashes(crashes);
  } catch {
    /* swallow */
  }
  if (await isAuthenticated()) {
    await tryRefreshToken();
  }
});

// ── Side Panel — ouverture via clic toolbar (fallback) ──
//
// Avec `default_popup` configuré, `chrome.action.onClicked` ne se
// déclenche pas (le popup s'ouvre à la place). Ce handler couvre
// le cas où l'utilisateur configure setPanelBehavior pour l'icône
// toolbar, ou les builds futurs sans popup.
try {
  const action = (
    chrome as unknown as {
      action?: {
        onClicked?: {
          addListener: (cb: (tab: { id?: number }) => void) => void;
        };
      };
    }
  ).action;
  if (action?.onClicked?.addListener) {
    action.onClicked.addListener((tab: { id?: number }) => {
      void openVoicePanel(tab.id, {
        summaryId: null,
        videoId: null,
        videoTitle: null,
        platform: null,
      }).catch(() => {
        /* swallow — pas bloquant si side panel API absent */
      });
    });
  }
} catch {
  /* safari/firefox — no-op */
}

// ── Alarms ──

Browser.alarms.create("keepAlive", { periodInMinutes: 0.5 });
// Refresh toutes les 30 min : l'access token (60 min) reste valide tant que
// le navigateur tourne ; apiRequest rafraîchit aussi à moins d'1 min de l'exp.
Browser.alarms.create("refreshToken", { periodInMinutes: 30 });

Browser.alarms.onAlarm.addListener(async (alarm: Alarms.Alarm) => {
  if (alarm.name === "refreshToken" && (await isAuthenticated())) {
    await tryRefreshToken();
  }
});

// ── Badge Updates ──

Browser.storage.onChanged.addListener(
  (changes: Record<string, Storage.StorageChange>, areaName: string) => {
    if (areaName === "local" && changes.accessToken) {
      if (changes.accessToken.newValue) {
        Browser.action.setBadgeText({ text: "" });
      } else {
        Browser.action.setBadgeText({ text: "!" });
        Browser.action.setBadgeBackgroundColor({ color: "#ef4444" });
      }
    }
  },
);
