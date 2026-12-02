"""
╔════════════════════════════════════════════════════════════════════════════════════╗
║  🎵 TIKTOK v3.0 — Supadata prioritaire + multi-fallback STT                       ║
║                                                                                    ║
║  Pipeline multi-phase:                                                             ║
║  Phase 0.5: Supadata API (PRIORITAIRE — texte natif ou STT côté serveur)          ║
║  Phase 1: yt-dlp standard → Groq Whisper                                          ║
║  Phase 2: yt-dlp avec headers alternatifs → Groq Whisper                          ║
║  Phase 3: yt-dlp avec retry exponentiel → Groq Whisper                            ║
║                                                                                    ║
║  + Supadata metadata en priorité + Circuit breaker + exponential backoff          ║
╚════════════════════════════════════════════════════════════════════════════════════╝
"""

import re
import asyncio
import subprocess
import json
import time
import logging
import httpx
from typing import Optional, Dict, Any, Tuple
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from urllib.parse import urljoin

from transcripts.audio_utils import (
    download_audio_ytdlp,
    transcribe_audio_groq,
    transcribe_audio_voxtral,
    compress_audio,
    executor as audio_executor,
    _yt_dlp_extra_args,
)
from core.config import get_supadata_key, get_mistral_key, is_public_data_only
from core.http_client import get_proxied_client, record_proxied_response, smart_request
from transcripts.supadata_metadata import supadata_media_duration, supadata_thumbnail_url
from transcripts.supadata_transcript import SupadataMode, fetch_supadata_transcript
from transcripts.voxtral_stt import VOXTRAL_METHOD, transcribe_without_captions, voxtral_stt_enabled
from utils.tiktok_url import TikTokUrl, parse_tiktok_url

logger = logging.getLogger(__name__)

# 💾 Redis Cache L1 (kept for backward-compatibility imports)
try:
    from core.cache import cache_service, make_cache_key

    CACHE_AVAILABLE = True
except ImportError:
    CACHE_AVAILABLE = False
    logger.warning("[TIKTOK] Redis cache not available")

# 💾 DB Cache L2 (persistent, cross-user) — kept for legacy / direct use
try:
    from transcripts.cache_db import get_cached_transcript, save_transcript_to_cache

    DB_CACHE_AVAILABLE = True
except ImportError:
    DB_CACHE_AVAILABLE = False
    logger.warning("[TIKTOK] DB cache not available")

# 💾 Unified L1 (Redis) + L2 (DB) transcript cache orchestrator
try:
    from transcripts.cache import transcript_cache

    TRANSCRIPT_CACHE_AVAILABLE = True
except ImportError:
    TRANSCRIPT_CACHE_AVAILABLE = False
    transcript_cache = None
    logger.warning("[TIKTOK] Unified transcript cache not available")

# ═══════════════════════════════════════════════════════════════════════════════
# 📊 CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

# Durée max TikTok supportée (10 minutes — au-delà c'est rare)
TIKTOK_MAX_DURATION = 600

# Headers alternatifs pour contourner les restrictions TikTok
ALT_HEADERS = [
    {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": "https://www.tiktok.com/",
    },
    {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15",
        "Accept-Language": "fr-FR,fr;q=0.9",
        "Referer": "https://www.tiktok.com/",
    },
]

# Retry config
MAX_RETRIES = 3
BASE_BACKOFF_SEC = 2.0

# ═══════════════════════════════════════════════════════════════════════════════
# 🔌 CIRCUIT BREAKER (évite de spammer TikTok si le service est down)
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass
class CircuitBreaker:
    """Simple circuit breaker pour les requêtes TikTok."""

    failure_count: int = 0
    last_failure_time: float = 0.0
    threshold: int = 5  # Nombre d'échecs avant ouverture
    reset_timeout: float = 300  # 5 min avant de réessayer

    def record_failure(self) -> None:
        self.failure_count += 1
        self.last_failure_time = time.time()
        logger.warning(f"[TIKTOK] Circuit breaker: failure #{self.failure_count}")

    def record_success(self) -> None:
        self.failure_count = 0
        self.last_failure_time = 0.0

    def is_open(self) -> bool:
        if self.failure_count < self.threshold:
            return False
        elapsed = time.time() - self.last_failure_time
        if elapsed > self.reset_timeout:
            # Half-open: on laisse passer pour tester
            logger.info("[TIKTOK] Circuit breaker: half-open, allowing retry")
            return False
        logger.warning(
            f"[TIKTOK] Circuit breaker OPEN ({self.failure_count} failures, retry in {int(self.reset_timeout - elapsed)}s)"
        )
        return True


_circuit_breaker = CircuitBreaker()

# ═══════════════════════════════════════════════════════════════════════════════
# 🔍 DÉTECTION & EXTRACTION D'URL
# ═══════════════════════════════════════════════════════════════════════════════
#
# Validation par nom d'hôte (utils.tiktok_url) : une URL ne passe pour TikTok
# que si son hôte est tiktok.com, www., m., vm. ou vt.tiktok.com. Les anciennes
# regex acceptaient « tiktok.com/t/x » n'importe où dans la chaîne (SSRF).


def is_tiktok_url(url: str) -> bool:
    """Vérifie si une URL est une URL TikTok valide (hôte TikTok vérifié)."""
    return parse_tiktok_url(url) is not None


def extract_tiktok_video_id(url: str) -> Optional[str]:
    """
    Extrait l'ID vidéo TikTok d'une URL.
    Retourne l'ID numérique ou le code court pour les liens courts
    (vm.tiktok.com, vt.tiktok.com, tiktok.com/t/).
    """
    ref = parse_tiktok_url(url)
    return ref.video_id if ref else None


# ═══════════════════════════════════════════════════════════════════════════════
# 📺 MÉTADONNÉES VIDÉO
# ═══════════════════════════════════════════════════════════════════════════════


async def _enrich_info_via_oembed(info: Dict[str, Any], url: str) -> Dict[str, Any]:
    """
    Complète un dict d'info TikTok via l'API oEmbed publique si le titre est
    générique ou si la thumbnail est manquante. Mute toute exception.
    """
    needs_title = not info.get("title") or info.get("title") in ("TikTok Video", "TikTok", "")
    needs_thumbnail = not info.get("thumbnail_url")
    if not (needs_title or needs_thumbnail):
        return info
    try:
        oembed = await _get_info_via_oembed(url)
        if not oembed:
            return info
        if needs_title:
            oembed_title = oembed.get("title")
            if oembed_title and oembed_title not in ("TikTok Video", "TikTok", ""):
                info["title"] = oembed_title
                logger.info(f"[TIKTOK] Title enriched via oEmbed: {oembed_title[:50]}")
        if needs_thumbnail and oembed.get("thumbnail_url"):
            info["thumbnail_url"] = oembed["thumbnail_url"]
            logger.info("[TIKTOK] Thumbnail enriched via oEmbed")
    except Exception as e:
        logger.warning(f"[TIKTOK] oEmbed enrichment failed: {e}")
    return info


