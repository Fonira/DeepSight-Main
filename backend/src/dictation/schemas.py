"""Schémas de POST /api/dictation/transcribe."""

from pydantic import BaseModel, Field


class DictationRequest(BaseModel):
    """Un enregistrement de l'app, encodé en base64 (data URL acceptée)."""

    # ~3 Mo une fois décodé : 2 min d'AAC mono à 64 kb/s tiennent largement.
    audio_b64: str = Field(..., min_length=1, max_length=4_200_000)
    mime: str = Field("audio/mp4", max_length=40, description="audio/mp4, audio/m4a, audio/mpeg…")
    duration_ms: int = Field(..., ge=0, le=600_000, description="Durée de l'enregistrement")


class DictationResponse(BaseModel):
    text: str
    seconds_left_today: int
