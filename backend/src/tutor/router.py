"""
Router /api/tutor/* — Le Tuteur conversationnel (sessions Redis TTL 1h).

V1.0 : POST /session/start uniquement.
LLM = Mistral (medium/large selon plan) via llm_complete (auto-fallback). Voix V1.1 (audio_url=None).
"""

import base64
import binascii
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from db.database import User, get_session
from auth.dependencies import get_current_user
from core.plan_limits import check_feature_access
from core.llm_provider import llm_complete

from .schemas import (
    SessionEndResponse,
    SessionStartRequest,
    SessionStartResponse,
    SessionTurnRequest,
    SessionTurnResponse,
    TutorSessionState,
    TutorTurn,
)
from .service import (
    create_session,
    append_turn,
    delete_session,
    load_session,
    make_session_id,
    now_ms,
    synthesize_audio_data_url,
    estimate_audio_seconds,
    load_analysis_context,
    ELEVENLABS_FAST_MODEL_ID,
)
from .prompts import (
    build_revision_system_prompt,
    build_tutor_system_prompt,
    TUTOR_PERSONA_VERSION,
)


logger = logging.getLogger(__name__)
router = APIRouter()


def _get_redis():
    """Get the shared Redis client from cache_service.

    Pattern actuel du projet : cache_service.backend.redis (cf. main.py:549).
    """
    from core.cache import cache_service

    if cache_service is None or cache_service.backend is None:
        raise HTTPException(status_code=503, detail="Redis unavailable")
    redis = getattr(cache_service.backend, "redis", None)
    if redis is None:
        raise HTTPException(status_code=503, detail="Redis unavailable")
    return redis


def _check_plan_access(user: User) -> None:
    """Bloque les users Free pour le Tuteur (companion_dialogue requis)."""
    allowed, _info = check_feature_access(user, "companion_dialogue", lang="fr")
    if not allowed:
        raise HTTPException(
            status_code=403,
            detail="Cette fonctionnalité nécessite un plan Pro ou Expert.",
        )


# Modèles classiques (pas de raisonnement) : le Tuteur répond en 300 tokens max,
# un modèle Magistral dépenserait ce budget en "thinking" et renverrait un
# contenu en blocs que la couche llm_provider ne savait pas lire (502).
_TUTOR_MODEL_DEFAULT = "mistral-medium-2508"
_TUTOR_MODEL_BY_PLAN = {
    "expert": "mistral-large-2512",
    "unlimited": "mistral-large-2512",
}


def _select_tutor_model(user_plan: str | None) -> str:
    """Modèle du Tuteur selon le plan : large pour Expert/admin, medium sinon."""
    return _TUTOR_MODEL_BY_PLAN.get((user_plan or "").lower(), _TUTOR_MODEL_DEFAULT)


# ── Tuteur oral (mode voice) ────────────────────────────────────────────────
VOICE_SESSION_MAX_MS = 15 * 60 * 1000
VOICE_SESSION_MAX_TURNS = 80  # 40 échanges question / réponse
VOICE_CLIP_MAX_BYTES = 3 * 1024 * 1024
VOICE_CLIP_MAX_MS = 90_000
_CLIP_EXTENSIONS = {
    "audio/mp4": "m4a",
    "audio/m4a": "m4a",
    "audio/x-m4a": "m4a",
    "audio/aac": "aac",
    "audio/mpeg": "mp3",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/webm": "webm",
}


def _system_prompt(state: TutorSessionState) -> str:
    """Prompt du Tuteur : révision orale (voice) ou dialogue écrit sur un concept."""
    if state.mode == "voice":
        return build_revision_system_prompt(
            state.source_video_title,
            state.analysis_context,
            lang=state.lang,
        )
    return build_tutor_system_prompt(
        concept_term=state.concept_term,
        concept_def=state.concept_def,
        source_video_title=state.source_video_title,
        lang=state.lang,
        analysis_context=state.analysis_context,
    )


async def _check_voice_minutes(user: User, db: AsyncSession) -> None:
    """429 si les minutes vocales du mois sont épuisées (fail-open si la base hoquette)."""
    from voice.quota import check_voice_quota

    try:
        quota = await check_voice_quota(user.id, user.plan or "free", db)
        can_use = bool(quota.get("can_use", True))
    except Exception as exc:  # noqa: BLE001
        logger.warning("[tutor] voice quota check failed (allowed): %s", exc)
        return
    if not can_use:
        raise HTTPException(
            status_code=429,
            detail={
                "code": "voice_quota_exceeded",
                "message": "Tes minutes vocales du mois sont épuisées.",
            },
        )


async def _user_voice_id(user_id: int, db: AsyncSession) -> Optional[str]:
    """Voix ElevenLabs choisie dans les réglages vocaux (None : voix par défaut)."""
    from voice.preferences import get_user_voice_preferences

    try:
        prefs = await get_user_voice_preferences(user_id, db)
        voice_id = getattr(prefs, "voice_id", None)
        return voice_id if isinstance(voice_id, str) and voice_id else None
    except Exception as exc:  # noqa: BLE001
        logger.warning("[tutor] voice preferences unavailable: %s", exc)
        return None


