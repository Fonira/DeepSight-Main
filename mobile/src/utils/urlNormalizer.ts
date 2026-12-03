/**
 * urlNormalizer — Client-side video URL normalization (mobile / Expo RN).
 *
 * Mirrors backend/src/utils/tiktok_url.py + voice/url_validator.py::normalize_url
 * (kept in sync intentionally — this project duplicates instead of sharing a
 * workspace package).
 *
 * Accepts ANY format a YouTube/TikTok share sheet or a copy-paste produces:
 *   - https URLs (web, m.*, music.*, youtu.be, /shorts/, /live/, /embed/,
 *     vm./vt.tiktok.com, tiktok.com/t/, /@user/video/, /@user/photo/)
 *   - mobile native schemes  (vnd.youtube://, youtube://, tiktok://, snssdk*)
 *   - Android intent links   (intent://...#Intent;...;end)
 *
 * The host is checked (allowlist), never searched for as a substring, and the
 * returned canonicalUrl carries no query string: share links add tracking ids
 * (YouTube `si`, TikTok `_t`, `_r`, `u_code`, `share_app_id`…) that can point
 * back to the person who shared. They never leave the device.
 *
 * Returns null when the input doesn't match a known YouTube/TikTok video.
 */

export type NormalizedVideoUrl = {
  platform: "youtube" | "tiktok" | "instagram" | "facebook";
  canonicalUrl: string;
  videoId: string;
  /**
   * Short / share link (vm./vt.tiktok.com, /t/, fb.watch, /share/…): the
   * backend (or Supadata for Instagram/Facebook) resolves it.
   */
  isShortLink?: boolean;
};

// ── mobile/intent rewrite regexes ──────────────────────────────────
const YT_SCHEME_RE =
  /^(?:vnd\.youtube|youtube):\/\/(?:watch\?v=|.*[?&]v=)([a-zA-Z0-9_-]{11})/i;
const YT_SCHEME_BARE_RE = /^(?:vnd\.youtube|youtube):([a-zA-Z0-9_-]{11})$/i;
const INTENT_RE = /^intent:\/\/(.+?)#Intent;/i;
const TIKTOK_SNSSDK_RE = /^snssdk\d+:\/\/aweme\/detail\/(\d+)/i;
const TIKTOK_SCHEME_VIDEO_RE = /^tiktok:\/\/[^/]*\/?(?:.*?\/)?video\/(\d+)/i;
const TIKTOK_SCHEME_AWEME_RE = /^tiktok:\/\/aweme\/detail\/(\d+)/i;