async def get_tiktok_video_info(url: str) -> Optional[Dict[str, Any]]:
    """
    Récupère les métadonnées d'une vidéo TikTok.
    🆕 v3.0: Supadata metadata en priorité, puis yt-dlp, puis oEmbed.
    🆕 v3.1: Enrichissement oEmbed systématique si title/thumbnail manquants
    après Supadata ou yt-dlp (oEmbed est public, pas de blocage IP).

    Retourne un dict compatible avec le format get_video_info() de youtube.py:
    {
        "video_id": str,
        "title": str,
        "channel": str,
        "thumbnail_url": str,
        "duration": int,
        "upload_date": str | None,
        "description": str,
        "platform": "tiktok",
    }
    """
    logger.info(f"[TIKTOK] Getting video info for: {url}")

    # ─── Supadata metadata (PRIORITAIRE) ─────────────────────────────────
    supadata_key = get_supadata_key()
    if supadata_key:
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    "https://api.supadata.ai/v1/metadata",
                    params={"url": url},
                    headers={"x-api-key": supadata_key},
                )
                if resp.status_code == 200:
                    data = resp.json()
                    vid = data.get("id", extract_tiktok_video_id(url) or "unknown")
                    # Format unifié Supadata : durée sous media.duration.
                    duration = int(supadata_media_duration(data) or 0)
                    # 📊 Support both new unified format (author/stats objects)
                    # and legacy flat format (likeCount, viewCount, etc.)
                    author = data.get("author", {})
                    stats = data.get("stats", {})
                    additional = data.get("additionalData", {})
                    # ⚠️ Supadata peut retourner channel comme dict {"name": "...", "id": "..."}
                    raw_channel = data.get("channel", data.get("author", "Unknown"))
                    if isinstance(raw_channel, dict):
                        channel_str = (
                            raw_channel.get("displayName")
                            or raw_channel.get("name")
                            or raw_channel.get("username")
                            or raw_channel.get("title")
                            or "Unknown"
                        )
                    elif isinstance(author, dict) and author.get("displayName"):
                        channel_str = author.get("displayName") or author.get("username") or "Unknown"
                    else:
                        channel_str = str(raw_channel) if raw_channel else "Unknown"

                    # 📸 Carousel detection: Supadata returns type: "carousel"
                    content_type = data.get("type", "video") or "video"
                    carousel_images = []
                    if content_type == "carousel":
                        media = data.get("media", {})
                        items = media.get("items", []) if isinstance(media, dict) else []
                        carousel_images = [item.get("url") for item in items if item.get("url")]
                        logger.info(f"[TIKTOK] 📸 Carousel detected: {len(carousel_images)} images")

                    # 🎵 Music info from additionalData
                    music_data = additional.get("music", {}) if isinstance(additional, dict) else {}

                    logger.info(
                        f"[TIKTOK] Supadata metadata OK: {data.get('title', '')[:50]} ({duration}s, type={content_type})"
                    )
                    info = {
                        "video_id": str(vid),
                        "title": (data.get("title", "") or "")[:500],
                        "channel": channel_str,
                        "thumbnail_url": supadata_thumbnail_url(data),
                        "duration": duration,
                        "upload_date": data.get("uploadDate") or data.get("createdAt"),
                        "description": (data.get("description", "") or "")[:2000],
                        "platform": "tiktok",
                        # Engagement: new stats object OR legacy flat fields
                        "like_count": stats.get("likes") or data.get("likeCount", 0),
                        "comment_count": stats.get("comments") or data.get("commentCount", 0),
                        "view_count": stats.get("views") or data.get("viewCount", 0),
                        "share_count": stats.get("shares") or data.get("shareCount", 0),
                        "tags": data.get("tags", []),
                        "categories": ["Social Media"],
                        # 📊 New metadata
                        "content_type": content_type,
                        "carousel_images": carousel_images,
                        "channel_id": (author.get("id") if isinstance(author, dict) else None) or data.get("channelId"),
                        "creator_verified": author.get("verified", False) if isinstance(author, dict) else False,
                        "music_title": music_data.get("title") if isinstance(music_data, dict) else None,
                        "music_author": music_data.get("author") if isinstance(music_data, dict) else None,
                    }
                    # Enrich via oEmbed if Supadata returned partial data
                    info = await _enrich_info_via_oembed(info, url)
                    if not info.get("title"):
                        info["title"] = "TikTok Video"
                    return info
                else:
                    logger.warning(f"[TIKTOK] Supadata metadata error {resp.status_code}")
        except Exception as e:
            logger.warning(f"[TIKTOK] Supadata metadata exception: {e}")

    # 🔒 PUBLIC_DATA_ONLY : yt-dlp = scraping ; repli sur oEmbed (endpoint public officiel).
    if is_public_data_only():
        return await _get_info_via_oembed(url)

    # ─── yt-dlp (fallback) ─────────────────────────────────────────────────
    # Circuit breaker check
    if _circuit_breaker.is_open():
        logger.error("[TIKTOK] Circuit breaker is open, skipping yt-dlp info")
        # Try oEmbed as last resort
        oembed_info = await _get_info_via_oembed(url)
        return oembed_info

    attempts = [
        {"headers": None, "label": "standard"},
        {"headers": ALT_HEADERS[0], "label": "alt-headers-chrome"},
        {"headers": ALT_HEADERS[1], "label": "alt-headers-safari"},
    ]

    for attempt in attempts:
        try:
            loop = asyncio.get_event_loop()
            headers = attempt["headers"]
            label = attempt["label"]

            def _get_info():
                cmd = [
                    "yt-dlp",
                    *_yt_dlp_extra_args(),
                    "--dump-json",
                    "--no-warnings",
                    "--skip-download",
                    "--no-playlist",
                ]
                if headers:
                    for key, value in headers.items():
                        cmd.extend(["--add-header", f"{key}: {value}"])
                cmd.append(url)
                result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
                if result.returncode == 0:
                    return json.loads(result.stdout)
                stderr = result.stderr[:200] if result.stderr else "no stderr"
                # Détecter les erreurs spécifiques
                if "private" in stderr.lower() or "removed" in stderr.lower():
                    logger.warning("[TIKTOK] Video is private or removed")
                    return {"_error": "private_or_removed"}
                if "geo" in stderr.lower() or "not available" in stderr.lower():
                    logger.warning("[TIKTOK] Video is geo-restricted")
                    return {"_error": "geo_restricted"}
                logger.warning(f"[TIKTOK] yt-dlp info failed ({label}): {stderr}")
                return None

            data = await asyncio.wait_for(loop.run_in_executor(audio_executor, _get_info), timeout=30)

            # Gestion des erreurs détectées
            if data and "_error" in data:
                _circuit_breaker.record_failure()
                return None

            if not data:
                continue  # Essayer le prochain set de headers

            video_id = str(data.get("id", extract_tiktok_video_id(url) or "unknown"))
            duration = data.get("duration", 0) or 0

            # Vérifier la durée
            if duration > TIKTOK_MAX_DURATION:
                logger.warning(f"[TIKTOK] Video too long: {duration}s (max {TIKTOK_MAX_DURATION}s)")
                return None

            info = {
                "video_id": video_id,
                "title": (data.get("title") or data.get("description") or "")[:500],
                "channel": data.get("uploader", data.get("creator", "Unknown")),
                "thumbnail_url": data.get("thumbnail", "") or "",
                "duration": duration,
                "upload_date": data.get("upload_date"),
                "description": (data.get("description", "") or "")[:2000],
                "platform": "tiktok",
                # Métadonnées TikTok supplémentaires
                "like_count": data.get("like_count", 0),
                "comment_count": data.get("comment_count", 0),
                "view_count": data.get("view_count", 0),
                "tags": data.get("tags", []),
                "categories": ["Social Media"],
            }

            # Enrich via oEmbed if yt-dlp returned partial data
            info = await _enrich_info_via_oembed(info, url)
            if not info.get("title"):
                info["title"] = "TikTok Video"

            logger.info(f'[TIKTOK] Info OK ({label}): "{info["title"][:50]}" by {info["channel"]} ({duration}s)')
            _circuit_breaker.record_success()
            return info

        except asyncio.TimeoutError:
            logger.warning(f"[TIKTOK] Info timeout ({attempt['label']})")
        except Exception as e:
            logger.error(f"[TIKTOK] Info error ({attempt['label']}): {e}")

    # ─── Phase 4 : Fallback oEmbed API (léger, pas de yt-dlp) ──────────
    logger.info(f"[TIKTOK] yt-dlp failed, trying oEmbed fallback for: {url}")
    oembed_info = await _get_info_via_oembed(url)
    if oembed_info:
        _circuit_breaker.record_success()
        return oembed_info

    _circuit_breaker.record_failure()
    return None