async def _bill_voice_seconds(user_id: int, seconds: int, db: AsyncSession) -> None:
    """Décompte les minutes vocales (enregistrement + voix du Tuteur)."""
    if seconds <= 0:
        return
    from voice.quota import deduct_voice_usage

    try:
        await deduct_voice_usage(user_id, seconds, db)
        await db.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning("[tutor] voice usage not recorded (%ss): %s", seconds, exc)


def _decode_clip(audio_b64: str) -> bytes:
    """Audio base64 (data URL acceptée) → octets, avec contrôle de taille."""
    payload = audio_b64.split(",", 1)[1] if audio_b64.startswith("data:") else audio_b64
    try:
        audio = base64.b64decode(payload, validate=False)
    except (binascii.Error, ValueError):
        raise HTTPException(status_code=400, detail="Audio illisible")
    if not audio:
        raise HTTPException(status_code=422, detail="Enregistrement vide")
    if len(audio) > VOICE_CLIP_MAX_BYTES:
        raise HTTPException(status_code=413, detail="Réponse trop longue (90 s maximum)")
    return audio


def _extract_llm_content(llm_result) -> str:
    """Extrait le content du résultat llm_complete (LLMResult dataclass ou dict ou None)."""
    if llm_result is None:
        return ""
    # LLMResult dataclass : attribut .content
    content = getattr(llm_result, "content", None)
    if content is not None:
        return content
    # dict : clé "content"
    if isinstance(llm_result, dict):
        return llm_result.get("content", "")
    # fallback : str
    return str(llm_result)


@router.post("/session/start", response_model=SessionStartResponse)
async def session_start(
    body: SessionStartRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
):
    """Démarre une session Tutor : crée Redis + génère le 1er prompt."""
    _check_plan_access(user)

    redis = _get_redis()

    # Le Tuteur (écrit et oral) part de l'analyse de la vidéo : titre + contenu.
    analysis_context: Optional[str] = None
    source_title = body.source_video_title
    if body.summary_id is not None:
        loaded = await load_analysis_context(db, user.id, body.summary_id)
        if loaded is None:
            raise HTTPException(status_code=404, detail="Analyse introuvable")
        title, content = loaded
        analysis_context = content or None
        source_title = source_title or title or None

    voice_id: Optional[str] = None
    if body.mode == "voice":
        await _check_voice_minutes(user, db)
        voice_id = await _user_voice_id(user.id, db)

    # Créer la session
    session_id = make_session_id()
    state = TutorSessionState(
        session_id=session_id,
        user_id=user.id,
        concept_term=body.concept_term,
        concept_def=body.concept_def,
        summary_id=body.summary_id,
        source_video_title=source_title,
        mode=body.mode,
        lang=body.lang,
        started_at_ms=now_ms(),
        persona_version=TUTOR_PERSONA_VERSION,
        analysis_context=analysis_context,
        voice_id=voice_id,
    )
    await create_session(redis, state)

    # Générer le 1er prompt via llm_complete
    system_prompt = _system_prompt(state)
    model = _select_tutor_model(user.plan)
    try:
        llm_result = await llm_complete(
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": "[START]"},  # signal pour générer le 1er prompt
            ],
            model=model,
            max_tokens=300,
            temperature=0.7,
        )
    except Exception as e:
        logger.exception("[tutor] llm_complete failed for session %s: %s", session_id, e)
        raise HTTPException(status_code=502, detail="LLM provider unavailable")

    first_prompt = _extract_llm_content(llm_result).strip()
    if not first_prompt:
        logger.error("[tutor] LLM returned empty content for session %s", session_id)
        raise HTTPException(status_code=502, detail="LLM returned empty response")

    # Persister le 1er turn assistant
    await append_turn(
        redis,
        session_id,
        TutorTurn(role="assistant", content=first_prompt, timestamp_ms=now_ms()),
    )

    # Tuteur oral : la question est lue par la voix choisie (modèle rapide).
    audio_url: Optional[str] = None
    if body.mode == "voice":
        audio_url = await synthesize_audio_data_url(
            first_prompt,
            lang=body.lang,
            voice_id=voice_id,
            model_id=ELEVENLABS_FAST_MODEL_ID,
        )
        await _bill_voice_seconds(user.id, estimate_audio_seconds(audio_url), db)

    logger.info(
        "[tutor] session_start ok session_id=%s user_id=%s plan=%s mode=%s",
        session_id,
        user.id,
        user.plan,
        body.mode,
    )
    return SessionStartResponse(
        session_id=session_id,
        first_prompt=first_prompt,
        audio_url=audio_url,
    )


