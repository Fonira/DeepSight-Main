"""
╔════════════════════════════════════════════════════════════════════════════════════╗
║  📝 SUPADATA TRANSCRIPT — endpoint unifié GET /v1/transcript                       ║
╚════════════════════════════════════════════════════════════════════════════════════╝

Partagé par la chaîne TikTok et par le dernier recours des vidéos sans
sous-titres (voxtral_stt). La Phase 0 YouTube garde son propre appel
(youtube.get_transcript_supadata), verrouillé par ses tests.

Modes (doc Supadata, décembre 2026) :
- ``native``   : sous-titres existants seulement — 1 crédit, HTTP 206 s'il n'y en a pas ;
- ``generate`` : transcription IA par Supadata — 2 crédits par minute de vidéo ;
- ``auto``     : native puis generate (défaut de l'API quand ``mode`` est absent).

Un travail long répond 202 + ``jobId`` : on interroge ``GET /v1/transcript/{jobId}``
jusqu'à ``completed`` ou ``failed`` (résultat gardé 1 h par Supadata).

Sans ``text=true``, ``content`` est une liste de segments
``{text, offset (ms), duration (ms), lang}`` : on en tire le texte simple et le
texte horodaté ``[MM:SS]``.
"""

from __future__ import annotations

import asyncio
from typing import Any, Literal, Optional, Tuple

import httpx

from core.config import get_supadata_key
from core.logging import logger
from transcripts.audio_utils import format_seconds_to_timestamp

SUPADATA_TRANSCRIPT_URL = "https://api.supadata.ai/v1/transcript"

SupadataMode = Literal["native", "auto", "generate"]

REQUEST_TIMEOUT_SECONDS = 60.0
# En génération IA, Supadata peut garder la requête « jusqu'à ~100 s » avant de
# répondre (ou de passer en travail asynchrone).
GENERATE_REQUEST_TIMEOUT_SECONDS = 120.0
POLL_INTERVAL_SECONDS = 3.0
# Sous-titres existants : réponse immédiate en principe. Génération IA : la doc
# annonce jusqu'à ~100 s en synchrone, et un travail asynchrone au-delà de 20 min
# de vidéo — l'ancien plafond de 60 s faisait échouer les vidéos longues.
NATIVE_POLL_SECONDS = 60.0
GENERATE_POLL_SECONDS = 300.0
MIN_TRANSCRIPT_CHARS = 20

TranscriptTriple = Tuple[str, Optional[str], str]


def _client(timeout: float) -> httpx.AsyncClient:
    """Client HTTP Supadata (point d'injection pour les tests)."""
    return httpx.AsyncClient(timeout=timeout)


def supadata_segments_to_texts(segments: list[Any]) -> tuple[str, str | None]:
    """Convertit une liste de segments Supadata en (texte simple, texte horodaté).

    Formats acceptés :
    - API actuelle (`content`, 2026) : `{"text", "offset", "duration"}`, offset
      en MILLISECONDES ;
    - ancien format (`segments`) : `{"text", "start", "dur"}`, start en secondes ;
    - liste de chaînes : pas d'horodatage possible → timestamped = None.

    Les ancres `[MM:SS]` sont posées au plus toutes les 30 s, comme pour les
    autres méthodes. Retourne `("", None)` si aucun texte exploitable.
    """
    simple_parts: list[str] = []
    timestamped_parts: list[str] = []
    has_timing = False
    last_ts = -30.0

    for seg in segments:
        if isinstance(seg, str):
            if seg.strip():
                simple_parts.append(seg.strip())
            continue
        if not isinstance(seg, dict):
            continue
        text = str(seg.get("text", "")).strip()
        if not text:
            continue
        simple_parts.append(text)
        if "start" in seg:
            start = float(seg.get("start") or 0)
        elif "offset" in seg:
            start = float(seg.get("offset") or 0) / 1000.0
        else:
            continue
        has_timing = True
        if start - last_ts >= 30:
            timestamped_parts.append(f"\n[{format_seconds_to_timestamp(start)}] {text}")
            last_ts = start
        else:
            timestamped_parts.append(f" {text}")

    simple = " ".join(simple_parts)
    timestamped = "".join(timestamped_parts).strip() if has_timing else ""
    return simple, (timestamped or None)