_REDIRECT_STATUSES = (301, 302, 303, 307, 308)
_MAX_SHORT_URL_HOPS = 4


async def _resolve_short_url(url: str) -> Optional[str]:
    """
    Résout un lien court TikTok (vm.tiktok.com, vt.tiktok.com, tiktok.com/t/)
    vers l'URL canonique de la vidéo, sans paramètres de suivi.

    Sécurité : les redirections sont suivies une par une et chaque saut doit
    rester sur un hôte TikTok (utils.tiktok_url). Une URL d'un autre hôte, ou
    un lien court qui redirige ailleurs, renvoie None sans autre requête.
    Une URL longue est renvoyée sous sa forme canonique, sans requête réseau.
    """
    ref = parse_tiktok_url(url)
    if ref is None:
        logger.warning("[TIKTOK] Refusing to resolve a URL outside TikTok hosts")
        return None
    if not ref.is_short:
        return ref.canonical_url

    current = ref.canonical_url
    for _ in range(_MAX_SHORT_URL_HOPS):
        try:
            resp = await smart_request(
                "HEAD",
                current,
                provider="tiktok_resolve_short",
                direct_timeout=10.0,
                follow_redirects=False,
            )
        except Exception as e:
            logger.warning(f"[TIKTOK] Short URL resolution failed: {type(e).__name__}")
            return None
        if resp.status_code not in _REDIRECT_STATUSES:
            logger.info(f"[TIKTOK] Short URL not redirected (HTTP {resp.status_code})")
            return None
        location = resp.headers.get("location")
        if not location:
            return None
        next_ref = parse_tiktok_url(urljoin(current, location))
        if next_ref is None:
            logger.warning("[TIKTOK] Short URL redirects outside TikTok video pages, stopping")
            return None
        if not next_ref.is_short and next_ref.username:
            logger.info(f"[TIKTOK] Resolved short URL -> video {next_ref.video_id}")
            return next_ref.canonical_url
        current = next_ref.canonical_url
    # Plus de sauts autorisés : on garde la meilleure forme obtenue si ce n'est
    # plus un lien court (ex. m.tiktok.com/v/<id>.html).
    last_ref = parse_tiktok_url(current)
    if last_ref is not None and not last_ref.is_short:
        return last_ref.canonical_url
    return None


async def resolve_tiktok_url(url: str) -> Optional[TikTokUrl]:
    """
    Valide une URL TikTok et résout les liens courts quand c'est possible.

    Retourne la forme canonique (sans query) : l'URL de la vidéo avec son ID
    numérique si la redirection a pu être suivie, sinon le lien court nettoyé
    (Supadata sait le résoudre de son côté). None si l'URL n'est pas TikTok.
    """
    ref = parse_tiktok_url(url)
    if ref is None:
        return None
    if not ref.is_short:
        return ref
    resolved = await _resolve_short_url(ref.canonical_url)
    resolved_ref = parse_tiktok_url(resolved) if resolved else None
    return resolved_ref or ref


async def _get_info_via_oembed(url: str) -> Optional[Dict[str, Any]]:
    """
    Fallback via l'API oEmbed publique de TikTok.
    https://www.tiktok.com/oembed?url=...

    Retourne moins de métadonnées que yt-dlp mais c'est fiable et léger.
    Pas besoin de yt-dlp, pas de blocage IP.
    """
    try:
        # 1. Résoudre les URLs courtes
        resolved_url = await _resolve_short_url(url)
        if not resolved_url:
            return None

        # 2. Extraire le video_id depuis l'URL résolue
        video_id = extract_tiktok_video_id(resolved_url) or extract_tiktok_video_id(url) or "unknown"

        # 3. Appeler l'API oEmbed officielle (URL encodée en paramètre)
        resp = await smart_request(
            "GET",
            "https://www.tiktok.com/oembed",
            provider="tiktok_oembed",
            direct_timeout=10.0,
            params={"url": resolved_url},
        )
        if resp.status_code != 200:
            logger.warning(f"[TIKTOK] oEmbed returned {resp.status_code}")
            return None

        data = resp.json()

        title = data.get("title", "TikTok Video")[:500]
        author = data.get("author_name", "Unknown")
        thumbnail = data.get("thumbnail_url", "")

        info = {
            "video_id": video_id,
            "title": title,
            "channel": author,
            "thumbnail_url": thumbnail,
            "duration": 0,  # oEmbed ne fournit pas la durée
            "upload_date": None,
            "description": title,
            "platform": "tiktok",
            "like_count": 0,
            "comment_count": 0,
            "view_count": 0,
            "tags": [],
            "categories": ["Social Media"],
        }

        logger.info(f'[TIKTOK] oEmbed OK: "{title[:50]}" by {author}')
        return info

    except Exception as e:
        logger.error(f"[TIKTOK] oEmbed fallback failed: {e}")
        return None


# ═══════════════════════════════════════════════════════════════════════════════
# 🥇 SUPADATA API — PRIORITAIRE (texte natif ou STT côté Supadata)
# ═══════════════════════════════════════════════════════════════════════════════


