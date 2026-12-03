"""
Router /api/tutor/* — Le Tuteur conversationnel (sessions Redis TTL 1h).

Le Tuteur est écrit : LLM Mistral (medium/large selon plan) via llm_complete.
Il part de l'analyse de la vidéo (summary_id). L'utilisateur peut dicter sa
réponse : la dictée est transcrite à part (/api/dictation), puis envoyée ici
comme du texte. Le mode oral (synthèse ElevenLabs) a été retiré (RGPD).
"""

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
    load_analysis_context,
)
from .prompts import (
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


def _system_prompt(state: TutorSessionState) -> str:
    """Prompt du Tuteur : dialogue sur le concept, appuyé sur l'analyse de la vidéo."""
    return build_tutor_system_prompt(
        concept_term=state.concept_term,
        concept_def=state.concept_def,
        source_video_title=state.source_video_title,
        lang=state.lang,
        analysis_context=state.analysis_context,
    )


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

    # Le Tuteur part de l'analyse de la vidéo : titre + contenu.
    analysis_context: Optional[str] = None
    source_title = body.source_video_title
    if body.summary_id is not None:
        loaded = await load_analysis_context(db, user.id, body.summary_id)
        if loaded is None:
            raise HTTPException(status_code=404, detail="Analyse introuvable")
        title, content = loaded
        analysis_context = content or None
        source_title = source_title or title or None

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

    logger.info(
        "[tutor] session_start ok session_id=%s user_id=%s plan=%s",
        session_id,
        user.id,
        user.plan,
    )
    return SessionStartResponse(session_id=session_id, first_prompt=first_prompt)


@router.post("/session/{session_id}/turn", response_model=SessionTurnResponse)
async def session_turn(
    session_id: str,
    body: SessionTurnRequest,
    user: User = Depends(get_current_user),
):
    """Un tour de conversation : réponse écrite (ou dictée) -> réponse du Tuteur."""
    _check_plan_access(user)

    redis = _get_redis()
    state = await load_session(redis, session_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Session non trouvée ou expirée")
    if state.user_id != user.id:
        raise HTTPException(status_code=403, detail="Session non autorisée")

    # Append user turn
    await append_turn(
        redis,
        session_id,
        TutorTurn(role="user", content=body.user_input, timestamp_ms=now_ms()),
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

    # Reload pour avoir le turn count à jour
    state = await load_session(redis, session_id)

    logger.info(
        "[tutor] session_turn ok session_id=%s user_id=%s turns=%d",
        session_id,
        user.id,
        len(state.turns),
    )
    return SessionTurnResponse(ai_response=ai_response, turn_count=len(state.turns))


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
