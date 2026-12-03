"""
╔════════════════════════════════════════════════════════════════════════════════════╗
║  📸 INSTAGRAM & FACEBOOK — infos vidéo et transcription via Supadata uniquement    ║
╚════════════════════════════════════════════════════════════════════════════════════╝

Décision produit (2026-12-02) : Instagram et Facebook passent par Supadata
seul, comme le veut PUBLIC_DATA_ONLY : DeepSight ne télécharge rien chez Meta
(pas de yt-dlp, pas de Voxtral pour ces plateformes).

- Infos : GET /v1/metadata (1 crédit). Bug connu de Supadata : 404 sur des
  Reels publics alors que /v1/transcript marche → infos minimales.
- Transcription : ``native`` d'abord (1 crédit, sous-titres existants), puis
  ``generate`` (IA Supadata, 2 crédits par minute) seulement si :
    * la vidéo dure au plus SOCIAL_GENERATE_MAX_MINUTES (20 par défaut) ;
    * le solde Supadata reste au-dessus de la réserve des transcripts
      (VISUAL_SUPADATA_RESERVE_CREDITS, lu via GET /v1/me, fail-closed).
- Interrupteur : SOCIAL_ANALYSIS_ENABLED=false refuse ces liens.

Les erreurs levées ici (SocialTranscriptError) sont des phrases destinées à
l'utilisateur : le message remonte jusqu'à l'app.
"""

from __future__ import annotations

import math
import os
from typing import Any, Dict, Optional, Tuple

import httpx

from core.config import get_supadata_key
from core.logging import logger
from transcripts.supadata_metadata import supadata_media_duration, supadata_thumbnail_url
from transcripts.supadata_transcript import fetch_supadata_transcript

SUPADATA_METADATA_URL = "https://api.supadata.ai/v1/metadata"
METADATA_TIMEOUT_S = 15.0
DEFAULT_GENERATE_MAX_MINUTES = 20
GENERATE_CREDITS_PER_MINUTE = 2

PLATFORM_LABELS = {"instagram": "Instagram", "facebook": "Facebook"}

TranscriptTriple = Tuple[str, Optional[str], str]


class SocialTranscriptError(Exception):
    """Transcription impossible : message lisible par l'utilisateur."""


def social_analysis_enabled() -> bool:
    """Interrupteur SOCIAL_ANALYSIS_ENABLED (activé par défaut)."""
    raw = os.environ.get("SOCIAL_ANALYSIS_ENABLED")
    if raw is None or raw.strip() == "":
        return True
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def generate_max_minutes() -> int:
    """Durée max (minutes) pour laquelle on paie une transcription IA Supadata."""
    raw = os.environ.get("SOCIAL_GENERATE_MAX_MINUTES", "")
    try:
        value = int(raw)
    except ValueError:
        value = DEFAULT_GENERATE_MAX_MINUTES
    return max(0, value)


def estimate_generate_credits(duration_s: int) -> int:
    """Crédits d'une transcription IA : 2 par minute entamée (1 minute au moins)."""
    minutes = max(1, math.ceil(max(0, duration_s) / 60))
    return GENERATE_CREDITS_PER_MINUTE * minutes


def _client(timeout: float) -> httpx.AsyncClient:
    """Client HTTP Supadata (point d'injection pour les tests)."""
    return httpx.AsyncClient(timeout=timeout)


async def _fetch_metadata(url: str) -> Optional[Dict[str, Any]]:
    key = get_supadata_key()
    if not key:
        return None
    try:
        async with _client(METADATA_TIMEOUT_S) as client:
            resp = await client.get(SUPADATA_METADATA_URL, params={"url": url}, headers={"x-api-key": key})
    except httpx.HTTPError as exc:
        logger.warning(f"[SOCIAL] Supadata metadata request failed: {type(exc).__name__}")
        return None
    if resp.status_code != 200:
        logger.info(f"[SOCIAL] Supadata metadata HTTP {resp.status_code}")
        return None
    try:
        data = resp.json()
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _author_name(data: Dict[str, Any]) -> str:
    author = data.get("author")
    if isinstance(author, dict):
        for key in ("displayName", "name", "username"):
            value = author.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    channel = data.get("channel")
    if isinstance(channel, dict):
        for key in ("name", "displayName", "username", "title"):
            value = channel.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    if isinstance(channel, str):
        return channel.strip()
    return ""