async def _get_transcript_supadata_tiktok(
    url: str,
    video_id: str,
    mode: SupadataMode = "auto",
) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """
    Récupère le transcript TikTok via l'API unifiée Supadata (GET /v1/transcript).

    `mode` : "auto" = sous-titres existants, sinon génération IA par Supadata ;
    "native" = sous-titres existants seulement (Voxtral prend la suite).
    Supadata renvoie `content` en liste de segments horodatés : l'ancien code
    appelait `.strip()` dessus, levait une exception et perdait la transcription.
    """
    logger.info(f"[TIKTOK] Supadata ({mode}): trying for {video_id}")
    result = await fetch_supadata_transcript(url, mode=mode)
    if result is None:
        return None, None, None
    simple, timestamped, lang = result
    logger.info(f"[TIKTOK] Supadata SUCCESS ({mode}): {len(simple)} chars, timestamps={'yes' if timestamped else 'no'}")
    return simple, timestamped or simple, lang


# ═══════════════════════════════════════════════════════════════════════════════
# 🎙️ TRANSCRIPTION COMPLÈTE
# ═══════════════════════════════════════════════════════════════════════════════


async def get_tiktok_transcript(
    url: str,
    video_id: Optional[str] = None,
    *,
    duration: int = 0,
    user_plan: Optional[str] = None,
) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """
    🆕 v2.1: Pipeline multi-fallback de transcription TikTok.
    + Cache Redis L1 + DB L2 persistent (cross-user).

    Phase 0: Cache check (Redis L1 → DB L2)
    Phase 0.5: Supadata (sous-titres existants)
    PUBLIC_DATA_ONLY : sans sous-titres → Voxtral sur l'audio, puis IA Supadata
    (transcripts.voxtral_stt) ; sinon :
    Phase 1: yt-dlp standard → Groq Whisper
    Phase 2: yt-dlp avec headers alternatifs → Groq Whisper
    Phase 3: Retry avec exponential backoff
    Phase 4: Fallback téléchargement direct

    Args:
        url: URL TikTok complète
        video_id: ID vidéo (optionnel, pour les logs)
        duration: durée connue en secondes (0 = inconnue), pour le plafond STT du plan
        user_plan: plan de l'utilisateur (plafond STT : 20 / 40 / 60 min)

    Returns:
        (full_text, timestamped_text, detected_language) ou (None, None, None)
    """
    vid = video_id or extract_tiktok_video_id(url) or "unknown"
    logger.info(f"[TIKTOK] Starting transcript extraction for {vid}")

    # Circuit breaker check
    if _circuit_breaker.is_open():
        logger.error(f"[TIKTOK] Circuit breaker open, skipping transcript for {vid}")
        return None, None, None

    # ─── Phase 0 : Unified cache check (L1 Redis + L2 DB) ─────────────────
    cache_video_id = f"tiktok_{vid}"
    if TRANSCRIPT_CACHE_AVAILABLE and transcript_cache is not None:
        try:
            payload = await transcript_cache.get(cache_video_id, platform="tiktok")
            if payload is not None and payload.get("simple"):
                logger.info(f"[TIKTOK] Transcript cache HIT for {vid}")
                return payload.get("simple"), payload.get("timestamped"), payload.get("lang")
            else:
                logger.info(f"[TIKTOK] Transcript cache MISS for {vid}")
        except Exception as e:
            logger.warning(f"[TIKTOK] Transcript cache error: {e}")

    # Helper to cache result after successful extraction
    async def _cache_result(result: Tuple, method: str):
        simple, timestamped, lang = result
        if not simple:
            return
        if TRANSCRIPT_CACHE_AVAILABLE and transcript_cache is not None:
            try:
                await transcript_cache.set(
                    video_id=cache_video_id,
                    simple=simple,
                    timestamped=timestamped,
                    lang=lang,
                    platform="tiktok",
                    extraction_method=method,
                )
                logger.info(f"[TIKTOK] Transcript cached (L1+L2) for {vid}")
            except Exception as e:
                logger.warning(f"[TIKTOK] Transcript cache save error for {vid}: {e}")

    # 🎙️ PUBLIC_DATA_ONLY + Voxtral : Supadata ne cherche que les sous-titres
    # existants (1 crédit) ; sans sous-titres, Voxtral transcrit l'audio au lieu
    # de la génération IA Supadata (2 crédits/min).
    no_caption_stt = is_public_data_only() and voxtral_stt_enabled()

    # ─── Phase 0.5 : Supadata API (PRIORITAIRE) ──────────────────────────
    logger.info(f"[TIKTOK] Phase 0.5: Supadata API (priority) for {vid}")
    try:
        supadata_result = await _get_transcript_supadata_tiktok(url, vid, mode="native" if no_caption_stt else "auto")
        if supadata_result[0]:
            _circuit_breaker.record_success()
            await _cache_result(supadata_result, "tiktok-supadata")
            return supadata_result
    except Exception as e:
        logger.warning(f"[TIKTOK] Supadata failed: {e}")

    # 🔒 PUBLIC_DATA_ONLY : les phases suivantes (yt-dlp, téléchargement direct via
    # des API tierces, OCR sur la vidéo téléchargée) sont du scraping.
    # Exception (01/12/2026) : sans sous-titres, l'audio seul est transcrit par
    # Voxtral, puis par l'IA Supadata en dernier recours (transcripts.voxtral_stt).
    if is_public_data_only():
        if no_caption_stt:
            stt = await transcribe_without_captions(
                platform="tiktok", video_id=vid, url=url, duration=duration, user_plan=user_plan
            )
            if stt is not None:
                _circuit_breaker.record_success()
                result = (stt.simple, stt.timestamped, stt.lang)
                await _cache_result(result, "tiktok-voxtral" if stt.method == VOXTRAL_METHOD else "tiktok-supadata-ai")
                return result
        logger.info(f"[TIKTOK] PUBLIC_DATA_ONLY: no transcript for {vid} (no captions, no audio transcription)")
        return None, None, None

    # ─── Phase 1 : yt-dlp standard ────────────────────────────────────────
    audio_data, audio_ext = await _download_with_retry(url, label="phase1-standard")

    if audio_data:
        result = await _transcribe_safely(audio_data, audio_ext, vid, "phase1")
        if result[0]:
            _circuit_breaker.record_success()
            await _cache_result(result, "tiktok-phase1-ytdlp")
            return result

    # ─── Phase 2 : yt-dlp avec headers alternatifs ────────────────────────
    for idx, headers in enumerate(ALT_HEADERS):
        logger.info(f"[TIKTOK] Phase 2: trying alt-headers #{idx + 1} for {vid}")
        audio_data, audio_ext = await _download_with_retry(
            url, label=f"phase2-alt{idx + 1}", extra_args=_headers_to_args(headers)
        )
        if audio_data:
            result = await _transcribe_safely(audio_data, audio_ext, vid, f"phase2-alt{idx + 1}")
            if result[0]:
                _circuit_breaker.record_success()
                await _cache_result(result, f"tiktok-phase2-alt{idx + 1}")
                return result

    # ─── Phase 3 : Retry avec exponential backoff ─────────────────────────
    for retry in range(MAX_RETRIES):
        backoff = BASE_BACKOFF_SEC * (2**retry)
        logger.info(f"[TIKTOK] Phase 3: retry #{retry + 1} after {backoff}s for {vid}")
        await asyncio.sleep(backoff)

        audio_data, audio_ext = await _download_with_retry(url, label=f"phase3-retry{retry + 1}")
        if audio_data:
            result = await _transcribe_safely(audio_data, audio_ext, vid, f"phase3-retry{retry + 1}")
            if result[0]:
                _circuit_breaker.record_success()
                await _cache_result(result, f"tiktok-phase3-retry{retry + 1}")
                return result

    # ─── Phase 4 : Fallback téléchargement direct (sans yt-dlp) ──────────
    logger.info(f"[TIKTOK] Phase 4: trying direct download fallbacks for {vid}")
    audio_data, audio_ext = await _download_audio_direct(url, vid)
    if audio_data:
        result = await _transcribe_safely(audio_data, audio_ext, vid, "phase4-direct")
        if result[0]:
            _circuit_breaker.record_success()
            await _cache_result(result, "tiktok-phase4-direct")
            return result

    # ─── Phase 5 : Visual OCR fallback (TikTok slides avec texte) ─────
    logger.info(f"[TIKTOK] Phase 5: Visual OCR fallback for {vid}")
    if get_mistral_key():
        try:
            from transcripts.visual_ocr import extract_text_from_video_frames

            # Télécharger la vidéo complète (pas juste l'audio)
            video_data = await _download_video_bytes(url, vid)
            if video_data:
                ocr_text, ocr_lang = await extract_text_from_video_frames(video_data, vid)
                if ocr_text:
                    logger.info(f"[TIKTOK] Visual OCR success for {vid}: {len(ocr_text)} chars")
                    _circuit_breaker.record_success()
                    result = (ocr_text, None, ocr_lang or "fr")
                    await _cache_result(result, "tiktok-phase5-visual-ocr")
                    return result
        except Exception as e:
            logger.warning(f"[TIKTOK] Visual OCR failed: {e}")

    _circuit_breaker.record_failure()
    logger.error(f"[TIKTOK] All phases (including visual OCR) failed for {vid}")
    return None, None, None


