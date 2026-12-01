"""
╔════════════════════════════════════════════════════════════════════════════════════╗
║  👁️ VISUAL THUMBNAILS OCR — Repli de la couche visuelle (zéro scraping)           ║
╠════════════════════════════════════════════════════════════════════════════════════╣
║  Quand Supadata Extract n'est pas utilisable (vidéo trop longue pour le plan,     ║
║  réserve de crédits atteinte, échec du job), on lit le texte affiché sur les      ║
║  images publiques de la vidéo avec Mistral OCR :                                  ║
║  • YouTube : la vignette + les 3 images que YouTube génère automatiquement        ║
║    (vers 25 %, 50 % et 75 % de la vidéo), servies par i.ytimg.com ;               ║
║  • TikTok : la couverture renvoyée par l'API oEmbed officielle.                   ║
║  Des images publiques seulement : ni page ni vidéo téléchargée. Choix validé le   ║
║  2026-12-01 comme compatible avec la règle PUBLIC_DATA_ONLY.                      ║
║                                                                                    ║
║  Coût : ≤ 4 pages Mistral OCR par analyse (≈ 0,016 $).                            ║
╚════════════════════════════════════════════════════════════════════════════════════╝
"""

import asyncio
import logging
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

import httpx

from core.config import get_mistral_key
from core.document_ocr import MISTRAL_OCR_MODEL, process_document_base64

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════════════
# 📊 CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

YT_THUMB_BASE = "https://i.ytimg.com/vi"

# (rôle, position dans la vidéo, fichiers du plus grand au plus petit).
YOUTUBE_IMAGE_SLOTS: Tuple[Tuple[str, Optional[float], Tuple[str, ...]], ...] = (
    ("thumbnail", None, ("maxresdefault.jpg", "sddefault.jpg", "hqdefault.jpg")),
    ("frame", 0.25, ("maxres1.jpg", "sd1.jpg", "hq1.jpg")),
    ("frame", 0.50, ("maxres2.jpg", "sd2.jpg", "hq2.jpg")),
    ("frame", 0.75, ("maxres3.jpg", "sd3.jpg", "hq3.jpg")),
)

# Une vraie image fait plusieurs Ko ; en dessous c'est un placeholder.
MIN_IMAGE_BYTES = 2000
DOWNLOAD_TIMEOUT_S = 10.0
MAX_TEXT_PER_IMAGE = 600
MAX_VISIBLE_TEXT_CHARS = 4000

SOURCE = "thumbnails_ocr"

_FALLBACK_SUMMARY = {
    "fr": "Analyse visuelle partielle : texte lu sur la vignette et sur quelques images publiques de la vidéo.",
    "en": "Partial visual analysis: text read from the thumbnail and a few public frames of the video.",
}


def _client(timeout: float) -> httpx.AsyncClient:
    """Client HTTP pour les images (point d'injection pour les tests)."""
    return httpx.AsyncClient(timeout=timeout, follow_redirects=True)


# ═══════════════════════════════════════════════════════════════════════════════
# 🛠️ HELPERS
# ═══════════════════════════════════════════════════════════════════════════════

_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_TABLE_RULE_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$", re.MULTILINE)
_MD_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s*", re.MULTILINE)


def clean_ocr_text(markdown: str, limit: int = MAX_TEXT_PER_IMAGE) -> str:
    """Markdown Mistral OCR → texte sur une ligne (sans images, titres ni règles de tableau)."""
    if not markdown:
        return ""
    text = _MD_IMAGE_RE.sub(" ", markdown)
    text = _MD_TABLE_RULE_RE.sub(" ", text)
    text = _MD_HEADING_RE.sub("", text)
    text = text.replace("**", "").replace("|", " ")
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text


async def _download_first_available(
    client: httpx.AsyncClient,
    urls: Sequence[str],
    *,
    log_tag: str,
) -> Optional[bytes]:
    """Télécharge la première URL qui répond 200 avec une vraie image."""
    for url in urls:
        try:
            resp = await client.get(url)
        except httpx.HTTPError as e:
            logger.debug("[%s] image fetch failed %s: %s", log_tag, url, e)
            continue
        if resp.status_code == 200 and len(resp.content) >= MIN_IMAGE_BYTES:
            return resp.content
    return None


async def _ocr_image(data: bytes, *, log_tag: str) -> str:
    """Texte lu par Mistral OCR sur une image ('' si rien ou en cas d'erreur)."""
    try:
        result = await process_document_base64(data, filename="frame.jpg")
    except Exception as e:  # noqa: BLE001 — une image ratée ne bloque pas les autres
        logger.warning("[%s] Mistral OCR failed: %s", log_tag, str(e)[:200])
        return ""
    return clean_ocr_text(result.full_text)


