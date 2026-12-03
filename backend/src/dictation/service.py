"""
Dictée : contrôle de l'enregistrement, plafond quotidien et transcription.

Rien n'est stocké : l'audio ne vit qu'en mémoire et dans le dossier temporaire
de la conversion MP3 (transcripts/voxtral_stt.py), le texte est renvoyé à l'app
et n'est jamais journalisé.
"""

from __future__ import annotations

import base64
import binascii
import math
from datetime import datetime, timezone
from typing import Any, Optional

from transcripts.voxtral_stt import transcribe_clip

CLIP_MAX_BYTES = 3 * 1024 * 1024
CLIP_MAX_MS = 120_000
DAILY_SECONDS = 20 * 60
# Plancher de durée tiré de la taille (AAC 128 kb/s) : une durée annoncée trop
# basse ne permet pas de contourner le plafond quotidien.
FLOOR_BITRATE = 128_000
QUOTA_KEY_TTL_SECONDS = 2 * 24 * 3600

CLIP_EXTENSIONS = {
    "audio/mp4": "m4a",
    "audio/m4a": "m4a",
    "audio/x-m4a": "m4a",
    "audio/aac": "aac",
    "audio/mpeg": "mp3",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/webm": "webm",
}


class ClipError(ValueError):
    """Enregistrement refusé : reason vaut unreadable, empty ou too_large."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def decode_clip(audio_b64: str) -> bytes:
    """Audio base64 (data URL acceptée) → octets, avec contrôle de taille."""
    payload = audio_b64.split(",", 1)[1] if audio_b64.startswith("data:") else audio_b64
    try:
        audio = base64.b64decode(payload, validate=False)
    except (binascii.Error, ValueError):
        raise ClipError("unreadable")
    if not audio:
        raise ClipError("empty")
    if len(audio) > CLIP_MAX_BYTES:
        raise ClipError("too_large")
    return audio


def billed_seconds(audio: bytes, duration_ms: int) -> int:
    """Secondes décomptées : durée annoncée, au moins le plancher tiré de la taille."""
    declared = math.ceil(duration_ms / 1000)
    from_size = math.ceil(len(audio) * 8 / FLOOR_BITRATE)
    return max(1, declared, from_size)


def _quota_key(user_id: int, now: Optional[datetime] = None) -> str:
    day = (now or datetime.now(timezone.utc)).strftime("%Y%m%d")
    return f"dictation:seconds:{user_id}:{day}"


async def reserve_seconds(redis: Any, user_id: int, seconds: int) -> Optional[int]:
    """Réserve des secondes sur le plafond du jour. None si le plafond serait dépassé."""
    key = _quota_key(user_id)
    total = await redis.incrby(key, seconds)
    if total == seconds:
        await redis.expire(key, QUOTA_KEY_TTL_SECONDS)
    if total > DAILY_SECONDS:
        await redis.decrby(key, seconds)
        return None
    return DAILY_SECONDS - total


async def release_seconds(redis: Any, user_id: int, seconds: int) -> None:
    """Rend des secondes réservées (transcription en échec ou vide)."""
    await redis.decrby(_quota_key(user_id), seconds)


async def transcribe(audio: bytes, mime: str) -> str:
    """Texte dicté (VoxtralError en cas d'échec)."""
    normalized = (mime or "audio/mp4").lower()
    text = await transcribe_clip(
        audio,
        filename=f"dictation.{CLIP_EXTENSIONS.get(normalized, 'm4a')}",
        mime=normalized,
    )
    return text.strip()