# ═══════════════════════════════════════════════════════════════════════════════
# 📥 TÉLÉCHARGEMENT AUDIO DIRECT (sans yt-dlp — Phase 4 fallback)
# ═══════════════════════════════════════════════════════════════════════════════

# Services tiers pour obtenir les URLs média TikTok
TIKTOK_DOWNLOAD_APIS = [
    {
        "name": "tikwm",
        "url": "https://www.tikwm.com/api/",
        "method": "POST",
        "body_key": "url",
        "extract": lambda data: (
            data.get("data", {}).get("music_info", {}).get("play")
            or data.get("data", {}).get("music")
            or data.get("data", {}).get("play")
        ),
    },
    {
        "name": "tikwm-v2",
        "url": "https://www.tikwm.com/api/",
        "method": "POST",
        "body_key": "url",
        "extract": lambda data: data.get("data", {}).get("play"),
    },
]


async def _download_audio_direct(
    url: str,
    video_id: str,
) -> Tuple[Optional[bytes], str]:
    """
    🆕 Phase 4 : Télécharge l'audio TikTok SANS yt-dlp.

    Utilise des APIs tierces (tikwm.com) pour obtenir un lien direct
    vers la vidéo/audio, puis télécharge avec httpx.

    Fallback ultime : télécharge la vidéo entière et extrait l'audio avec ffmpeg.
    """
    import tempfile
    from pathlib import Path

    # 1. Résoudre les URLs courtes
    resolved_url = await _resolve_short_url(url)
    target_url = resolved_url or url

    # 2. Essayer les APIs de téléchargement
    for api in TIKTOK_DOWNLOAD_APIS:
        try:
            media_url = await _get_media_url_from_api(target_url, api)
            if not media_url:
                continue

            # Télécharger le média
            audio_data = await _download_media_bytes(media_url, api["name"])
            if not audio_data:
                continue

            # Si c'est une vidéo (mp4), extraire l'audio avec ffmpeg
            if media_url.endswith(".mp4") or b"\x00\x00\x00" in audio_data[:10]:
                logger.info(f"[TIKTOK] Converting video to audio with ffmpeg ({api['name']})")
                audio_data, ext = await _extract_audio_ffmpeg(audio_data)
                if audio_data:
                    return audio_data, ext
            else:
                # C'est déjà de l'audio
                logger.info(f"[TIKTOK] Direct audio downloaded: {len(audio_data) / 1024:.0f}KB ({api['name']})")
                return audio_data, ".mp3"

        except Exception as e:
            logger.warning(f"[TIKTOK] API {api['name']} failed: {e}")

    logger.warning(f"[TIKTOK] All direct download fallbacks failed for {video_id}")
    return None, ".mp3"


async def _get_media_url_from_api(url: str, api_config: dict) -> Optional[str]:
    """Obtient l'URL du média via une API tierce (tikwm — proxy Decodo)."""
    try:
        async with get_proxied_client(timeout=15.0) as client:
            if api_config["method"] == "POST":
                resp = await client.post(
                    api_config["url"],
                    data={api_config["body_key"]: url},
                    headers={
                        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                        "Accept": "application/json",
                    },
                )
            else:
                resp = await client.get(
                    api_config["url"],
                    params={api_config["body_key"]: url},
                    headers={"User-Agent": "Mozilla/5.0"},
                )

            await record_proxied_response(
                resp,
                provider=f"tiktok_media_api_{api_config['name']}",
            )
            if resp.status_code != 200:
                logger.warning(f"[TIKTOK] API {api_config['name']} returned {resp.status_code}")
                return None

            data = resp.json()
            media_url = api_config["extract"](data)

            if media_url:
                logger.info(f"[TIKTOK] Got media URL from {api_config['name']}: {media_url[:80]}...")
                return media_url

    except Exception as e:
        logger.warning(f"[TIKTOK] API {api_config['name']} error: {e}")

    return None


async def _download_media_bytes(media_url: str, source: str) -> Optional[bytes]:
    """Télécharge le contenu d'une URL média TikTok CDN en bytes (proxy Decodo)."""
    try:
        async with get_proxied_client(
            timeout=60.0,
            follow_redirects=True,
            headers={"Referer": "https://www.tiktok.com/"},
        ) as client:
            resp = await client.get(media_url)
            await record_proxied_response(resp, provider=f"tiktok_media_cdn_{source}")
            if resp.status_code == 200 and len(resp.content) > 1000:
                logger.info(f"[TIKTOK] Downloaded {len(resp.content) / 1024:.0f}KB from {source}")
                return resp.content
            else:
                logger.warning(f"[TIKTOK] Media download failed: status={resp.status_code}, size={len(resp.content)}")
    except Exception as e:
        logger.warning(f"[TIKTOK] Media download error from {source}: {e}")
    return None