async def _tiktok_cover_url(url: str, *, log_tag: str) -> Optional[str]:
    """Couverture d'un TikTok via l'API oEmbed officielle."""
    try:
        from transcripts.tiktok import _get_info_via_oembed

        info = await _get_info_via_oembed(url)
    except Exception as e:  # noqa: BLE001
        logger.warning("[%s] TikTok oEmbed failed: %s", log_tag, e)
        return None
    cover = (info or {}).get("thumbnail_url")
    return cover or None


def _youtube_slots(video_id: str) -> List[Tuple[str, Optional[float], List[str]]]:
    return [
        (role, position, [f"{YT_THUMB_BASE}/{video_id}/{name}" for name in names])
        for role, position, names in YOUTUBE_IMAGE_SLOTS
    ]


# ═══════════════════════════════════════════════════════════════════════════════
# 🚀 API PUBLIQUE
# ═══════════════════════════════════════════════════════════════════════════════


async def run_thumbnails_ocr(
    url: str,
    *,
    platform: str,
    video_id: Optional[str],
    duration_s: Optional[float] = None,
    lang: str = "fr",
    log_tag: str = "VISUAL_THUMBS",
) -> Tuple[Optional[Dict[str, Any]], str]:
    """OCR Mistral sur les images publiques de la vidéo.

    Renvoie `(analysis | None, raison)`. Raisons : ok, no_mistral_key,
    no_images, download_failed, no_text. Ne lève jamais.
    """
    if not get_mistral_key():
        return None, "no_mistral_key"

    if platform == "youtube" and video_id:
        slots = _youtube_slots(video_id)
    elif platform == "tiktok":
        cover = await _tiktok_cover_url(url, log_tag=log_tag)
        slots = [("thumbnail", None, [cover])] if cover else []
    else:
        slots = []
    if not slots:
        return None, "no_images"

    try:
        async with _client(DOWNLOAD_TIMEOUT_S) as client:
            downloads = await asyncio.gather(
                *[_download_first_available(client, urls, log_tag=log_tag) for _, _, urls in slots]
            )
    except Exception as e:  # noqa: BLE001
        logger.warning("[%s] image downloads raised: %s", log_tag, e)
        return None, "download_failed"

    images = [(role, position, data) for (role, position, _), data in zip(slots, downloads) if data]
    if not images:
        return None, "download_failed"

    texts = await asyncio.gather(*[_ocr_image(data, log_tag=log_tag) for _, _, data in images])

    thumbnail_text = ""
    screen_text: List[Dict[str, Any]] = []
    for (role, position, _), text in zip(images, texts):
        if not text:
            continue
        if role == "thumbnail" or position is None:
            thumbnail_text = text
            continue
        timestamp = round(position * duration_s, 1) if duration_s and duration_s > 0 else None
        screen_text.append(
            {
                "timestamp_s": timestamp,
                "position_pct": int(round(position * 100)),
                "text": text,
                "visual": "",
                "approx": True,
            }
        )

    if not thumbnail_text and not screen_text:
        return None, "no_text"

    seen: set = set()
    visible_parts: List[str] = []
    for text in [thumbnail_text] + [entry["text"] for entry in screen_text]:
        if text and text.lower() not in seen:
            seen.add(text.lower())
            visible_parts.append(text)
    visible_text = " | ".join(visible_parts)
    if len(visible_text) > MAX_VISIBLE_TEXT_CHARS:
        visible_text = visible_text[: MAX_VISIBLE_TEXT_CHARS - 1].rstrip() + "…"

    lang_key = str(lang or "fr").strip().lower()[:2]
    analysis = {
        "visual_hook": "",
        "visual_structure": "",
        "key_moments": [],
        "visible_text": visible_text,
        "visual_seo_indicators": {},
        "summary_visual": _FALLBACK_SUMMARY.get(lang_key, _FALLBACK_SUMMARY["fr"]),
        "model_used": MISTRAL_OCR_MODEL,
        "frames_analyzed": len(images),
        "frames_downsampled": False,
        "screen_text": screen_text,
        "thumbnail_text": thumbnail_text,
        "source": SOURCE,
    }
    logger.info(
        "[%s] thumbnails OCR OK: images=%d screen_text=%d thumbnail_text=%s",
        log_tag,
        len(images),
        len(screen_text),
        bool(thumbnail_text),
    )
    return analysis, "ok"
