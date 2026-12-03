"""
Router /api/dictation — dictée au micro, transcrite par Voxtral (Mistral, UE).

POST /transcribe : un enregistrement (2 min maximum) → son texte. Ouvert à
toutes les offres, avec un plafond quotidien par compte (20 min). L'app ajoute
le texte au champ de saisie : rien n'est envoyé au chat ni stocké ici.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from auth.dependencies import get_current_user
from db.database import User
from transcripts.voxtral_stt import VoxtralError

from . import service
from .schemas import DictationRequest, DictationResponse

logger = logging.getLogger(__name__)
router = APIRouter()

_CLIP_ERRORS = {
    "unreadable": (400, "Enregistrement illisible."),
    "empty": (422, "Enregistrement vide."),
    "too_large": (413, "Dictée trop longue (2 minutes maximum)."),
}


def _redis() -> Any:
    """Client Redis partagé, ou None (le plafond quotidien n'est alors pas compté)."""
    from core.cache import cache_service

    backend = getattr(cache_service, "backend", None) if cache_service is not None else None
    return getattr(backend, "redis", None)


@router.post("/transcribe", response_model=DictationResponse)
async def transcribe_dictation(
    body: DictationRequest,
    user: User = Depends(get_current_user),
) -> DictationResponse:
    if body.duration_ms > service.CLIP_MAX_MS:
        raise HTTPException(status_code=413, detail=_CLIP_ERRORS["too_large"][1])
    try:
        audio = service.decode_clip(body.audio_b64)
    except service.ClipError as exc:
        status, message = _CLIP_ERRORS[exc.reason]
        raise HTTPException(status_code=status, detail=message)

    seconds = service.billed_seconds(audio, body.duration_ms)
    redis = _redis()
    seconds_left = service.DAILY_SECONDS
    if redis is None:
        logger.warning("[dictation] Redis indisponible : plafond quotidien non compté (user=%s)", user.id)
    else:
        left = await service.reserve_seconds(redis, user.id, seconds)
        if left is None:
            raise HTTPException(
                status_code=429,
                detail={
                    "code": "dictation_quota_exceeded",
                    "message": "Tu as atteint les 20 minutes de dictée du jour. Tu peux continuer au clavier.",
                },
            )
        seconds_left = left

    try:
        text = await service.transcribe(audio, body.mime)
    except VoxtralError as exc:
        if redis is not None:
            await service.release_seconds(redis, user.id, seconds)
        logger.warning("[dictation] transcription en échec user=%s: %s", user.id, exc)
        raise HTTPException(status_code=502, detail="Transcription indisponible, réessaie.")

    if not text:
        if redis is not None:
            await service.release_seconds(redis, user.id, seconds)
        raise HTTPException(status_code=422, detail="Je n'ai rien entendu, réessaie.")

    logger.info("[dictation] ok user=%s seconds=%s", user.id, seconds)
    return DictationResponse(text=text, seconds_left_today=seconds_left)