async def _extract_audio_ffmpeg(video_data: bytes) -> Tuple[Optional[bytes], str]:
    """Extrait l'audio d'une vidéo MP4 via ffmpeg."""
    import tempfile
    from pathlib import Path

    try:
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tmp_in:
            tmp_in.write(video_data)
            tmp_in_path = tmp_in.name

        tmp_out_path = tmp_in_path.replace(".mp4", ".mp3")

        loop = asyncio.get_event_loop()

        def _convert():
            import subprocess

            cmd = [
                "ffmpeg",
                "-i",
                tmp_in_path,
                "-vn",  # No video
                "-b:a",
                "64k",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-y",
                tmp_out_path,
            ]
            result = subprocess.run(cmd, capture_output=True, timeout=60)
            return result.returncode == 0

        success = await asyncio.wait_for(
            loop.run_in_executor(audio_executor, _convert),
            timeout=60,
        )

        if success and Path(tmp_out_path).exists():
            audio_bytes = Path(tmp_out_path).read_bytes()
            logger.info(f"[TIKTOK] ffmpeg extracted audio: {len(audio_bytes) / 1024:.0f}KB")
            Path(tmp_in_path).unlink(missing_ok=True)
            Path(tmp_out_path).unlink(missing_ok=True)
            return audio_bytes, ".mp3"

        Path(tmp_in_path).unlink(missing_ok=True)
        Path(tmp_out_path).unlink(missing_ok=True)

    except Exception as e:
        logger.error(f"[TIKTOK] ffmpeg extraction failed: {e}")

    return None, ".mp3"


# ═══════════════════════════════════════════════════════════════════════════════
# 📹 TÉLÉCHARGEMENT VIDÉO COMPLÈTE (pour Visual OCR — Phase 5)
# ═══════════════════════════════════════════════════════════════════════════════


async def _download_video_bytes(url: str, video_id: str) -> Optional[bytes]:
    """
    Télécharge la vidéo TikTok complète (pas juste l'audio).
    Nécessaire pour extraire les frames visuelles (slides OCR).

    Essaie d'abord les APIs tierces (tikwm), puis yt-dlp.
    """
    import tempfile
    from pathlib import Path

    # 1. Essayer les APIs tierces (plus rapide, pas de yt-dlp)
    resolved_url = await _resolve_short_url(url)
    target_url = resolved_url or url

    for api in TIKTOK_DOWNLOAD_APIS:
        try:
            media_url = await _get_media_url_from_api(target_url, api)
            if not media_url:
                continue
            video_data = await _download_media_bytes(media_url, api["name"])
            if video_data and len(video_data) > 1000:
                logger.info(f"[TIKTOK] Video downloaded via {api['name']}: {len(video_data) / 1024:.0f}KB")
                return video_data
        except Exception as e:
            logger.warning(f"[TIKTOK] Video download via {api['name']} failed: {e}")

    # 2. Fallback yt-dlp (téléchargement vidéo, pas audio)
    try:
        loop = asyncio.get_event_loop()

        def _dl():
            with tempfile.TemporaryDirectory() as tmpdir:
                video_path = f"{tmpdir}/video.mp4"
                cmd = [
                    "yt-dlp",
                    *_yt_dlp_extra_args(),
                    "-f",
                    "best[ext=mp4]/best",
                    "-o",
                    video_path,
                    "--no-warnings",
                    "--no-playlist",
                    "--retries",
                    "2",
                    url,
                ]
                result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
                if result.returncode == 0:
                    for f in Path(tmpdir).iterdir():
                        if f.suffix in [".mp4", ".webm", ".mkv"]:
                            data = f.read_bytes()
                            if data:
                                return data
                return None

        video_data = await asyncio.wait_for(
            loop.run_in_executor(audio_executor, _dl),
            timeout=60,
        )
        if video_data:
            logger.info(f"[TIKTOK] Video downloaded via yt-dlp: {len(video_data) / 1024:.0f}KB")
            return video_data
    except asyncio.TimeoutError:
        logger.warning(f"[TIKTOK] yt-dlp video download timeout for {video_id}")
    except Exception as e:
        logger.warning(f"[TIKTOK] yt-dlp video download failed for {video_id}: {e}")

    return None


# ═══════════════════════════════════════════════════════════════════════════════
# 🔧 HELPERS INTERNES
# ═══════════════════════════════════════════════════════════════════════════════


def _headers_to_args(headers: Dict[str, str]) -> list:
    """Convertit un dict de headers en arguments yt-dlp."""
    args = []
    for key, value in headers.items():
        args.extend(["--add-header", f"{key}: {value}"])
    return args


async def _download_with_retry(
    url: str,
    label: str = "default",
    extra_args: Optional[list] = None,
    timeout: int = 120,
) -> Tuple[Optional[bytes], Optional[str]]:
    """Télécharge l'audio avec paramètres optionnels."""
    try:
        audio_data, audio_ext = await download_audio_ytdlp(
            url=url,
            source_name=f"TIKTOK-{label}",
            timeout=timeout,
            extra_args=extra_args,
        )
        return audio_data, audio_ext
    except Exception as e:
        logger.warning(f"[TIKTOK] Download failed ({label}): {e}")
        return None, None


async def _transcribe_safely(
    audio_data: bytes,
    audio_ext: str,
    vid: str,
    label: str,
) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """Transcrit avec fallback: Voxtral STT (prioritaire) → Groq Whisper."""
    # ── 1. Voxtral STT (Mistral — prioritaire, pas de limite 25MB) ──────
    try:
        full_text, timestamped, lang = await transcribe_audio_voxtral(
            audio_data=audio_data,
            audio_ext=audio_ext,
            source_name=f"TIKTOK-{label}",
        )
        if full_text:
            logger.info(f"[TIKTOK] Transcript OK via Voxtral ({label}): {len(full_text)} chars, lang={lang}, vid={vid}")
            return full_text, timestamped, lang
    except Exception as e:
        logger.warning(f"[TIKTOK] Voxtral STT failed ({label}): {e}")

    # ── 2. Groq Whisper (fallback) ──────────────────────────────────────
    try:
        full_text, timestamped, lang = await transcribe_audio_groq(
            audio_data=audio_data,
            audio_ext=audio_ext,
            source_name=f"TIKTOK-{label}",
        )
        if full_text:
            logger.info(f"[TIKTOK] Transcript OK via Groq ({label}): {len(full_text)} chars, lang={lang}, vid={vid}")
        return full_text, timestamped, lang
    except Exception as e:
        logger.error(f"[TIKTOK] Transcription error ({label}): {e}")
        return None, None, None


# ═══════════════════════════════════════════════════════════════════════════════
# 🔍 DÉTECTION DE PLATEFORME (helper pour le router)
# ═══════════════════════════════════════════════════════════════════════════════