@router.post("/session/{session_id}/turn", response_model=SessionTurnResponse)
async def session_turn(
    session_id: str,
    body: SessionTurnRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
):
    """Un tour de conversation : user input -> IA response."""
    _check_plan_access(user)

    if not body.user_input and not body.audio_blob_b64:
        raise HTTPException(
            status_code=400,
            detail="user_input ou audio_blob_b64 requis",
        )

    redis = _get_redis()
    state = await load_session(redis, session_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Session non trouvée ou expirée")
    if state.user_id != user.id:
        raise HTTPException(status_code=403, detail="Session non autorisée")

    if state.mode == "voice" and (
        now_ms() - state.started_at_ms > VOICE_SESSION_MAX_MS or len(state.turns) >= VOICE_SESSION_MAX_TURNS
    ):
        raise HTTPException(
            status_code=409,
            detail="Session de révision terminée : relance-en une nouvelle.",
        )

    # Réponse orale : transcrite par Voxtral.
    user_text = body.user_input
    user_transcript: Optional[str] = None
    clip_seconds = 0
    if body.audio_blob_b64 and not user_text:
        if body.audio_duration_ms and body.audio_duration_ms > VOICE_CLIP_MAX_MS:
            raise HTTPException(status_code=413, detail="Réponse trop longue (90 s maximum)")
        audio = _decode_clip(body.audio_blob_b64)
        mime = (body.audio_mime or "audio/mp4").lower()
        from transcripts.voxtral_stt import VoxtralError, transcribe_clip

        try:
            user_text = await transcribe_clip(
                audio,
                filename=f"answer.{_CLIP_EXTENSIONS.get(mime, 'm4a')}",
                mime=mime,
            )
        except VoxtralError as exc:
            logger.warning("[tutor] transcription failed session=%s: %s", session_id, exc)
            raise HTTPException(status_code=502, detail="Transcription indisponible, réessaie.")
        if not user_text.strip():
            raise HTTPException(
                status_code=422,
                detail="Je n'ai pas entendu de réponse, réessaie.",
            )
        user_transcript = user_text
        clip_seconds = -(-(body.audio_duration_ms or 0) // 1000)

    # Append user turn
    await append_turn(
        redis,
        session_id,
        TutorTurn(role="user", content=user_text, timestamp_ms=now_ms()),
    )

    # Reload to get full conversation
    state = await load_session(redis, session_id)
    system_prompt = _system_prompt(state)
    messages = [{"role": "system", "content": system_prompt}] + [
        {"role": t.role, "content": t.content} for t in state.turns
    ]
    model = _select_tutor_model(user.plan)

    try:
        llm_result = await llm_complete(
            messages=messages,
            model=model,
            max_tokens=300,
            temperature=0.7,
        )
    except Exception as e:
        logger.exception("[tutor] llm_complete failed for turn session=%s: %s", session_id, e)
        raise HTTPException(status_code=502, detail="LLM provider unavailable")

    ai_response = _extract_llm_content(llm_result).strip()
    if not ai_response:
        logger.error("[tutor] LLM returned empty content on turn session=%s", session_id)
        raise HTTPException(status_code=502, detail="LLM returned empty response")

    # Append assistant turn
    await append_turn(
        redis,
        session_id,
        TutorTurn(role="assistant", content=ai_response, timestamp_ms=now_ms()),
    )

    # Tuteur oral : réplique lue par la voix choisie ; minutes décomptées
    # (enregistrement de l'utilisateur + voix du Tuteur).
    audio_url: Optional[str] = None
    if state.mode == "voice":
        audio_url = await synthesize_audio_data_url(
            ai_response,
            lang=state.lang,
            voice_id=state.voice_id,
            model_id=ELEVENLABS_FAST_MODEL_ID,
        )
        await _bill_voice_seconds(user.id, clip_seconds + estimate_audio_seconds(audio_url), db)

    # Reload pour avoir le turn count à jour
    state = await load_session(redis, session_id)

    logger.info(
        "[tutor] session_turn ok session_id=%s user_id=%s turns=%d",
        session_id,
        user.id,
        len(state.turns),
    )
    return SessionTurnResponse(
        ai_response=ai_response,
        audio_url=audio_url,
        turn_count=len(state.turns),
        user_transcript=user_transcript,
    )


@router.post("/session/{session_id}/end", response_model=SessionEndResponse)
async def session_end(
    session_id: str,
    user: User = Depends(get_current_user),
):
    """Termine une session : durée, log analytics, supprime Redis."""
    _check_plan_access(user)

    redis = _get_redis()
    state = await load_session(redis, session_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Session non trouvée ou expirée")
    if state.user_id != user.id:
        raise HTTPException(status_code=403, detail="Session non autorisée")

    duration_sec = max(0, (now_ms() - state.started_at_ms) // 1000)
    source_summary_url = f"/dashboard?id={state.summary_id}" if state.summary_id else None

    # V1.1 : log analytics dans table AnalyticsEvent (placeholder)
    logger.info(
        "[tutor] session ended %s user=%s duration=%ss turns=%d",
        session_id,
        user.id,
        duration_sec,
        len(state.turns),
    )

    await delete_session(redis, session_id)

    return SessionEndResponse(
        duration_sec=duration_sec,
        turns_count=len(state.turns),
        source_summary_url=source_summary_url,
        source_video_title=state.source_video_title,
    )