def _content_to_texts(content: Any) -> tuple[str, str | None]:
    """`content` Supadata (liste de segments ou texte brut) → (simple, horodaté ou None)."""
    if isinstance(content, list):
        return supadata_segments_to_texts(content)
    if isinstance(content, str):
        return content.strip(), None
    return "", None


async def _poll_job(
    client: httpx.AsyncClient,
    job_id: str,
    headers: dict[str, str],
    poll_timeout: float,
) -> Optional[dict[str, Any]]:
    """Attend la fin d'un travail Supadata ; renvoie sa réponse, ou None (échec, délai)."""
    attempts = max(1, int(poll_timeout // POLL_INTERVAL_SECONDS))
    for _ in range(attempts):
        await asyncio.sleep(POLL_INTERVAL_SECONDS)
        response = await client.get(f"{SUPADATA_TRANSCRIPT_URL}/{job_id}", headers=headers)
        if response.status_code == 202:
            continue
        if response.status_code != 200:
            logger.warning(f"[SUPADATA] job {job_id}: poll error {response.status_code}")
            return None
        payload = response.json()
        if not isinstance(payload, dict):
            return None
        status = str(payload.get("status") or "").lower()
        if status in ("queued", "active"):
            continue
        if status == "failed":
            error = payload.get("error")
            code = error.get("error") if isinstance(error, dict) else error
            logger.warning(f"[SUPADATA] job {job_id} failed: {code}")
            return None
        return payload
    logger.warning(f"[SUPADATA] job {job_id} still running after {int(poll_timeout)}s, giving up")
    return None


async def fetch_supadata_transcript(
    url: str,
    *,
    mode: SupadataMode,
    api_key: Optional[str] = None,
    poll_timeout: Optional[float] = None,
) -> Optional[TranscriptTriple]:
    """Transcription Supadata d'une vidéo (YouTube, TikTok…).

    Retourne ``(texte simple, texte horodaté ou None, langue)``, ou None quand
    Supadata n'a rien (pas de sous-titres en mode native : HTTP 206), répond en
    erreur, ou ne termine pas son travail dans ``poll_timeout`` secondes.
    """
    key = api_key or get_supadata_key()
    if not key:
        logger.info("[SUPADATA] transcript skipped: no API key")
        return None
    if poll_timeout is None:
        poll_timeout = NATIVE_POLL_SECONDS if mode == "native" else GENERATE_POLL_SECONDS
    request_timeout = REQUEST_TIMEOUT_SECONDS if mode == "native" else GENERATE_REQUEST_TIMEOUT_SECONDS
    headers = {"x-api-key": key}

    try:
        async with _client(request_timeout) as client:
            response = await client.get(SUPADATA_TRANSCRIPT_URL, params={"url": url, "mode": mode}, headers=headers)
            if response.status_code == 200:
                payload: Any = response.json()
            elif response.status_code == 202:
                body = response.json()
                job_id = body.get("jobId") if isinstance(body, dict) else None
                if not job_id:
                    logger.warning(f"[SUPADATA] 202 without jobId (mode={mode})")
                    return None
                logger.info(f"[SUPADATA] async job {job_id} (mode={mode}), polling up to {int(poll_timeout)}s")
                payload = await _poll_job(client, str(job_id), headers, poll_timeout)
            elif response.status_code == 206:
                logger.info(f"[SUPADATA] no transcript available (mode={mode})")
                return None
            else:
                logger.warning(f"[SUPADATA] transcript error {response.status_code} (mode={mode})")
                return None
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning(f"[SUPADATA] transcript request failed (mode={mode}): {type(exc).__name__}")
        return None

    if not isinstance(payload, dict):
        return None
    simple, timestamped = _content_to_texts(payload.get("content"))
    simple = simple.strip()
    if len(simple) < MIN_TRANSCRIPT_CHARS:
        logger.info(f"[SUPADATA] transcript too short ({len(simple)} chars, mode={mode})")
        return None
    return simple, timestamped, str(payload.get("lang") or "fr")