def detect_platform(url: str) -> str:
    """
    Détecte la plateforme d'une URL.
    Retourne "tiktok", "instagram", "facebook" (hôte vérifié) ou "youtube" (défaut).
    """
    if is_tiktok_url(url):
        return "tiktok"
    from utils.social_url import parse_social_url

    social = parse_social_url(url)
    if social is not None:
        return social.platform
    return "youtube"


# ═══════════════════════════════════════════════════════════════════════════════
# 👤 ACCOUNT CONTEXT (métadonnées compte + N derniers posts)
# ═══════════════════════════════════════════════════════════════════════════════

# Regex pour extraire les hashtags d'une caption TikTok (ex: "Salut #fyp #viral")
_HASHTAG_RE = re.compile(r"#([\wÀ-￿]+)", re.UNICODE)
# Regex pour extraire le username depuis une URL TikTok (ex: ".../@charlidamelio/video/...")
_TIKTOK_USERNAME_FROM_URL_RE = re.compile(r"tiktok\.com/@([\w.\-]+)", re.IGNORECASE)


def _normalize_tiktok_username(username: str) -> str:
    """Strip whitespace + leading '@' d'un username TikTok."""
    if not username:
        return ""
    return username.strip().lstrip("@").strip()


def _extract_hashtags(text: str) -> list:
    """Extrait les hashtags d'un texte (sans le #). Préserve l'ordre, dedup."""
    if not text:
        return []
    seen = set()
    tags: list = []
    for match in _HASHTAG_RE.findall(text):
        tag = match.strip()
        if not tag:
            continue
        # Dédup case-insensitive mais on garde la casse originale
        key = tag.lower()
        if key in seen:
            continue
        seen.add(key)
        tags.append(tag)
    return tags


def extract_tiktok_username_from_video_metadata(metadata: Dict[str, Any]) -> Optional[str]:
    """
    Extrait le username TikTok depuis les métadonnées d'une vidéo
    (output de get_tiktok_video_info() ou yt-dlp brut).

    Priorité des champs candidats :
        1. uploader_id (yt-dlp brut, ex: "charlidamelio")
        2. webpage_url / url contenant "/@username/"
        3. uploader (peut être display name OU handle)
        4. channel (peut être display name OU handle)

    Returns:
        username sans "@" et sans whitespace, ou None si introuvable.
    """
    if not metadata or not isinstance(metadata, dict):
        return None

    # 1. uploader_id (yt-dlp natif, le plus fiable)
    uploader_id = metadata.get("uploader_id")
    if uploader_id and isinstance(uploader_id, str):
        normalized = _normalize_tiktok_username(uploader_id)
        if normalized:
            return normalized

    # 2. webpage_url / url contenant /@username/
    for url_field in ("webpage_url", "url", "original_url"):
        url_val = metadata.get(url_field)
        if url_val and isinstance(url_val, str):
            match = _TIKTOK_USERNAME_FROM_URL_RE.search(url_val)
            if match:
                normalized = _normalize_tiktok_username(match.group(1))
                if normalized:
                    return normalized

    # 3. uploader (peut être un handle)
    uploader = metadata.get("uploader")
    if uploader and isinstance(uploader, str):
        normalized = _normalize_tiktok_username(uploader)
        if normalized:
            return normalized

    # 4. channel (fallback)
    channel = metadata.get("channel")
    if channel and isinstance(channel, str):
        normalized = _normalize_tiktok_username(channel)
        if normalized:
            return normalized

    return None


# ── Regex utilisés pour extraire les méta du compte depuis la page HTML TikTok.
# yt-dlp `--flat-playlist` retourne les entries (titres, view_count) mais en prod
# les champs `channel`, `uploader`, `channel_follower_count`, `playlist_count`,
# `description` reviennent à None — d'où ce fallback HTML scrape.
_HTML_FOLLOWER_RE = re.compile(r'"followerCount":\s*(\d+)')
_HTML_VIDEO_COUNT_RE = re.compile(r'"videoCount":\s*(\d+)')
_HTML_NICKNAME_RE = re.compile(r'"nickname":"((?:[^"\\]|\\.)*)"')
_HTML_SIGNATURE_RE = re.compile(r'"signature":"((?:[^"\\]|\\.)*)"')
_HTML_VERIFIED_RE = re.compile(r'"verified":\s*(true|false)')

_HTML_META_TIMEOUT_S = 10.0
_HTML_META_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9",
    "Accept-Language": "en-US,en;q=0.9",
}


def _decode_html_unicode_escapes(value: str) -> str:
    """Décode les escapes JSON style \\u00e9 et \\\" dans une chaîne extraite de HTML."""
    if not value:
        return value
    try:
        return json.loads(f'"{value}"')
    except (json.JSONDecodeError, ValueError):
        return value


async def _fetch_tiktok_account_meta_from_html(username: str) -> Optional[Dict[str, Any]]:
    """Scrape la page utilisateur TikTok pour les méta du compte.

    Renvoie un dict avec les clés présentes parmi
    {nickname, signature, follower_count, video_count, verified} ou None
    si le fetch ou le parse échoue. Best-effort, jamais raise.
    """
    if not username:
        return None
    url = f"https://www.tiktok.com/@{username}"

    try:
        # Proxy Decodo : TikTok bloque IP datacenter sur les pages de compte
        async with get_proxied_client(
            timeout=_HTML_META_TIMEOUT_S,
            headers=_HTML_META_HEADERS,
            follow_redirects=True,
        ) as client:
            resp = await client.get(url)
            await record_proxied_response(resp, provider="tiktok_channel_html")
        if resp.status_code != 200:
            logger.info(f"[TIKTOK] HTML meta fetch HTTP {resp.status_code} for @{username}")
            return None
        html = resp.text
    except Exception as e:
        logger.info(f"[TIKTOK] HTML meta fetch error for @{username}: {e}")
        return None

    if not html or len(html) < 1000:
        return None

    meta: Dict[str, Any] = {}
    if m := _HTML_NICKNAME_RE.search(html):
        meta["nickname"] = _decode_html_unicode_escapes(m.group(1))[:200]
    if m := _HTML_SIGNATURE_RE.search(html):
        meta["signature"] = _decode_html_unicode_escapes(m.group(1))[:2000]
    if m := _HTML_FOLLOWER_RE.search(html):
        try:
            meta["follower_count"] = int(m.group(1))
        except (TypeError, ValueError):
            pass
    if m := _HTML_VIDEO_COUNT_RE.search(html):
        try:
            meta["video_count"] = int(m.group(1))
        except (TypeError, ValueError):
            pass
    if m := _HTML_VERIFIED_RE.search(html):
        meta["verified"] = m.group(1) == "true"

    if not meta:
        return None

    logger.info(
        f"[TIKTOK] HTML meta @{username}: name={meta.get('nickname')!r}, "
        f"followers={meta.get('follower_count')}, videos={meta.get('video_count')}, "
        f"verified={meta.get('verified')}"
    )
    return meta