// ── strict URL split (no URL global: RN's polyfill lacks some getters) ──
// scheme, host (no userinfo: "@" stops the host), optional port, path, query.
const URL_PARTS_RE =
  /^(https?):\/\/([^/?#:@\s]+)(?::(\d{1,5}))?(\/[^?#\s]*)?(\?[^#\s]*)?(#\S*)?$/i;

const YOUTUBE_HOSTS = new Set([
  "youtube.com",
  "www.youtube.com",
  "m.youtube.com",
  "music.youtube.com",
  "youtu.be",
  "www.youtu.be",
]);
const TIKTOK_HOSTS = new Set([
  "tiktok.com",
  "www.tiktok.com",
  "m.tiktok.com",
  "vm.tiktok.com",
  "vt.tiktok.com",
]);
const TIKTOK_SHORT_HOSTS = new Set(["vm.tiktok.com", "vt.tiktok.com"]);
// Instagram / Facebook : mêmes règles que backend/src/utils/social_url.py.
const INSTAGRAM_HOSTS = new Set([
  "instagram.com",
  "www.instagram.com",
  "m.instagram.com",
]);
const FACEBOOK_HOSTS = new Set([
  "facebook.com",
  "www.facebook.com",
  "m.facebook.com",
  "web.facebook.com",
  "mbasic.facebook.com",
]);
const FB_WATCH_HOSTS = new Set(["fb.watch", "www.fb.watch"]);

const YT_ID = "[A-Za-z0-9_-]{11}";
const YT_PATH_ID_RE = new RegExp(`^/(shorts|embed|v|live)/(${YT_ID})(?:/|$)`);
const YT_SHORT_HOST_PATH_RE = new RegExp(`^/(${YT_ID})(?:/|$)`);
const YT_QUERY_V_RE = new RegExp(`[?&]v=(${YT_ID})(?:&|$)`);

const TT_LONG_PATH_RE = /^\/@([\w.-]{1,64})\/(video|photo)\/(\d{6,25})\/?$/;
const TT_ID_PATH_RE =
  /^\/(?:video|v|embed|embed\/v2|player\/v1)\/(\d{6,25})(?:\.html)?\/?$/;
const TT_T_PATH_RE = /^\/t\/([A-Za-z0-9]{4,24})\/?$/;
const TT_SHORT_PATH_RE = /^\/([A-Za-z0-9]{4,24})\/?$/;

const IG_CODE = "([A-Za-z0-9_-]{5,64})";
// /reel/<code>, /reels/<code>, /p/<code>, /tv/<code>, aussi précédés d'un pseudo.
const IG_POST_RE = new RegExp(
  `^/(?:[A-Za-z0-9._]{1,30}/)?(reels?|p|tv)/${IG_CODE}/?$`,
);
// Liens de partage : /share/reel/<code>, /share/p/<code>, /share/<code>
const IG_SHARE_RE = new RegExp(`^/share/(?:(?:reel|p)/)?${IG_CODE}/?$`);
const FB_ID = "(\\d{5,25})";
const FB_REEL_RE = new RegExp(`^/reel/${FB_ID}/?$`);
// /<page>/videos/<id> ou /<page>/videos/<titre>/<id>
const FB_PAGE_VIDEO_RE = new RegExp(
  `^/([A-Za-z0-9.\\-_]{1,80})/videos/(?:[^/]{1,200}/)?${FB_ID}/?$`,
);
const FB_SHARE_RE = /^\/share\/(r|v)\/([A-Za-z0-9_-]{4,40})\/?$/;
const FB_WATCH_SHORT_RE = /^\/([A-Za-z0-9_-]{4,40})\/?$/;
const FB_QUERY_V_RE = /[?&]v=(\d{5,25})(?:&|$)/;

const MAX_URL_LENGTH = 2048;

/**
 * Normalize a raw URL/scheme/intent string into a canonical HTTPS URL.
 * Pass-through for unknown patterns (returns the trimmed input).
 */
export function normalizeUrl(raw: string): string {
  if (!raw) return raw;
  const url = raw.trim();
  if (!url) return url;

  let m = url.match(YT_SCHEME_RE);
  if (m) return `https://www.youtube.com/watch?v=${m[1]}`;
  m = url.match(YT_SCHEME_BARE_RE);
  if (m) return `https://www.youtube.com/watch?v=${m[1]}`;

  m = url.match(TIKTOK_SNSSDK_RE);
  if (m) return `https://www.tiktok.com/@_/video/${m[1]}`;
  m = url.match(TIKTOK_SCHEME_AWEME_RE);
  if (m) return `https://www.tiktok.com/@_/video/${m[1]}`;
  m = url.match(TIKTOK_SCHEME_VIDEO_RE);
  if (m) return `https://www.tiktok.com/@_/video/${m[1]}`;

  m = url.match(INTENT_RE);
  if (m) {
    const body = m[1];
    if (body.includes("://")) return normalizeUrl(body);
    return `https://${body}`;
  }

  return url;
}

function parseYouTube(
  host: string,
  path: string,
  query: string,
): NormalizedVideoUrl | null {
  if (host === "youtu.be" || host === "www.youtu.be") {
    const m = path.match(YT_SHORT_HOST_PATH_RE);
    return m
      ? {
          platform: "youtube",
          videoId: m[1],
          canonicalUrl: `https://www.youtube.com/watch?v=${m[1]}`,
        }
      : null;
  }
  const pathMatch = path.match(YT_PATH_ID_RE);
  if (pathMatch) {
    const [, kind, id] = pathMatch;
    return {
      platform: "youtube",
      videoId: id,
      // Shorts stay Shorts: the backend picks its short-video pipeline from it.
      canonicalUrl:
        kind === "shorts"
          ? `https://www.youtube.com/shorts/${id}`
          : `https://www.youtube.com/watch?v=${id}`,
    };
  }
  if (path === "/watch" || path === "/watch/") {
    const m = query.match(YT_QUERY_V_RE);
    if (m) {
      return {
        platform: "youtube",
        videoId: m[1],
        canonicalUrl: `https://www.youtube.com/watch?v=${m[1]}`,
      };
    }
  }
  return null;
}

function parseTikTok(host: string, path: string): NormalizedVideoUrl | null {
  if (TIKTOK_SHORT_HOSTS.has(host)) {
    const m = path.match(TT_SHORT_PATH_RE);
    return m
      ? {
          platform: "tiktok",
          videoId: m[1],
          canonicalUrl: `https://${host}/${m[1]}/`,
          isShortLink: true,
        }
      : null;
  }
  let m = path.match(TT_T_PATH_RE);
  if (m) {
    return {
      platform: "tiktok",
      videoId: m[1],
      canonicalUrl: `https://www.tiktok.com/t/${m[1]}/`,
      isShortLink: true,
    };
  }
  m = path.match(TT_LONG_PATH_RE);
  if (m) {
    const [, username, kind, id] = m;
    return {
      platform: "tiktok",
      videoId: id,
      canonicalUrl: `https://www.tiktok.com/@${username}/${kind}/${id}`,
    };
  }
  m = path.match(TT_ID_PATH_RE);
  if (m) {
    return {
      platform: "tiktok",
      videoId: m[1],
      canonicalUrl: `https://${host}${path.replace(/\/+$/, "")}`,
    };
  }
  return null;
}

function parseInstagram(path: string): NormalizedVideoUrl | null {
  let m = path.match(IG_SHARE_RE);
  if (m) {
    return {
      platform: "instagram",
      videoId: `igs_${m[1]}`,
      canonicalUrl: `https://www.instagram.com${path.replace(/\/+$/, "")}/`,
      isShortLink: true,
    };
  }
  m = path.match(IG_POST_RE);
  if (m) {
    const kind = m[1] === "reels" ? "reel" : m[1];
    return {
      platform: "instagram",
      videoId: `ig_${m[2]}`,
      canonicalUrl: `https://www.instagram.com/${kind}/${m[2]}/`,
    };
  }
  return null;
}

function parseFacebook(path: string, query: string): NormalizedVideoUrl | null {
  const trimmed = path.replace(/\/+$/, "");
  if (trimmed === "/watch" || trimmed === "/video.php") {
    const m = query.match(FB_QUERY_V_RE);
    return m
      ? {
          platform: "facebook",
          videoId: `fb_${m[1]}`,
          canonicalUrl: `https://www.facebook.com/watch/?v=${m[1]}`,
        }
      : null;
  }
  let m = path.match(FB_REEL_RE);
  if (m) {
    return {
      platform: "facebook",
      videoId: `fb_${m[1]}`,
      canonicalUrl: `https://www.facebook.com/reel/${m[1]}`,
    };
  }
  m = path.match(FB_PAGE_VIDEO_RE);
  if (m) {
    return {
      platform: "facebook",
      videoId: `fb_${m[2]}`,
      canonicalUrl: `https://www.facebook.com/${m[1]}/videos/${m[2]}`,
    };
  }
  m = path.match(FB_SHARE_RE);
  if (m) {
    return {
      platform: "facebook",
      videoId: `fbs_${m[2]}`,
      canonicalUrl: `https://www.facebook.com/share/${m[1]}/${m[2]}/`,
      isShortLink: true,
    };
  }
  return null;
}

/**
 * Detect (platform, canonicalUrl, videoId) from any user-pasted string.
 * Returns null if the input isn't a recognized YouTube, TikTok, Instagram or
 * Facebook video.
 */
export function normalizeVideoUrl(raw: string): NormalizedVideoUrl | null {
  if (!raw) return null;
  let url = normalizeUrl(raw);
  if (!url || url.length > MAX_URL_LENGTH) return null;
  // Copy-paste without a scheme: "youtu.be/ID", "vm.tiktok.com/ZM…/".
  if (!/^[a-z][a-z0-9+.-]*:/i.test(url)) url = `https://${url}`;

  const parts = url.match(URL_PARTS_RE);
  if (!parts) return null;
  const [, , rawHost, port, rawPath, rawQuery] = parts;
  if (port && port !== "443" && port !== "80") return null;
  const host = rawHost.toLowerCase().replace(/\.$/, "");
  const path = rawPath || "/";
  const query = rawQuery || "";

  if (YOUTUBE_HOSTS.has(host)) return parseYouTube(host, path, query);
  if (TIKTOK_HOSTS.has(host)) return parseTikTok(host, path);
  if (INSTAGRAM_HOSTS.has(host)) return parseInstagram(path);
  if (FACEBOOK_HOSTS.has(host)) return parseFacebook(path, query);
  if (FB_WATCH_HOSTS.has(host)) {
    const m = path.match(FB_WATCH_SHORT_RE);
    return m
      ? {
          platform: "facebook",
          videoId: `fbs_${m[1]}`,
          canonicalUrl: `https://fb.watch/${m[1]}/`,
          isShortLink: true,
        }
      : null;
  }
  return null;
}

// Candidate links inside a shared text ("Regarde ! https://vm.tiktok.com/… #fyp").
const EMBEDDED_LINK_RE =
  /(?:https?:\/\/|vnd\.youtube:|youtube:\/\/|tiktok:\/\/|snssdk\d+:\/\/|intent:\/\/)[^\s<>"'{}|\\^`[\]]+/gi;
const TRAILING_PUNCTUATION_RE = /[.,;:!?)\]}»”’'"]+$/;

/**
 * First YouTube/TikTok/Instagram/Facebook video found in a share payload (URL
 * or free text), already canonical and stripped of tracking parameters.
 */
export function extractSharedVideoUrl(
  text: string | null | undefined,
): NormalizedVideoUrl | null {
  if (!text) return null;
  const trimmed = text.trim();
  if (!trimmed) return null;

  const direct = normalizeVideoUrl(trimmed);
  if (direct) return direct;

  const candidates = trimmed.match(EMBEDDED_LINK_RE) ?? [];
  for (const candidate of candidates) {
    const found =
      normalizeVideoUrl(candidate) ??
      normalizeVideoUrl(candidate.replace(TRAILING_PUNCTUATION_RE, ""));
    if (found) return found;
  }
  return null;
}