def _title_from(data: Dict[str, Any], platform: str) -> str:
    title = data.get("title")
    if isinstance(title, str) and title.strip():
        return title.strip()[:500]
    # Reels : souvent pas de titre, la légende en tient lieu (1re ligne).
    description = data.get("description")
    if isinstance(description, str) and description.strip():
        first_line = description.strip().splitlines()[0].strip()
        if first_line:
            return first_line[:120]
    return f"Vidéo {PLATFORM_LABELS.get(platform, platform)}"


async def get_social_video_info(url: str, platform: str, video_id: str) -> Dict[str, Any]:
    """Infos vidéo au format de get_video_info() (youtube.py).

    Ne lève pas : sans métadonnées, renvoie des infos minimales (la
    transcription dira si la vidéo est exploitable).
    """
    data = await _fetch_metadata(url)
    if data is None:
        return {
            "video_id": video_id,
            "title": f"Vidéo {PLATFORM_LABELS.get(platform, platform)}",
            "channel": "",
            "thumbnail_url": "",
            "duration": 0,
            "upload_date": None,
            "description": "",
            "platform": platform,
            "url": url,
            "tags": [],
            "categories": ["Social Media"],
        }

    content_type = str(data.get("type") or "video").lower()
    if content_type == "image":
        raise SocialTranscriptError(
            "Cette publication ne contient pas de vidéo : DeepSight analyse les vidéos et les Reels."
        )
    stats = data.get("stats") if isinstance(data.get("stats"), dict) else {}
    author = data.get("author") if isinstance(data.get("author"), dict) else {}
    description = data.get("description") if isinstance(data.get("description"), str) else ""
    return {
        "video_id": video_id,
        "title": _title_from(data, platform),
        "channel": _author_name(data),
        "thumbnail_url": supadata_thumbnail_url(data),
        "duration": int(supadata_media_duration(data) or 0),
        "upload_date": data.get("uploadDate") or data.get("createdAt"),
        "description": description[:2000],
        "platform": platform,
        "url": url,
        "content_type": content_type,
        "like_count": stats.get("likes") or 0,
        "comment_count": stats.get("comments") or 0,
        "view_count": stats.get("views") or 0,
        "share_count": stats.get("shares") or 0,
        "tags": data.get("tags") if isinstance(data.get("tags"), list) else [],
        "categories": ["Social Media"],
        "channel_id": author.get("id") if isinstance(author.get("id"), str) else None,
    }


async def _supadata_balance_allows(estimate: int) -> bool:
    """Le solde Supadata couvre-t-il ``estimate`` en gardant la réserve ? (fail-closed)"""
    # Import local : visual_supadata tire des dépendances de la couche visuelle.
    from videos.visual_supadata import get_remaining_credits, reserve_credits

    remaining = await get_remaining_credits(log_tag="SOCIAL")
    if remaining is None:
        logger.warning("[SOCIAL] Supadata balance unreadable: AI transcription refused")
        return False
    allowed = remaining - estimate >= reserve_credits()
    if not allowed:
        logger.warning(f"[SOCIAL] Supadata balance too low ({remaining} credits, needs {estimate} + reserve)")
    return allowed


async def get_social_transcript(url: str, platform: str, *, duration: int = 0) -> TranscriptTriple:
    """Transcription d'une vidéo Instagram/Facebook via Supadata.

    Lève SocialTranscriptError (message pour l'utilisateur) si rien n'est
    disponible.
    """
    native = await fetch_supadata_transcript(url, mode="native")
    if native:
        logger.info(f"[SOCIAL] {platform}: native transcript ({len(native[0])} chars)")
        return native

    max_minutes = generate_max_minutes()
    if duration and duration > max_minutes * 60:
        raise SocialTranscriptError(
            f"Cette vidéo n'a pas de sous-titres et dure plus de {max_minutes} min : "
            "sa transcription automatique n'est pas proposée."
        )

    if not await _supadata_balance_allows(estimate_generate_credits(duration)):
        raise SocialTranscriptError(
            "La transcription automatique est momentanément indisponible. Réessaie un peu plus tard."
        )

    logger.info(f"[SOCIAL] {platform}: no captions, Supadata AI transcription ({duration}s)")
    generated = await fetch_supadata_transcript(url, mode="generate")
    if generated:
        return generated
    raise SocialTranscriptError(
        "Aucune parole n'a pu être transcrite : la vidéo est peut-être sans voix, privée ou supprimée."
    )