async def get_tiktok_account_context(username: str, limit: int = 50) -> Optional[Dict[str, Any]]:
    """
    Récupère le contexte d'un compte TikTok : métadonnées + N derniers posts.

    Le shape retourné est strictement IDENTIQUE à get_channel_context() YouTube
    pour permettre l'injection unifiée dans le prompt Mistral.

    Args:
        username: handle TikTok sans @ (ex: "charlidamelio") OU avec @ (sera normalisé)
        limit: nombre maximum de posts à récupérer (défaut 50)

    Returns:
        dict shape:
        {
            "channel_id": str,                # username (sans @)
            "platform": "tiktok",
            "name": str,                      # display name (channel/uploader)
            "description": str,               # bio
            "subscriber_count": int | None,   # follower_count
            "video_count": int | None,
            "tags": list[str],                # vide pour TikTok
            "categories": list[str],          # vide pour TikTok
            "last_videos": [
                {
                    "title": str,             # caption courte / titre
                    "description": str,       # caption complète tronquée 200ch
                    "tags": list[str],        # hashtags extraits
                    "view_count": int | None,
                    "upload_date": str | None,  # YYYYMMDD format yt-dlp
                },
                ...
            ],
        }

        Returns None on failure (compte privé, suspendu, rate limit, yt-dlp error).
    """
    normalized_username = _normalize_tiktok_username(username)
    if not normalized_username:
        logger.warning("[TIKTOK] get_tiktok_account_context: empty username")
        return None

    # 🔒 PUBLIC_DATA_ONLY : yt-dlp et scraping HTML du profil = scraping.
    if is_public_data_only():
        logger.info(f"[TIKTOK] PUBLIC_DATA_ONLY: account context disabled (@{normalized_username})")
        return None

    safe_limit = max(1, min(limit, 200))  # bornes raisonnables
    account_url = f"https://www.tiktok.com/@{normalized_username}"

    logger.info(f"[TIKTOK] Fetching account context for @{normalized_username} (limit={safe_limit})")

    loop = asyncio.get_event_loop()

    def _fetch_account():
        cmd = [
            "yt-dlp",
            *_yt_dlp_extra_args(),
            "--flat-playlist",
            "--dump-single-json",
            "--playlist-items",
            f"1:{safe_limit}",
            "--no-warnings",
            "--skip-download",
            account_url,
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if result.returncode != 0:
            stderr = (result.stderr or "")[:300]
            logger.warning(f"[TIKTOK] yt-dlp account fetch failed for @{normalized_username}: {stderr}")
            return None
        try:
            return json.loads(result.stdout)
        except json.JSONDecodeError as e:
            logger.warning(f"[TIKTOK] yt-dlp account JSON parse error: {e}")
            return None

    async def _fetch_yt_dlp():
        try:
            return await asyncio.wait_for(
                loop.run_in_executor(audio_executor, _fetch_account),
                timeout=60,
            )
        except asyncio.TimeoutError:
            logger.warning(f"[TIKTOK] yt-dlp account fetch timeout for @{normalized_username}")
            return None
        except Exception as e:
            logger.error(f"[TIKTOK] yt-dlp account fetch error for @{normalized_username}: {e}")
            return None

    # Lance yt-dlp (entries) ET HTML scrape (méta du compte) en parallèle.
    # En prod yt-dlp `--flat-playlist` ne renvoie pas channel/follower_count/playlist_count
    # → seul le HTML scrape les fournit. Tests CI : si HTML fail, on retombe sur yt-dlp seul.
    data, html_meta = await asyncio.gather(
        _fetch_yt_dlp(),
        _fetch_tiktok_account_meta_from_html(normalized_username),
        return_exceptions=False,
    )

    if not data or not isinstance(data, dict):
        # yt-dlp est la source d'autorité pour exister/pas-exister (private,
        # banned, suspended, etc.) — pas de fallback HTML-seul ici.
        return None

    html_meta = html_meta if isinstance(html_meta, dict) else {}

    # Métadonnées du compte — HTML scrape prioritaire (yt-dlp les retourne None en prod)
    display_name = (
        html_meta.get("nickname")
        or data.get("channel")
        or data.get("uploader")
        or data.get("title")
        or normalized_username
    )
    description = html_meta.get("signature") or data.get("description") or ""
    subscriber_count = (
        html_meta.get("follower_count")
        or data.get("channel_follower_count")
        or data.get("uploader_follower_count")
        or data.get("follower_count")
    )
    # Convertir en int si possible
    if subscriber_count is not None:
        try:
            subscriber_count = int(subscriber_count)
        except (TypeError, ValueError):
            subscriber_count = None

    entries = data.get("entries") or []
    if not isinstance(entries, list):
        entries = []

    last_videos: list = []
    for entry in entries[:safe_limit]:
        if not entry or not isinstance(entry, dict):
            continue
        # TikTok = caption avec hashtags inline. yt-dlp expose generalement
        # `title` (souvent égal à la caption) et `description`.
        raw_title = entry.get("title") or entry.get("description") or ""
        raw_description = entry.get("description") or entry.get("title") or ""

        # Title : conservé brut (cohérence shape avec YouTube channel context)
        title = raw_title or ""

        # Description : tronquée à 200 chars (cohérence YouTube channel context)
        description_field = raw_description or ""
        if len(description_field) > 200:
            description_field = description_field[:200]

        # Hashtags : on les extrait du texte le plus riche
        hashtag_source = raw_description if len(raw_description or "") >= len(raw_title or "") else raw_title
        tags = _extract_hashtags(hashtag_source or "")

        view_count = entry.get("view_count")
        if view_count is not None:
            try:
                view_count = int(view_count)
            except (TypeError, ValueError):
                view_count = None

        upload_date = entry.get("upload_date")
        if upload_date is not None and not isinstance(upload_date, str):
            upload_date = str(upload_date)

        last_videos.append(
            {
                "title": title,
                "description": description_field,
                "tags": tags,
                "view_count": view_count,
                "upload_date": upload_date,
            }
        )

    # video_count : HTML scrape > playlist_count yt-dlp > nombre d'entries
    raw_video_count = html_meta.get("video_count") or data.get("playlist_count") or data.get("video_count")
    if raw_video_count is not None:
        try:
            video_count = int(raw_video_count)
        except (TypeError, ValueError):
            video_count = len(last_videos) or None
    else:
        video_count = len(last_videos) or None

    result = {
        "channel_id": normalized_username,
        "platform": "tiktok",
        "name": str(display_name)[:200] if display_name else normalized_username,
        "description": str(description)[:2000] if description else "",
        "subscriber_count": subscriber_count,
        "video_count": video_count,
        "tags": [],  # TikTok n'a pas de tags compte
        "categories": [],  # TikTok n'a pas de catégories compte
        "last_videos": last_videos,
    }

    logger.info(
        f"[TIKTOK] Account context OK for @{normalized_username}: "
        f"{len(last_videos)} posts, followers={subscriber_count}"
    )
    return result
