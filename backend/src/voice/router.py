"""
Voice Chat Router — ElevenLabs Conversational AI Integration

Endpoints:
  GET  /quota                                    — Voice quota info
  POST /session                                  — Create voice session
  POST /transcripts/append                       — Persist one voice turn (Spec #1)
  POST /webhook                                  — ElevenLabs webhook (public)
  GET  /history/{summary_id}                     — Voice session history
  GET  /history/{summary_id}/{session_id}/transcript — Session transcript
"""

import asyncio
import json
import logging
import uuid
from datetime import datetime
from typing import Optional

import httpx
import stripe
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func, or_, select

from db.database import get_session, VoiceSession, Summary, User, DebateAnalysis
from auth.dependencies import get_current_user, http_bearer, oauth2_scheme
from auth.service import verify_token, get_user_by_id
from core.config import (
    VOICE_LIMITS,
    APP_URL,
    STRIPE_CONFIG,
    FRONTEND_URL,
    get_stripe_key,
)

from pydantic import BaseModel, ValidationError

from voice.schemas import (
    VoiceSessionRequest,
    VoiceSessionResponse,
    VoiceQuotaResponse,
    VoiceWebhookPayload,
    ElevenLabsPostCallData,
    WebhookAckResponse,
    VoiceHistoryResponse,
    VoiceTranscriptResponse,
    VoicePreferencesRequest,
    VoicePreferencesResponse,
    VoiceCatalogResponse,
    VoiceCatalogEntry,
    VoiceThumbnailResponse,
    VoiceThumbnailGradient,
    TranscriptAppendRequest,
    TranscriptAppendResponse,
)
from voice.quota import (
    get_voice_quota_info,
    check_voice_quota,
    deduct_voice_usage,
)
from voice.elevenlabs import (
    ElevenLabsAPIError,
    ElevenLabsClient,
    get_elevenlabs_client,
    VOICE_CALL_PROVIDER,
    ALLOWED_VOICE_CALL_MODELS,
)
from voice.streaming_orchestrator import (
    create_production_orchestrator,
    PUBSUB_CHANNEL_PREFIX,
    StreamingOrchestrator,
)
from voice.url_validator import parse_video_url
from voice.transcript_fetcher import fetch_for_video_url
from voice.analysis_runner import run_for_video, final_digest_for_video
from billing.voice_quota import (
    FREE_TRIAL_MINUTES,
    check_voice_quota as check_voice_quota_streaming,
    consume_voice_minutes,
)
from voice.webhook import WebhookSignatureError, transcript_to_text, verify_elevenlabs_signature
from voice.tool_tokens import KIND_DEBATE, KIND_SUMMARY, make_tool_token, verify_tool_token
from voice.tools import search_in_transcript, get_analysis_section, get_sources, get_flashcards
from voice.web_tools import web_search, deep_research, check_fact
from voice.agent_types import get_agent_config, list_agent_types
from voice.debate_tools import (
    get_debate_overview,
    get_video_thesis,
    get_argument_comparison,
    search_in_debate_transcript,
    get_debate_fact_check,
)
from voice.avatar import (
    get_debate_avatar_url,
    ensure_debate_avatar,
    generate_debate_avatar,
)
from voice.companion_context import build_companion_context
from voice.companion_db import CompanionDBAdapter
from voice.companion_recos import get_more_recos_chain
from voice.companion_prompt import render_companion_prompt
from voice.schemas import CompanionContextResponse

logger = logging.getLogger(__name__)

router = APIRouter()


def _sanitize_video_title(raw: str | None) -> str:
    """Strip Chrome notification counters and platform suffixes from titles.

    The extension passes ``document.title`` straight to the backend. Chrome
    adds a ``(N)`` prefix when N tabs/notifications are queued, and YouTube
    appends ``" - YouTube"``. Both leak into the voice agent's first_message
    and the system_prompt's "VIDÉO ÉCOUTÉE" block — the agent then says
    "On part sur « (3) Quantum Physics — YouTube »" which is jarring.

    Examples:
        "(3) Quantum Physics ... - YouTube"  → "Quantum Physics ..."
        "Bel article  | YouTube"             → "Bel article"
        "(12) Mike Tyson"                    → "Mike Tyson"
        "video title — YouTube"              → "video title"
    """
    if not raw:
        return ""
    import re

    title = raw.strip()
    # Strip "(N) " prefix added by Chrome / browser notification counter.
    title = re.sub(r"^\(\d+\)\s*", "", title)
    # Strip " - YouTube" / " — YouTube" / " | YouTube" platform suffix.
    title = re.sub(r"\s*[-—|]\s*YouTube\s*$", "", title, flags=re.IGNORECASE)
    # Same for TikTok though less common.
    title = re.sub(r"\s*[-—|]\s*TikTok\s*$", "", title, flags=re.IGNORECASE)
    return title.strip()


# Rate limiting (Spec #0): per-summary AND per-user caps with Redis INCR + TTL.
# In-memory dicts are used when Redis is unavailable.
_web_search_counts: dict[str, int] = {}
_user_web_search_counts: dict[int, int] = {}
_WEB_SEARCH_MAX = 15  # per summary_id per hour (raised from 5 in Spec #0)
_WEB_SEARCH_USER_MAX = 60  # per user_id per hour (Spec #0 global cap)
_WEB_SEARCH_TTL = 3600  # 1 hour


async def _redis_incr_with_ttl(redis_key: str, ttl: int) -> int | None:
    """Run an INCR + EXPIRE pair on the shared Redis backend.

    Returns the post-increment count or ``None`` if Redis is unavailable
    (callers should fall back to their in-memory dict).
    """
    try:
        from core.cache import cache_service

        if not cache_service._redis_available:
            return None
        redis_client = cache_service.backend.redis
        full_key = f"deepsight:{redis_key}"
        count = await redis_client.incr(full_key)
        if count == 1:
            await redis_client.expire(full_key, ttl)
        return count
    except Exception as exc:
        logger.warning("Redis INCR failed for %s, falling back to in-memory: %s", redis_key, exc)
        return None


async def _increment_web_search_count(summary_id: str) -> int:
    """Increment and return the web search count for a summary_id.

    Uses Redis INCR with TTL when available, falls back to the in-memory dict.
    Returns the count *after* incrementing.
    """
    count = await _redis_incr_with_ttl(f"voice:websearch:{summary_id}", _WEB_SEARCH_TTL)
    if count is not None:
        return count

    # In-memory fallback
    current = _web_search_counts.get(summary_id, 0) + 1
    _web_search_counts[summary_id] = current
    return current


async def _increment_user_web_search_count(user_id: int) -> int:
    """Increment and return the per-user web search count.

    Independent of summary_id so a user can't fan out across many videos.
    """
    count = await _redis_incr_with_ttl(f"voice:websearch:user:{user_id}", _WEB_SEARCH_TTL)
    if count is not None:
        return count

    current = _user_web_search_counts.get(user_id, 0) + 1
    _user_web_search_counts[user_id] = current
    return current


# ═══════════════════════════════════════════════════════════════════════════════
# Quick Voice Call (V1) — Streaming context SSE + Redis pubsub plumbing
# ═══════════════════════════════════════════════════════════════════════════════
#
# `get_streaming_redis` returns the shared async Redis client used as pubsub
# fan-out for `voice:ctx:{session_id}` events. Falls back to None when Redis
# isn't configured (local dev) — the SSE endpoint surfaces a 503 in that
# case so the side panel can decide how to degrade.


async def get_streaming_redis() -> "object | None":
    """Return the shared async Redis client (or None when unavailable).

    Used by the Quick Voice Call streaming endpoints. Distinct from the
    legacy `cache_service` accessor pattern so this dependency stays
    overridable in tests via FastAPI dependency_overrides.
    """
    try:
        from core.cache import cache_service

        if cache_service._redis_available and cache_service.backend is not None:
            return cache_service.backend.redis
    except Exception as exc:  # noqa: BLE001
        logger.warning("Quick Voice Call: Redis unavailable for SSE pubsub: %s", exc)
    return None


async def _get_voice_session(session_id: str, db: AsyncSession) -> VoiceSession | None:
    """Fetch a voice session by ID (None if not found)."""
    result = await db.execute(select(VoiceSession).where(VoiceSession.id == session_id))
    return result.scalar_one_or_none()


async def _get_user_for_sse(
    token: Optional[str] = Query(
        None,
        description=(
            "JWT token via query param. EventSource (browser SSE) ne peut pas "
            "envoyer de header Authorization, donc on accepte le token en URL "
            "comme fallback. Le header Authorization reste prioritaire."
        ),
    ),
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(http_bearer),
    bearer_token: Optional[str] = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_session),
) -> User:
    """SSE-friendly auth dependency.

    Variant of `get_current_user` qui accepte le JWT via query param `?token=`
    en plus du header Authorization. Skip session_token validation et rate
    limiting (le SSE est read-only et déjà protégé par le check IDOR
    session.user_id == user.id en aval).
    """
    actual_token = None
    if credentials:
        actual_token = credentials.credentials
    elif bearer_token:
        actual_token = bearer_token
    elif token:
        actual_token = token

    if not actual_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "not_authenticated", "message": "Authentication required."},
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = verify_token(actual_token, token_type="access")
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "token_invalid", "message": "Invalid or expired token."},
            headers={"WWW-Authenticate": "Bearer"},
        )

    sub = payload.get("sub")
    if sub is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token payload")
    try:
        user_id = int(sub)
    except (ValueError, TypeError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token payload")

    user = await get_user_by_id(db, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    return user


async def _redis_pubsub_to_sse(redis_client, session_id: str):
    """Subscribe to ``voice:ctx:{session_id}`` and yield SSE-formatted events.

    Module-level so it is testable in isolation (no FastAPI app, no HTTP
    client). Yields :
      1. an initial ``connected`` event so the client knows the SSE is live ;
      2. one SSE record per pubsub ``message`` entry, formatted as
         ``event: <type>\\ndata: <json>\\n\\n`` ;
      3. terminates after ``ctx_complete`` with a 1-second grace period for
         any trailing event already in flight.

    Cleans up the pubsub on exit (unsubscribe + close), guarding both
    redis-py 5.x (``aclose``) and 4.x (``close``).
    """
    pubsub = redis_client.pubsub()
    channel = f"{PUBSUB_CHANNEL_PREFIX}{session_id}"
    await pubsub.subscribe(channel)
    try:
        # Initial heartbeat so the client knows the SSE pipe is live.
        yield f"event: connected\ndata: {json.dumps({'session_id': session_id})}\n\n"

        async for message in pubsub.listen():
            # Skip the subscribe ack and any non-message entries.
            if message.get("type") != "message":
                continue
            raw = message.get("data")
            if isinstance(raw, (bytes, bytearray)):
                raw = raw.decode("utf-8", errors="replace")
            try:
                event = json.loads(raw)
            except (TypeError, ValueError):
                logger.warning("Voice ctx stream: dropped malformed pubsub payload on %s", channel)
                continue
            event_type = event.get("type", "message")
            yield f"event: {event_type}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
            if event_type == "ctx_complete":
                # Grace period for any trailing event already in flight.
                await asyncio.sleep(1.0)
                break
    finally:
        try:
            await pubsub.unsubscribe(channel)
        except Exception as unsub_exc:  # noqa: BLE001 — unsub is best-effort
            logger.debug("Voice ctx stream unsubscribe failed for %s: %s", channel, unsub_exc)
        try:
            # redis-py 5.x exposes async ``aclose``; 4.x exposes sync ``close``.
            close_fn = getattr(pubsub, "aclose", None) or getattr(pubsub, "close", None)
            if close_fn is not None:
                result = close_fn()
                if asyncio.iscoroutine(result):
                    await result
        except Exception as close_exc:  # noqa: BLE001 — close is best-effort
            logger.debug("Voice ctx stream close failed for %s: %s", channel, close_exc)


@router.get("/context/stream")
async def stream_video_context(
    session_id: str,
    user: User = Depends(_get_user_for_sse),
    db: AsyncSession = Depends(get_session),
    redis=Depends(get_streaming_redis),
) -> StreamingResponse:
    """Server-Sent Events stream of progressive video context for a Quick
    Voice Call session.

    Subscribes to Redis pubsub channel ``voice:ctx:{session_id}`` and
    forwards every event as ``event: <type>\\ndata: <json>\\n\\n``. The
    stream terminates after a ``ctx_complete`` event is forwarded.

    Auth + IDOR :
      * 401 if no JWT (handled by `get_current_user`)
      * 404 if session does not exist
      * 403 if session.user_id != user.id (no info leak via 404 vs 403)

    Events emitted (per spec § c) :
      * connected        : {session_id}    (initial heartbeat)
      * transcript_chunk : {chunk_index, text, total_chunks}
      * analysis_partial : {section, content}
      * error            : {phase, message}
      * ctx_complete     : {final_digest_summary}
    """
    session = await _get_voice_session(session_id, db)
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Voice session not found")
    if session.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")

    if redis is None:
        # Streaming context requires Redis pubsub; fail loud so the side
        # panel can fall back to web_search-only mode (per spec risk table).
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Streaming context backend (Redis pubsub) is unavailable",
        )

    return StreamingResponse(
        _redis_pubsub_to_sse(redis, session_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            # Disable nginx/caddy buffering — SSE must flush immediately.
            "X-Accel-Buffering": "no",
        },
    )


# ── Spec #1, Task 7 — Rate limit for /transcripts/append ───────────────────
# 60 calls / minute per voice_session_id. The cap is generous: a single voice
# turn is short, but the frontend may emit several events per turn (interim,
# final, agent reply). The Redis TTL guarantees per-minute reset.
_transcript_append_counts: dict[str, int] = {}
_TRANSCRIPT_APPEND_MAX = 60
_TRANSCRIPT_APPEND_TTL = 60  # 1 minute


async def _increment_transcript_append_count(voice_session_id: str) -> int:
    """Increment and return the count of /transcripts/append calls for a session.

    Uses Redis INCR with TTL when available, falls back to the in-memory dict.
    """
    count = await _redis_incr_with_ttl(
        f"voice:transcript_append:{voice_session_id}",
        _TRANSCRIPT_APPEND_TTL,
    )
    if count is not None:
        return count

    current = _transcript_append_counts.get(voice_session_id, 0) + 1
    _transcript_append_counts[voice_session_id] = current
    return current


# ── Spec #1, Task 8 — Webhook reconciliation post-call ─────────────────────
# Drift threshold: a row is considered drifted (and gets UPDATEd) when the
# normalised character-length difference exceeds 10% of the longer string.
_RECONCILE_DRIFT_THRESHOLD = 0.10


def parse_transcript_canonical(transcript) -> list[dict]:
    """Parse the ElevenLabs canonical transcript payload into structured turns.

    Accepts:
      - str  → "User: ...\\nAI: ..." multi-line format (older payloads)
      - list → [{"role": "user", "message": "..."}, ...]   (newer payloads)
      - None or empty → []

    Returns: ``[{"speaker": "user"|"agent", "content": str}, ...]``
    """
    if not transcript:
        return []

    # ── Newer ElevenLabs payloads ship the transcript as a list of dicts ──
    if isinstance(transcript, list):
        out: list[dict] = []
        for item in transcript:
            if not isinstance(item, dict):
                continue
            role = (item.get("role") or item.get("speaker") or "").lower()
            content = (item.get("message") or item.get("content") or "").strip()
            if not content:
                continue
            speaker = "agent" if role in ("agent", "assistant", "ai") else "user"
            out.append({"speaker": speaker, "content": content})
        return out

    if not isinstance(transcript, str):
        return []

    if not transcript.strip():
        return []

    # ── Legacy text format: 'User:' / 'AI:' / 'Assistant:' line prefixes ──
    out: list[dict] = []
    for raw_line in transcript.splitlines():
        line = raw_line.strip()
        if not line or ":" not in line:
            continue
        prefix, _, content = line.partition(":")
        prefix_norm = prefix.strip().lower()
        content = content.strip()
        if not content:
            continue
        if prefix_norm in ("ai", "assistant", "agent"):
            speaker = "agent"
        elif prefix_norm in ("user", "human"):
            speaker = "user"
        else:
            continue  # Unknown prefix → skip rather than misclassify.
        out.append({"speaker": speaker, "content": content})
    return out


def _content_drift_above_threshold(a: str, b: str) -> bool:
    """Return True iff the two strings differ enough to warrant an UPDATE.

    Heuristic (deliberately simple): normalised character-length difference
    above 10% of the longer string.
    """
    if a == b:
        return False
    longer = max(len(a), len(b))
    if longer == 0:
        return False
    diff = abs(len(a) - len(b))
    return (diff / longer) > _RECONCILE_DRIFT_THRESHOLD


async def reconcile_voice_transcript(
    db,
    *,
    voice_session_id: str,
    user_id: int,
    summary_id: int | None,
    canonical_turns: list[dict],
) -> dict:
    """Reconcile the canonical transcript with already-persisted rows.

    Strategy (positional alignment):
      - INSERT any canonical turn beyond what was persisted live.
      - UPDATE in-place when content drift exceeds the threshold.
      - Otherwise: leave the row as-is (no spurious writes).

    Returns ``{"inserted": int, "updated": int}``.
    """
    if not canonical_turns:
        return {"inserted": 0, "updated": 0}

    from db.database import ChatMessage

    result = await db.execute(
        select(ChatMessage)
        .where(ChatMessage.voice_session_id == voice_session_id)
        .order_by(
            ChatMessage.time_in_call_secs.asc().nulls_last()
            if hasattr(ChatMessage.time_in_call_secs, "asc")
            else ChatMessage.time_in_call_secs,
            ChatMessage.created_at.asc(),
        )
    )
    existing = list(result.scalars().all())

    inserted = 0
    updated = 0

    for idx, turn in enumerate(canonical_turns):
        speaker = turn.get("speaker", "user")
        content = (turn.get("content") or "").strip()
        if not content:
            continue

        if idx < len(existing):
            row = existing[idx]
            if _content_drift_above_threshold(row.content or "", content):
                row.content = content
                row.voice_speaker = speaker
                row.role = "user" if speaker == "user" else "assistant"
                updated += 1
        else:
            db.add(
                ChatMessage(
                    user_id=user_id,
                    summary_id=summary_id,
                    role="user" if speaker == "user" else "assistant",
                    content=content,
                    source="voice",
                    voice_session_id=voice_session_id,
                    voice_speaker=speaker,
                    time_in_call_secs=None,  # canonical does not carry timing
                )
            )
            inserted += 1

    if inserted or updated:
        try:
            await db.commit()
        except Exception as exc:
            logger.warning(
                "reconcile_voice_transcript: commit failed (non-fatal)",
                extra={
                    "voice_session_id": voice_session_id,
                    "inserted": inserted,
                    "updated": updated,
                    "error": str(exc),
                },
            )
            try:
                await db.rollback()
            except Exception:
                pass

    return {"inserted": inserted, "updated": updated}


# ── Spec #1, Task 6 — Chat history injection into voice system_prompt ──────
# v4.0 : élargi pour donner plus de continuité conversationnelle au voice agent.
#   max 20 messages, max 600 chars per message → ~12 KB block worst case.
_CHAT_HISTORY_MAX_MESSAGES = 20
_CHAT_HISTORY_MAX_CHARS_PER_MSG = 600


# DEPRECATED — replaced by voice.context_builder.build_unified_context_block
# (cf. spec 2026-04-29-merge-voice-chat-context-design, Task 6).
# Kept here for the moment so that any remaining caller — and the existing
# test in tests/voice/test_voice_session_streaming.py that asserts the block
# format — keeps working until the follow-up cleanup PR removes it. The live
# call site in create_voice_session now goes through the unified builder.
def _build_chat_history_block_for_voice(history_msgs: list[dict], language: str = "fr") -> str:
    """Format the recent text-chat history as a block injectable into the
    voice agent's system prompt.

    The block lets the voice agent continue an in-progress text conversation
    instead of starting fresh ("Spec #1, Task 6 — chat history injection").

    Voice rows (``msg.get("source") == "voice"``) are skipped because they
    are already reflected in the active voice session — re-injecting them
    would duplicate context. When ``source`` is missing (legacy rows), the
    row is kept (defensive default before Task 9 backfills the column).

    Returns "" when there are no usable rows so callers can `+= block` safely.
    """
    if not history_msgs:
        return ""

    # Keep the last N messages only (chronological order — list assumed sorted
    # oldest → newest by chat.service.get_chat_history's `reversed(...)`).
    trimmed = history_msgs[-_CHAT_HISTORY_MAX_MESSAGES:]

    # Drop voice rows: they belong to the active voice session, not the
    # text-chat continuity we're re-injecting (Spec #1, Task 6 + Task 9).
    trimmed = [m for m in trimmed if m.get("source") != "voice"]
    if not trimmed:
        return ""

    if language == "en":
        header = "## Recent text chat history\n"
        user_label = "User"
        assistant_label = "You"
        footer = "\nContinue this conversation in the same vein.\n"
    else:
        header = "## Historique récent du chat texte\n"
        user_label = "Utilisateur"
        assistant_label = "Toi"
        footer = "\nContinue dans la lignée de cette conversation.\n"

    lines: list[str] = [header]
    for msg in trimmed:
        role = msg.get("role", "user")
        content = (msg.get("content") or "").strip()
        if not content:
            continue
        if len(content) > _CHAT_HISTORY_MAX_CHARS_PER_MSG:
            content = content[: _CHAT_HISTORY_MAX_CHARS_PER_MSG - 1] + "…"
        label = assistant_label if role == "assistant" else user_label
        lines.append(f"- {label}: {content}")
    lines.append(footer)
    return "\n".join(lines)


async def record_web_search_usage(
    db: AsyncSession,
    *,
    user_id: int,
    summary_id: int,
    source: str,
    query: str,
) -> None:
    """Track a successful web_search invocation in WebSearchUsage.

    Mirrors the chat router pattern (see videos/service.py:increment_web_search_usage)
    and adds a structured log line so we can attribute calls to voice vs chat.
    """
    from videos.service import increment_web_search_usage

    try:
        await increment_web_search_usage(db, user_id)
    except Exception as exc:
        logger.warning(
            "record_web_search_usage failed",
            extra={
                "user_id": user_id,
                "summary_id": summary_id,
                "source": source,
                "error": str(exc),
            },
        )

    logger.info(
        "web_search_usage_recorded",
        extra={
            "user_id": user_id,
            "summary_id": summary_id,
            "source": source,
            "query": query[:200],
        },
    )


async def _check_monthly_web_quota(db: AsyncSession, user_id: int) -> tuple[bool, int, int]:
    """Check the shared monthly web_search quota (chat + voice).

    Returns (can_search, used, limit). On any DB error, fails open (True, 0, -1)
    so a transient hiccup doesn't break a live voice session.
    """
    try:
        from chat.service import check_web_search_quota

        return await check_web_search_quota(db, user_id)
    except Exception as exc:
        logger.warning(
            "monthly web_search quota check failed — failing open",
            extra={"user_id": user_id, "error": str(exc)},
        )
        return True, 0, -1


async def _read_tool_call(request: Request, id_field: str) -> tuple[str, dict, str]:
    """Return (Bearer token, JSON body, resource id) of an ElevenLabs tool call.

    Raises 401 when the token or the id is missing, 400 when the body is not
    a JSON object.
    """
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "missing_auth", "message": "Missing or invalid Authorization header."},
        )
    token = auth_header.removeprefix("Bearer ").strip()
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "missing_auth", "message": "Empty Bearer token."},
        )

    try:
        body = await request.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "invalid_body", "message": "Request body must be a JSON object."},
        )

    params = body.get("parameters")
    resource_id = body.get(id_field) or (params.get(id_field) if isinstance(params, dict) else None)
    if not resource_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": f"missing_{id_field}", "message": f"No {id_field} in request body."},
        )
    return token, body, str(resource_id).strip()


async def verify_tool_request(request: Request, db: AsyncSession) -> tuple[Summary, dict]:
    """Verify an ElevenLabs tool webhook request.

    Checks:
    1. Authorization header is present with a Bearer token.
    2. The request body contains a summary_id.
    3. The Bearer token is the signed tool token issued for that summary_id
       when the agent was created (see voice/tool_tokens.py). The summary_id
       alone is a guessable integer and is no longer accepted.
    4. The summary exists in the database.

    Returns (Summary, parsed_body) or raises HTTPException 401/404.
    """
    token, body, summary_id = await _read_tool_call(request, "summary_id")

    # 3. Token must be signed for this summary_id
    if not verify_tool_token(token, KIND_SUMMARY, summary_id):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "token_mismatch", "message": "Invalid tool token for this summary_id."},
        )

    # 4. Summary must exist in DB
    result = await db.execute(select(Summary).where(Summary.id == int(summary_id)))
    summary = result.scalar_one_or_none()
    if not summary:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "summary_not_found", "message": "Summary not found."},
        )

    return summary, body


async def verify_debate_tool_request(request: Request, db: AsyncSession) -> tuple[DebateAnalysis, dict]:
    """Verify an ElevenLabs webhook request targeting a DebateAnalysis.

    Same contract as verify_tool_request but for signed debate tokens.
    """
    token, body, debate_id = await _read_tool_call(request, "debate_id")

    if not verify_tool_token(token, KIND_DEBATE, debate_id):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "token_mismatch", "message": "Invalid tool token for this debate_id."},
        )

    result = await db.execute(select(DebateAnalysis).where(DebateAnalysis.id == int(debate_id)))
    debate = result.scalar_one_or_none()
    if not debate:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "debate_not_found", "message": "Debate not found."},
        )

    return debate, body


async def verify_companion_tool_request(request: Request, db: AsyncSession) -> tuple[VoiceSession, dict]:
    """Verify an ElevenLabs tool webhook request for COMPANION agent (no summary_id).

    Bearer token = voice_session.id. Body must include voice_session_id matching.
    """
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "missing_auth", "message": "Missing or invalid Authorization header."},
        )
    token = auth_header.removeprefix("Bearer ").strip()
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "missing_auth", "message": "Empty Bearer token."},
        )

    body = await request.json()
    voice_session_id = body.get("voice_session_id") or body.get("parameters", {}).get("voice_session_id")
    if not voice_session_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "missing_voice_session_id", "message": "No voice_session_id in body."},
        )

    if str(voice_session_id) != str(token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "token_mismatch", "message": "Bearer token does not match voice_session_id."},
        )

    result = await db.execute(select(VoiceSession).where(VoiceSession.id == voice_session_id))
    voice_session = result.scalar_one_or_none()
    if not voice_session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "voice_session_not_found", "message": "Voice session not found."},
        )

    return voice_session, body


class AddonCheckoutRequest(BaseModel):
    pack_id: str


# ═══════════════════════════════════════════════════════════════════════════════
# GET /quota — Voice quota info
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("/quota", response_model=VoiceQuotaResponse)
async def get_voice_quota(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
):
    """Return voice chat quota information for the current user."""
    quota_info = await get_voice_quota_info(current_user.id, current_user.plan or "free", db)
    return quota_info


# ═══════════════════════════════════════════════════════════════════════════════
# GET /preferences — Get user voice preferences
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("/preferences", response_model=VoicePreferencesResponse)
async def get_voice_preferences(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
):
    """Return the current user's voice preferences (speed, voice, model, etc.)."""
    from voice.preferences import get_user_voice_preferences

    prefs = await get_user_voice_preferences(current_user.id, db)
    return VoicePreferencesResponse(
        voice_id=prefs.voice_id,
        voice_name=prefs.voice_name,
        speed=prefs.speed,
        stability=prefs.stability,
        similarity_boost=prefs.similarity_boost,
        style=prefs.style,
        use_speaker_boost=prefs.use_speaker_boost,
        tts_model=prefs.tts_model,
        voice_chat_model=prefs.voice_chat_model,
        language=prefs.language,
        gender=prefs.gender,
        input_mode=prefs.input_mode,
        ptt_key=prefs.ptt_key,
        interruptions_enabled=prefs.interruptions_enabled,
        turn_eagerness=prefs.turn_eagerness,
        voice_chat_speed_preset=prefs.voice_chat_speed_preset,
        turn_timeout=prefs.turn_timeout,
        soft_timeout_seconds=prefs.soft_timeout_seconds,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# PUT /preferences — Update user voice preferences
# ═══════════════════════════════════════════════════════════════════════════════


@router.put("/preferences", response_model=VoicePreferencesResponse)
async def update_voice_preferences(
    request: VoicePreferencesRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
):
    """Update the current user's voice preferences. Only provided fields are updated."""
    from voice.preferences import get_user_voice_preferences, save_user_voice_preferences, CATALOG_VOICE_IDS

    # Load current preferences
    prefs = await get_user_voice_preferences(current_user.id, db)

    # Validate voice_id against catalog if provided
    if request.voice_id is not None and request.voice_id not in CATALOG_VOICE_IDS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "invalid_voice_id",
                "message": "Voice ID inconnu. Utilisez GET /api/voice/catalog pour la liste.",
            },
        )

    # Apply only non-None fields (partial update)
    update_data = request.model_dump(exclude_none=True)
    for field_name, value in update_data.items():
        setattr(prefs, field_name, value)

    # Save
    await save_user_voice_preferences(current_user.id, prefs, db)

    logger.info(
        "Voice preferences updated",
        extra={
            "user_id": current_user.id,
            "updated_fields": list(update_data.keys()),
        },
    )

    return VoicePreferencesResponse(
        voice_id=prefs.voice_id,
        voice_name=prefs.voice_name,
        speed=prefs.speed,
        stability=prefs.stability,
        similarity_boost=prefs.similarity_boost,
        style=prefs.style,
        use_speaker_boost=prefs.use_speaker_boost,
        tts_model=prefs.tts_model,
        voice_chat_model=prefs.voice_chat_model,
        language=prefs.language,
        gender=prefs.gender,
        input_mode=prefs.input_mode,
        ptt_key=prefs.ptt_key,
        interruptions_enabled=prefs.interruptions_enabled,
        turn_eagerness=prefs.turn_eagerness,
        voice_chat_speed_preset=prefs.voice_chat_speed_preset,
        turn_timeout=prefs.turn_timeout,
        soft_timeout_seconds=prefs.soft_timeout_seconds,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# GET /catalog — Voice catalog (available voices + speed presets + models)
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("/catalog", response_model=VoiceCatalogResponse)
async def get_voice_catalog():
    """Return the full ElevenLabs voice catalog, speed presets, and available models."""
    from voice.preferences import VOICE_CATALOG, SPEED_PRESETS, VOICE_CHAT_SPEED_PRESETS

    voices = [VoiceCatalogEntry(**v) for v in VOICE_CATALOG]

    models = [
        {
            "id": "eleven_multilingual_v2",
            "name": "Multilingual v2",
            "description_fr": "Qualité maximale — toutes les langues",
            "description_en": "Highest quality — all languages",
            "latency": "high",
            "recommended_for": "tts",
        },
        {
            "id": "eleven_flash_v2_5",
            "name": "Flash v2.5",
            "description_fr": "Équilibré — bonne qualité, faible latence",
            "description_en": "Balanced — good quality, low latency",
            "latency": "low",
            "recommended_for": "voice_chat",
        },
        {
            "id": "eleven_turbo_v2_5",
            "name": "Turbo v2.5",
            "description_fr": "Ultra-rapide — ~300ms, idéal voice chat",
            "description_en": "Ultra-fast — ~300ms, ideal for voice chat",
            "latency": "lowest",
            "recommended_for": "voice_chat",
        },
    ]

    return VoiceCatalogResponse(
        voices=voices,
        speed_presets=SPEED_PRESETS,
        voice_chat_speed_presets=VOICE_CHAT_SPEED_PRESETS,
        models=models,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# POST /session — Create a voice session
# ═══════════════════════════════════════════════════════════════════════════════


async def _run_main_analysis_for_video(
    url: str,
    video_id: str,
    lang: str,
    user_id: int,
    user_plan: str,
) -> None:
    """Trigger the main analysis pipeline for a Quick Voice Call session.

    Used by both the mobile V3 path (``video_url`` entry point) and the V1
    extension path when no Summary is cached for the YouTube ``video_id``.

    Wraps ``videos/router._analyze_video_background_v6`` with sane defaults so
    a Summary row eventually gets ``full_digest`` populated. The orchestrator's
    ``run_for_video`` polls by ``(video_id, user_id) DESC`` and picks up the
    freshest row.

    Credit reservation is intentionally bypassed here: the v6 pipeline is
    invoked without a prior reservation, which the function tolerates (it
    only releases credits when ``SECURITY_AVAILABLE`` and a reservation
    exists).
    """
    try:
        from videos.router import _analyze_video_background_v6

        task_id = f"voice_{uuid.uuid4()}"
        platform = "tiktok" if "tiktok.com" in url else "youtube"
        await _analyze_video_background_v6(
            task_id=task_id,
            video_id=video_id,
            url=url,
            mode="standard",
            category=None,
            lang=lang,
            model="mistral-small-2603",
            user_id=user_id,
            user_plan=user_plan,
            credit_cost=0,  # No reservation made — pipeline tolerates this.
            deep_research=False,
            platform=platform,
        )
    except Exception as exc:  # noqa: BLE001 — best-effort, voice still works
        logger.exception(
            "Quick Voice Call: main analysis pipeline failed (non-fatal)",
            extra={
                "url": url[:80],
                "video_id": video_id,
                "user_id": user_id,
                "error": str(exc),
            },
        )


# L'essai gratuit (3 min) n'est décompté qu'à la réception du webhook de fin
# d'appel : sans verrou, un compte pouvait ouvrir plusieurs appels d'essai en
# parallèle avant que le premier soit compté. Un seul essai à la fois, le
# temps de l'appel plus une marge pour le webhook.
VOICE_TRIAL_SLOT_SECONDS = int(FREE_TRIAL_MINUTES * 60) + 30


async def _claim_voice_trial_slot(redis, user_id: int) -> None:
    """Refuse (429) un second appel d'essai tant que le premier peut être en cours."""
    key = f"voice:trial_inflight:{user_id}"
    try:
        claimed = await redis.set(key, "1", nx=True, ex=VOICE_TRIAL_SLOT_SECONDS)
    except Exception as exc:  # noqa: BLE001 — Redis absent : on ne bloque pas l'essai
        logger.warning("Voice trial slot unavailable (Redis): %s", exc)
        return
    if claimed:
        return
    retry_after = VOICE_TRIAL_SLOT_SECONDS
    try:
        ttl = await redis.ttl(key)
        if isinstance(ttl, int) and ttl > 0:
            retry_after = ttl
    except Exception:  # noqa: BLE001
        pass
    raise HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail={
            "code": "voice_trial_in_progress",
            "message": "Ton essai vocal est déjà en cours. Réessaie dans quelques minutes.",
            "retry_after": retry_after,
        },
        headers={"Retry-After": str(retry_after)},
    )


async def _release_voice_trial_slot(redis, user_id: int) -> None:
    """Libère le verrou d'essai quand la session n'a pas pu être créée."""
    try:
        await redis.delete(f"voice:trial_inflight:{user_id}")
    except Exception as exc:  # noqa: BLE001
        logger.warning("Voice trial slot release failed (Redis): %s", exc)


_EAGERNESS_LABELS = {"low": "patient", "medium": "normal", "high": "eager"}
_EAGERNESS_VALUES = ("patient", "normal", "eager")


def _turn_eagerness(value: object) -> str:
    """User responsiveness preference → ElevenLabs turn_eagerness enum.

    Preferences store a 0–1 slider (0.5 by default) or a legacy label. The
    default answers fast ("eager"); only an explicitly lowered slider makes
    the agent wait longer before taking its turn.
    """
    if isinstance(value, str):
        label = _EAGERNESS_LABELS.get(value, value)
        return label if label in _EAGERNESS_VALUES else "eager"
    try:
        level = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return "eager"
    if level >= 0.5:
        return "eager"
    if level >= 0.25:
        return "normal"
    return "patient"


def _call_duration_cap_seconds(quota_info: dict, plan_limits: dict, *, is_streaming: bool) -> int:
    """Longest call the agent may hold, passed to ElevenLabs as max_duration_seconds.

    The client timer only displays time, so the cap must live on the agent:
    the remaining quota seconds, further bounded for classic voice chat by the
    plan's per-session maximum. Quick Voice Call has no per-session limit in
    its quota model (VOICE_LIMITS is the legacy table and has no Expert entry).
    """
    remaining = int(quota_info.get("seconds_remaining", 0) or 0)
    if not is_streaming:
        per_session = int(plan_limits.get("max_session_minutes", 0) or 0) * 60
        if per_session > 0:
            remaining = min(remaining, per_session)
    return remaining


@router.post("/session", response_model=VoiceSessionResponse)
async def create_voice_session(
    request: VoiceSessionRequest,
    response: Response = None,  # type: ignore[assignment] # FastAPI injects automatically; default keeps unit tests calling create_voice_session() directly working
    background_tasks: BackgroundTasks = None,  # type: ignore[assignment]
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
    redis=Depends(get_streaming_redis),
):
    """Create a new voice chat session linked to a video analysis.

    Supports multiple agent types: explorer, tutor, debate_moderator, quiz_coach, onboarding.
    Agent type determines the system prompt, tools, and voice style.

    Quick Voice Call (V1) — when ``request.is_streaming=True``:
      * ``video_id`` is required (the YouTube ID being explored).
      * Voice quota uses the A+D strict matrix (Free 1-shot trial / Pro CTA
        upgrade / Expert 30 min monthly) instead of the legacy seconds counter.
      * The streaming orchestrator is launched as a background task to push
        transcript + analysis events onto the Redis pubsub channel
        ``voice:ctx:{session_id}``.
    """
    plan = current_user.plan or "free"

    # ── Admin bypass — skip all plan/quota checks ────────────────────────
    from core.config import ADMIN_CONFIG

    admin_email = ADMIN_CONFIG.get("ADMIN_EMAIL", "").lower()
    is_admin = current_user.is_admin or (current_user.email or "").lower() == admin_email

    # ── Resolve agent configuration ──────────────────────────────────────
    agent_config = get_agent_config(request.agent_type)

    # ── Quick Voice Call mobile V3 — video_url entry point ──────────────
    # When the client posts ``video_url`` (mobile/web), we resolve it to
    # ``(platform, video_id)``, persist a Summary placeholder, kick off the
    # main analysis pipeline in background, and then fall through to the
    # V1 streaming flow by promoting the request to ``is_streaming=True``
    # with ``video_id`` populated. The ``summary_id`` returned in the
    # response lets the mobile client deep-link to ``/analysis/[id]`` once
    # the call ends.
    v3_url_path = False
    v3_summary: Optional[Summary] = None
    if request.video_url is not None:
        try:
            v3_platform, v3_video_id = parse_video_url(request.video_url)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": "invalid_video_url",
                    "message": str(exc),
                },
            )

        # Promote to streaming session for the rest of the handler.
        request.is_streaming = True
        request.video_id = v3_video_id
        v3_url_path = True

    # ── Quick Voice Call (V1) — streaming session quota branch ──────────
    streaming_quota = None
    if request.is_streaming:
        # Emergency kill switch — refuse new streaming sessions but keep admin
        # access so the team can debug or finish the call in flight.
        from core.config import VOICE_CALL_DISABLED

        if VOICE_CALL_DISABLED and not is_admin:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "code": "voice_call_disabled",
                    "message": "Quick Voice Call est temporairement indisponible. Réessaie dans quelques minutes.",
                },
            )

        if not request.video_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": "video_id_required",
                    "message": "video_id required for streaming sessions",
                },
            )
        if not is_admin:
            streaming_quota = await check_voice_quota_streaming(current_user, db)
            if not streaming_quota.allowed:
                raise HTTPException(
                    status_code=status.HTTP_402_PAYMENT_REQUIRED,
                    detail={
                        "code": "voice_quota_blocked",
                        "reason": streaming_quota.reason,
                        "cta": streaming_quota.cta,
                        "message": (
                            "Voice call not available on your plan."
                            if streaming_quota.reason == "pro_no_voice"
                            else "Voice trial already used — upgrade to continue."
                            if streaming_quota.reason == "trial_used"
                            else "Monthly voice quota exhausted."
                        ),
                    },
                )

    # Check plan minimum for this agent type — skip for streaming because
    # the A+D quota above already enforced plan gating with a structured 402.
    if not is_admin and not request.is_streaming:
        plan_order = {
            "free": 0,
            "etudiant": 1,
            "starter": 1,
            "student": 1,  # Legacy aliases → pro
            "pro": 1,
            "equipe": 1,
            "team": 1,
            "unlimited": 1,  # Legacy aliases → pro
            "expert": 1,  # Maps to pro
        }
        user_plan_level = plan_order.get(plan, 0)
        required_level = plan_order.get(agent_config.plan_minimum, 0)
        if user_plan_level < required_level:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "agent_plan_required",
                    "message": f"L'agent '{agent_config.display_name_fr}' nécessite le plan {agent_config.plan_minimum}+.",
                    "action": "upgrade",
                    "required_plan": agent_config.plan_minimum,
                },
            )

    # Check plan has voice enabled — skip for streaming sessions which use
    # the new A+D quota model (legacy VOICE_LIMITS doesn't know about the
    # Free 1-shot trial).
    plan_limits = VOICE_LIMITS.get(plan, VOICE_LIMITS.get("free", {}))
    if not is_admin and not request.is_streaming:
        if not plan_limits.get("enabled", False):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "voice_not_available",
                    "message": "Voice chat is not available on your current plan.",
                    "action": "upgrade",
                },
            )

    # ── Verify summary ownership (skip for onboarding which has no summary) ──
    summary = None
    if agent_config.requires_summary:
        if not request.summary_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": "summary_required",
                    "message": f"L'agent '{agent_config.display_name_fr}' nécessite un summary_id.",
                },
            )
        result = await db.execute(
            select(Summary).where(
                Summary.id == request.summary_id,
                Summary.user_id == current_user.id,
            )
        )
        summary = result.scalar_one_or_none()
        if not summary:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "code": "summary_not_found",
                    "message": "Analysis not found or does not belong to you.",
                },
            )

    # Verify debate ownership (for agents requiring a debate)
    debate = None
    if getattr(agent_config, "requires_debate", False):
        if not request.debate_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": "debate_required",
                    "message": f"L'agent '{agent_config.display_name_fr}' nécessite un debate_id.",
                },
            )
        result = await db.execute(
            select(DebateAnalysis).where(
                DebateAnalysis.id == request.debate_id,
                DebateAnalysis.user_id == current_user.id,
            )
        )
        debate = result.scalar_one_or_none()
        if not debate:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "code": "debate_not_found",
                    "message": "Debate not found or does not belong to you.",
                },
            )

    # Check voice quota — legacy seconds counter for non-streaming sessions
    # only; streaming sessions are gated above by check_voice_quota_streaming.
    if request.is_streaming:
        quota_info = {
            "can_use": True,
            "seconds_remaining": int((streaming_quota.max_minutes if streaming_quota else 30.0) * 60),
            "seconds_used": 0,
            "seconds_limit": int((streaming_quota.max_minutes if streaming_quota else 30.0) * 60),
            "bonus_seconds": 0,
            "warning_level": None,
        }
    else:
        quota_info = await check_voice_quota(current_user.id, plan, db)
        if not quota_info["can_use"]:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail={
                    "code": "voice_quota_exceeded",
                    "message": "Voice chat quota exceeded for today.",
                    **quota_info,
                },
            )

    # ── Quick Voice Call mobile V3 — create Summary placeholder ─────────
    # The placeholder lets the mobile client deep-link to ``/analysis/[id]``
    # while the main analysis pipeline (videos/router._analyze_video_background_v6)
    # populates ``full_digest`` on a fresh row. The orchestrator's
    # ``run_for_video`` polls by (video_id, user_id) DESC, so it will pick up
    # whichever row gets ``full_digest`` first — usually the v6 pipeline's row.
    if v3_url_path:
        v3_summary = Summary(
            user_id=current_user.id,
            video_id=v3_video_id,
            video_title=f"[En cours] {v3_platform.upper()} {v3_video_id}",
            video_url=request.video_url,
            platform=v3_platform,
            mode="standard",
            lang=request.language or "fr",
        )
        db.add(v3_summary)
        await db.commit()
        await db.refresh(v3_summary)
        logger.info(
            "Quick Voice Call mobile V3: Summary placeholder created",
            extra={
                "user_id": current_user.id,
                "summary_id": v3_summary.id,
                "video_id": v3_video_id,
                "platform": v3_platform,
            },
        )

    # ── Quick Voice Call (V1) — create Summary placeholder ───────────────
    # When the extension launches a Quick Voice Call on YouTube, the V1
    # path (``video_id`` set, ``video_url`` absent) must surface the video
    # in the user's history right away — exactly like the V3 mobile path
    # does for Summary deep-linking. Without this, the auto-analysis
    # pipeline (Mistral) creates the row asynchronously and the video is
    # invisible from web/mobile/extension history until ``full_digest``
    # lands. We pre-create a placeholder if (and only if) no Summary
    # already exists for ``(video_id, user_id)`` so we don't shadow a
    # cached analysis the orchestrator could re-use.
    v1_summary: Optional[Summary] = None
    if request.is_streaming and request.video_id and not v3_url_path:
        existing_summary_result = await db.execute(
            select(Summary)
            .where(Summary.user_id == current_user.id)
            .where(Summary.video_id == request.video_id)
            .order_by(Summary.id.desc())
            .limit(1)
        )
        existing_summary = existing_summary_result.scalar_one_or_none()
        if existing_summary is None:
            v1_video_title = (
                _sanitize_video_title(request.video_title)
                if request.video_title
                else f"[En cours] YT {request.video_id}"
            )
            v1_summary = Summary(
                user_id=current_user.id,
                video_id=request.video_id,
                video_title=v1_video_title,
                video_url=f"https://www.youtube.com/watch?v={request.video_id}",
                platform="youtube",
                mode="standard",
                lang=request.language or "fr",
            )
            db.add(v1_summary)
            await db.commit()
            await db.refresh(v1_summary)
            logger.info(
                "Quick Voice Call V1: Summary placeholder created",
                extra={
                    "user_id": current_user.id,
                    "summary_id": v1_summary.id,
                    "video_id": request.video_id,
                },
            )

    # Essai gratuit : un seul appel à la fois. Pris après toutes les
    # validations, libéré si ElevenLabs refuse la session (plus bas).
    trial_slot_claimed = False
    if streaming_quota is not None and streaming_quota.is_trial:
        await _claim_voice_trial_slot(redis, current_user.id)
        trial_slot_claimed = True

    # Create voice session in DB
    voice_session = VoiceSession(
        user_id=current_user.id,
        summary_id=(
            v3_summary.id if v3_summary is not None else v1_summary.id if v1_summary is not None else request.summary_id
        ),
        debate_id=request.debate_id,
        agent_type=agent_config.agent_type,
        is_streaming_session=bool(request.is_streaming),
        status="pending",
        started_at=datetime.utcnow(),
    )
    db.add(voice_session)
    await db.commit()
    await db.refresh(voice_session)

    logger.info(
        "Voice session created",
        extra={
            "user_id": current_user.id,
            "summary_id": request.summary_id,
            "session_id": voice_session.id,
            "is_streaming": bool(request.is_streaming),
        },
    )

    # ── Quick Voice Call (V1/V3) — launch streaming orchestrator ────────
    # Background task fans out transcript + Mistral analysis events on
    # voice:ctx:{session_id} for the SSE endpoint to forward. V3 (mobile
    # video_url path) wires real V3 fetchers; V1 (extension video_id path)
    # uses the default no-op orchestrator and lets the agent fall back to
    # web_search.
    if request.is_streaming and request.video_id and background_tasks is not None and redis is not None:
        if v3_url_path:
            # V3 mobile path: orchestrator pulls real transcript + analysis.
            # ``fetch_for_video_url`` accepts the full URL; the analysis
            # fetchers query Summary by canonical video_id, so we wrap them
            # to receive the URL and parse it back internally.
            assert v3_video_id is not None  # set above when v3_url_path=True

            _v3_video_id = v3_video_id  # capture in closure (request mutates)

            async def _v3_run_analysis(_video_url_arg: str, user_id: int) -> dict:
                return await run_for_video(_v3_video_id, user_id)

            async def _v3_final_digest(_video_url_arg: str, user_id: int) -> str:
                return await final_digest_for_video(_v3_video_id, user_id)

            orchestrator = StreamingOrchestrator(
                redis=redis,
                fetch_transcript=fetch_for_video_url,
                run_analysis=_v3_run_analysis,
                final_digest=_v3_final_digest,
            )
            # Pass video_url so fetch_for_video_url can dispatch by platform.
            background_tasks.add_task(
                orchestrator.run,
                session_id=voice_session.id,
                video_id=request.video_url,
                user_id=current_user.id,
            )
            # Trigger the main analysis pipeline so Summary.full_digest gets
            # populated and the orchestrator's polling fetchers eventually
            # see something to publish as ``analysis_partial`` events.
            background_tasks.add_task(
                _run_main_analysis_for_video,
                url=request.video_url,
                video_id=v3_video_id,
                lang=request.language or "fr",
                user_id=current_user.id,
                user_plan=plan,
            )
            logger.info(
                "Quick Voice Call mobile V3 orchestrator scheduled",
                extra={
                    "session_id": voice_session.id,
                    "video_url": request.video_url,
                    "video_id": v3_video_id,
                    "summary_id": v3_summary.id if v3_summary else None,
                    "user_id": current_user.id,
                },
            )
        else:
            # V1 extension path. Two sub-branches:
            #   (a) Cache hit OR free plan → ``create_production_orchestrator``
            #       reads the cached Summary (no Mistral spend, no auto-analysis).
            #   (b) Cache miss AND plan != free → fire the main analysis pipeline
            #       in background and use the V3-style polling fetchers
            #       (``run_for_video`` / ``final_digest_for_video``) so the
            #       agent gets a real ``analysis_partial`` stream as the Mistral
            #       sections land in the DB. Free is excluded to avoid burning
            #       Mistral tokens outside the explicit "Analyser" funnel.
            cached_analysis_result = await db.execute(
                select(Summary)
                .where(Summary.video_id == request.video_id)
                .where(Summary.full_digest.is_not(None))
                .order_by(Summary.id.desc())
                .limit(1)
            )
            has_cached_analysis = cached_analysis_result.scalar_one_or_none() is not None

            should_auto_analyze = (not has_cached_analysis) and plan != "free"

            if should_auto_analyze:
                # Reconstruct YouTube URL — V1 extension only sees YouTube IDs.
                youtube_url = f"https://www.youtube.com/watch?v={request.video_id}"
                background_tasks.add_task(
                    _run_main_analysis_for_video,
                    url=youtube_url,
                    video_id=request.video_id,
                    lang=request.language or "fr",
                    user_id=current_user.id,
                    user_plan=plan,
                )

                # Capture video_id for closures so the orchestrator's run() can
                # pass any string as the first arg (it's the same video_id here,
                # but the closure keeps the signature compatible with V3's URL).
                _v1_video_id = request.video_id

                async def _v1_run_analysis(_video_arg: str, user_id: int) -> dict:
                    return await run_for_video(_v1_video_id, user_id)

                async def _v1_final_digest(_video_arg: str, user_id: int) -> str:
                    return await final_digest_for_video(_v1_video_id, user_id)

                # Reuse the V1 transcript fetcher (video_id-based, ultra_resilient
                # chain) — it already works with the bare YouTube ID.
                from voice.streaming_orchestrator import _make_transcript_fetcher

                orchestrator = StreamingOrchestrator(
                    redis=redis,
                    fetch_transcript=_make_transcript_fetcher(),
                    run_analysis=_v1_run_analysis,
                    final_digest=_v1_final_digest,
                )
                background_tasks.add_task(
                    orchestrator.run,
                    session_id=voice_session.id,
                    video_id=request.video_id,
                    user_id=current_user.id,
                )
                logger.info(
                    "Quick Voice Call V1 orchestrator scheduled (auto-analysis)",
                    extra={
                        "session_id": voice_session.id,
                        "video_id": request.video_id,
                        "user_id": current_user.id,
                        "plan": plan,
                    },
                )
            else:
                orchestrator = create_production_orchestrator(redis=redis)
                background_tasks.add_task(
                    orchestrator.run,
                    session_id=voice_session.id,
                    video_id=request.video_id,
                    user_id=current_user.id,
                )
                logger.info(
                    "Quick Voice Call V1 orchestrator scheduled",
                    extra={
                        "session_id": voice_session.id,
                        "video_id": request.video_id,
                        "user_id": current_user.id,
                        "plan": plan,
                        "has_cached_analysis": has_cached_analysis,
                    },
                )

    # Generate signed URL via ElevenLabs Conversational AI API
    try:
        language = request.language or "fr"

        # ── Build context depending on agent type ────────────────────────
        context_block = ""
        rich_ctx = None
        debate_ctx = None

        if debate:
            from voice.debate_context import build_debate_rich_context, MAX_CONTEXT_DEBATE_VOICE

            debate_ctx = await build_debate_rich_context(debate, db, include_transcripts=True)
            context_block = debate_ctx.format_for_voice(language=language, max_chars=MAX_CONTEXT_DEBATE_VOICE)

            logger.info(
                "Voice session: debate context assembled",
                extra={
                    "debate_id": debate.id,
                    "agent_type": agent_config.agent_type,
                    "topic": (debate_ctx.topic or "")[:60],
                    "formatted_chars": len(context_block),
                    "transcript_a_chars": len(debate_ctx.transcript_a),
                    "transcript_b_chars": len(debate_ctx.transcript_b),
                },
            )
        elif summary:
            from chat.context_builder import build_rich_context

            rich_ctx = await build_rich_context(summary, db, include_transcript=True, include_academic=True)
            context_block = rich_ctx.format_for_voice(language=language)

            logger.info(
                "Voice session: rich context assembled",
                extra={
                    "summary_id": request.summary_id,
                    "agent_type": agent_config.agent_type,
                    "transcript_strategy": rich_ctx.transcript_strategy,
                    "transcript_chars": len(rich_ctx.transcript),
                    "total_context_chars": rich_ctx.total_chars,
                    "formatted_chars": len(context_block),
                },
            )

        # ── Build identity + session prefix (shared by all agent types) ─────
        # See backend/src/voice/prompt_identity.py and prompt_session.py.
        # The DeepSight brand identity goes BEFORE every agent prompt so the
        # LLM has a stable, branded sense of self regardless of agent_type.
        # The session block (user profile + plan + recent analyses) is appended
        # for every agent EXCEPT companion — companion already injects its own
        # user profile via render_companion_prompt, so we only prepend identity.
        from voice.prompt_identity import get_identity_block
        from voice.prompt_session import build_session_block as _build_session_block

        _identity_block = get_identity_block(language)

        # Infer platform from request shape (no explicit field on VoiceSessionRequest):
        #   - video_url set → mobile V3 path
        #   - is_streaming + video_id → extension V1 (Chrome MV3)
        #   - else → web
        if getattr(request, "video_url", None):
            _inferred_platform = "mobile"
        elif request.is_streaming and request.video_id:
            _inferred_platform = "extension"
        else:
            _inferred_platform = "web"

        try:
            _session_block = await _build_session_block(
                user=current_user,
                db=db,
                platform=_inferred_platform,
                agent_type=agent_config.agent_type,
                surface="quick_voice_call" if request.is_streaming else "voice_call",
                language=language,
                voice_quota_remaining_min=(
                    streaming_quota.max_minutes
                    if (request.is_streaming and streaming_quota and streaming_quota.allowed)
                    else None
                ),
            )
        except Exception as _session_exc:  # noqa: BLE001 — non-fatal
            logger.warning(
                "Voice session: build_session_block failed (non-fatal)",
                extra={
                    "user_id": current_user.id,
                    "session_id": voice_session.id,
                    "error": str(_session_exc),
                },
            )
            _session_block = ""

        _common_prefix = f"{_identity_block}\n\n"
        _full_prefix = f"{_common_prefix}{_session_block}\n\n" if _session_block else _common_prefix

        # ── Build system prompt ──
        agent_prompt = agent_config.get_system_prompt(language)

        if agent_config.agent_type == "companion":
            # ── Spec "Coach Vocal" Task 14 — enrich companion prompt ────────
            # Replace the static companion system prompt with a render that
            # injects the user's profile (prénom, plan, streak, themes, recent
            # analyses) and pre-prepared recommendations. Falls back to the
            # static agent prompt if anything goes wrong so the call still
            # connects. Companion already includes user profile + language
            # enforcement → we only prepend brand identity.
            try:
                redis_client = _resolve_redis_client()
                services = _build_companion_services(db=db, redis=redis_client, user=current_user)
                companion_ctx = await build_companion_context(
                    user=current_user,
                    db=CompanionDBAdapter(db),
                    redis=redis_client,
                    services=services,
                )
                _companion_body = render_companion_prompt(companion_ctx, language=language)
                system_prompt = f"{_common_prefix}{_companion_body}"
                logger.info(
                    "Voice session: companion prompt enriched",
                    extra={
                        "user_id": current_user.id,
                        "session_id": voice_session.id,
                        "cache_hit": getattr(companion_ctx, "cache_hit", False),
                        "themes_count": len(companion_ctx.profile.themes),
                        "recos_count": len(companion_ctx.initial_recos),
                        "prompt_chars": len(system_prompt),
                    },
                )
            except Exception as companion_exc:
                logger.warning(
                    "Voice session: failed to enrich companion prompt — falling back to static prompt",
                    extra={
                        "user_id": current_user.id,
                        "session_id": voice_session.id,
                        "error": str(companion_exc),
                    },
                )
                system_prompt = f"{_common_prefix}{agent_prompt}"
        elif debate_ctx:
            ctx_label = "CONTEXTE DU DÉBAT" if language == "fr" else "DEBATE CONTEXT"
            system_prompt = f"{_full_prefix}{agent_prompt}\n\n--- {ctx_label} ---\n{context_block}"
        elif rich_ctx:
            ctx_label = "CONTEXTE VIDÉO" if language == "fr" else "VIDEO CONTEXT"
            title_label = "Titre" if language == "fr" else "Title"
            channel_label = "Chaîne" if language == "fr" else "Channel"
            duration_label = "Durée" if language == "fr" else "Duration"
            system_prompt = (
                f"{_full_prefix}"
                f"{agent_prompt}\n\n"
                f"--- {ctx_label} ---\n"
                f"{title_label} : {rich_ctx.video_title}\n"
                f"{channel_label} : {rich_ctx.channel_name}\n"
                f"{duration_label} : {rich_ctx.duration_str}\n\n"
                f"{context_block}"
            )
        elif request.is_streaming and request.video_id:
            # Quick Voice Call V1.1 — inject minimal video meta from the start.
            # On streaming sessions there is no Summary row yet (the analysis
            # arrives progressively via SSE). Without this block the agent
            # would say "I'm starting to listen to this video" without knowing
            # WHICH video. We resolve title+channel via YouTube oEmbed
            # (1 request, <100ms typical, no API key required) so the system
            # prompt carries enough context from turn #1.
            title = _sanitize_video_title(request.video_title)
            channel = ""
            try:
                async with httpx.AsyncClient(timeout=2.0) as client:
                    oembed_resp = await client.get(
                        "https://www.youtube.com/oembed",
                        params={
                            "url": f"https://www.youtube.com/watch?v={request.video_id}",
                            "format": "json",
                        },
                    )
                    if oembed_resp.status_code == 200:
                        oembed_data = oembed_resp.json()
                        title = title or (oembed_data.get("title") or "")
                        channel = oembed_data.get("author_name") or ""
            except Exception as oembed_exc:  # noqa: BLE001 — best-effort
                logger.warning(
                    "Voice streaming session: YouTube oEmbed lookup failed (non-fatal)",
                    extra={
                        "video_id": request.video_id,
                        "error": str(oembed_exc),
                    },
                )

            ctx_label = "VIDÉO ÉCOUTÉE" if language == "fr" else "VIDEO BEING WATCHED"
            title_label = "Titre" if language == "fr" else "Title"
            channel_label = "Chaîne" if language == "fr" else "Channel"
            id_label = "YouTube ID"
            stream_note = (
                "Le transcript et l'analyse complète arrivent en streaming via [CTX UPDATE: ...]."
                if language == "fr"
                else "The transcript and full analysis are streaming in via [CTX UPDATE: ...]."
            )
            meta_lines = [f"--- {ctx_label} ---"]
            if title:
                meta_lines.append(f"{title_label} : {title}")
            if channel:
                meta_lines.append(f"{channel_label} : {channel}")
            meta_lines.append(f"{id_label} : {request.video_id}")
            meta_lines.append(stream_note)
            meta_block = "\n".join(meta_lines)
            system_prompt = f"{_full_prefix}{agent_prompt}\n\n{meta_block}"

            logger.info(
                "Voice streaming session: injected video meta into system prompt",
                extra={
                    "session_id": voice_session.id,
                    "video_id": request.video_id,
                    "title_known": bool(title),
                    "channel_known": bool(channel),
                },
            )
        else:
            system_prompt = f"{_full_prefix}{agent_prompt}"

        # ── Spec merge voice ↔ chat (2026-04-29), Task 6 ────────────────────
        # Inject the unified context block (voice digests + chat digests + last
        # verbatim messages) so the voice agent picks up where the previous
        # voice/text exchanges left off. Skipped for debate (uses its own
        # context block) and when no summary_id is available.
        #
        # Streaming sessions auto-create a placeholder Summary (cf v1_summary /
        # v3_summary above), so ``voice_session.summary_id`` is set even when
        # ``request.summary_id`` was None. We use that to fetch unified context,
        # giving the streaming agent memory of past sessions on the same video.
        # The newly-created voice_session is excluded from the SELECT so its
        # own (still empty) rows aren't re-injected.
        effective_summary_id = request.summary_id or voice_session.summary_id
        if effective_summary_id and not debate_ctx:
            try:
                from voice.context_builder import build_unified_context_block

                _history_block = await build_unified_context_block(
                    db,
                    summary_id=effective_summary_id,
                    user_id=current_user.id,
                    lang=language,
                    target="voice",
                    exclude_voice_session_id=voice_session.id,
                )
                if _history_block:
                    system_prompt = f"{system_prompt}\n\n{_history_block}"
                    logger.info(
                        "Voice session: unified context block injected",
                        extra={
                            "summary_id": effective_summary_id,
                            "user_id": current_user.id,
                            "session_id": voice_session.id,
                            "block_chars": len(_history_block),
                            "streaming": bool(request.is_streaming),
                        },
                    )
            except Exception as _hist_exc:
                # Non-fatal: voice session still works without context recall.
                logger.warning(
                    "Voice session: failed to inject unified context (non-fatal)",
                    extra={
                        "summary_id": effective_summary_id,
                        "error": str(_hist_exc),
                    },
                )

        # ── Build webhook tools (source-aware) ──
        webhook_base_url = APP_URL.rstrip("/")
        if agent_config.requires_debate and debate:
            tools_config = ElevenLabsClient.build_debate_tools_config(
                webhook_base_url=webhook_base_url,
                api_token=str(debate.id),
                auth_token=make_tool_token(KIND_DEBATE, debate.id),
            )
        elif agent_config.agent_type == "companion":
            from voice.elevenlabs import build_companion_tools_config

            tools_config = build_companion_tools_config(
                webhook_base_url=webhook_base_url,
                voice_session_id=voice_session.id,
            )
        elif agent_config.agent_type == "knowledge_tutor":
            from voice.elevenlabs import build_knowledge_tutor_tools_config

            tools_config = build_knowledge_tutor_tools_config(
                webhook_base_url=webhook_base_url,
                voice_session_id=voice_session.id,
            )
        else:
            # Use the same effective_summary_id logic as for the unified context
            # block: streaming sessions auto-create a placeholder Summary (cf
            # v1_summary / v3_summary above), so voice_session.summary_id is set
            # even when request.summary_id is None. Without this, every webhook
            # tool call (web_search, search_in_transcript, etc.) sends
            # summary_id="0", which verify_tool_request rejects with 404, and
            # the agent has to tell the user "web search is not available".
            tool_summary_id = request.summary_id or voice_session.summary_id or 0
            tools_config = ElevenLabsClient.build_tools_config(
                webhook_base_url=webhook_base_url,
                api_token=str(tool_summary_id),
                # Signed token: the summary id alone is guessable.
                auth_token=make_tool_token(KIND_SUMMARY, tool_summary_id),
            )
        # Filter tools to only those allowed for this agent type
        if agent_config.tools:
            allowed_tool_names = set(agent_config.tools)
            tools_config = [t for t in tools_config if t.get("name", "") in allowed_tool_names]

        # Get voice ID from user preferences (fallback to config)
        from voice.preferences import get_user_voice_preferences

        user_prefs = await get_user_voice_preferences(current_user.id, db)

        if user_prefs.voice_id:
            voice_id = user_prefs.voice_id
        else:
            from core.config import _settings

            voice_id = _settings.ELEVENLABS_VOICE_ID or "21m00Tcm4TlvDq8ikWAM"  # Default: Rachel

        # ── FR accent check: warn if voice is not FR-safe ────────────────
        # Multilingual voices (Lily, Sarah, Liam, etc.) can produce an accent
        # when speaking French. FR-safe voices are native French speakers.
        FR_SAFE_VOICE_IDS = {
            "5jCmrHdxbpU36l1wb3Ke",  # Sébas
            "ThT5KcBeYPX3keUQqHPh",  # Charlotte
            "XrExE9yKIg1WjnnlVkGX",  # Matilda
            "bIHbv24MWmeRgasZH58o",  # Will
        }
        if language == "fr" and voice_id not in FR_SAFE_VOICE_IDS:
            logger.warning(
                "Voice %s is not FR-native — may produce accent in French",
                voice_id,
                extra={
                    "user_id": current_user.id,
                    "voice_id": voice_id,
                    "language": language,
                },
            )

        # ── Build first message ──
        if language == "fr":
            first_message = agent_config.first_message_fr
        else:
            first_message = agent_config.first_message

        # Support {topic} placeholder for debate agent, {video_title} for explorer
        if debate_ctx and debate_ctx.topic:
            first_message = first_message.replace("{topic}", debate_ctx.topic)
        if rich_ctx and rich_ctx.video_title and "{video_title}" not in first_message:
            if agent_config.agent_type == "explorer":
                first_message = (
                    (
                        f"Salut ! Je suis prêt à discuter de la vidéo « {rich_ctx.video_title} ». "
                        "Qu'est-ce que tu veux savoir ?"
                    )
                    if language == "fr"
                    else (f'Hi! I\'m ready to discuss the video "{rich_ctx.video_title}". What would you like to know?')
                )

        # Streaming agent: interpolate {video_title} placeholder (front-provided title,
        # already resolved via YouTube oEmbed in the system_prompt meta-block above when missing)
        if agent_config.agent_type == "explorer_streaming" and "{video_title}" in first_message:
            streaming_title = _sanitize_video_title(request.video_title)
            if not streaming_title:
                streaming_title = "cette vidéo" if language == "fr" else "this video"
            first_message = first_message.replace("{video_title}", streaming_title)

        # Build voice settings from user preferences
        voice_settings = user_prefs.to_voice_settings()
        voice_chat_model = user_prefs.voice_chat_model or "eleven_flash_v2_5"
        # ElevenLabs replaced Turbo v2.5 with Flash v2.5 (lower latency, same
        # quality): preferences saved with the old default move to Flash so
        # the agent answers sooner.
        if voice_chat_model == "eleven_turbo_v2_5":
            voice_chat_model = "eleven_flash_v2_5"

        # HARD-PIN: ElevenLabs only for voice-call (see backend/docs/architecture/tts-policy.md)
        # Defence in depth — if a future contributor introduces a bypass that lets
        # `voice_chat_model` be set from a request body field (today it comes only
        # from validated user_prefs), this clamp ensures only ElevenLabs models
        # ever reach `client.create_conversation_agent`. Phase 7 / Mistral-First.
        if voice_chat_model not in ALLOWED_VOICE_CALL_MODELS:
            logger.warning(
                "voice_call.model_clamped_to_default",
                extra={
                    "user_id": current_user.id,
                    "rejected_model": voice_chat_model,
                    "fallback": "eleven_flash_v2_5",
                },
            )
            voice_chat_model = "eleven_flash_v2_5"

        # ── Build turn configuration from user preferences (Phase 1: PTT) ──
        from voice.preferences import get_voice_chat_speed_preset, CONCISENESS_INJECTION_FR, CONCISENESS_INJECTION_EN

        # ElevenLabs turn config: turn_eagerness is "patient"|"normal"|"eager".
        # TurnConfig has no `mode` any more: push-to-talk is done by the client
        # (mic muted until the button is held) and the server keeps its
        # end-of-turn detection, so eagerness also speeds up the answer after
        # the button is released. The float slider (0.5 default) used to fall
        # back to "normal" whatever its value.
        turn_config = {
            "turn_eagerness": _turn_eagerness(user_prefs.turn_eagerness),
            "turn_timeout": user_prefs.turn_timeout,
        }

        # ── Speed preset: override api_speed + inject conciseness prompt (Phase 2) ──
        speed_preset = get_voice_chat_speed_preset(user_prefs.voice_chat_speed_preset)
        playback_rate = 1.0
        if speed_preset:
            voice_settings["speed"] = speed_preset["api_speed"]
            playback_rate = speed_preset["playback_rate"]
            if speed_preset["concise"]:
                concise_block = CONCISENESS_INJECTION_FR if language == "fr" else CONCISENESS_INJECTION_EN
                system_prompt += concise_block

        conversation_token: str | None = None

        async with get_elevenlabs_client() as client:
            # Create the agent with user's preferred voice settings
            agent_id = await client.create_conversation_agent(
                system_prompt=system_prompt,
                tools=tools_config,
                voice_id=voice_id,
                first_message=first_message,
                language=language,
                model_id=voice_chat_model,
                voice_settings=voice_settings,
                turn_config=turn_config,
                max_duration_seconds=_call_duration_cap_seconds(
                    quota_info, plan_limits, is_streaming=bool(request.is_streaming)
                ),
                name=f"DeepSight {agent_config.agent_type} {voice_session.id[:8]}",
            )

            # Get the signed WebSocket URL (legacy web / JS SDK transport)
            signed_url, expires_at_iso = await client.get_signed_url(agent_id)

            # Also fetch a LiveKit JWT conversation token for WebRTC clients
            # (ElevenLabs React Native SDK, iOS/Android). If this fails we
            # still return signed_url so web clients keep working.
            try:
                conversation_token, token_expires_iso = await client.get_conversation_token(agent_id)
                if token_expires_iso and not expires_at_iso:
                    expires_at_iso = token_expires_iso
            except Exception as token_exc:
                logger.warning(
                    "Failed to fetch LiveKit conversation token (falling back to signed_url only)",
                    extra={"agent_id": agent_id, "error": str(token_exc)},
                )
                conversation_token = None

        # Update session with agent_id
        voice_session.elevenlabs_agent_id = agent_id
        voice_session.status = "active"
        await db.commit()

        logger.info(
            "Voice session started with ElevenLabs",
            extra={
                "session_id": voice_session.id,
                "agent_id": agent_id,
            },
        )

    except ElevenLabsAPIError as exc:
        # ElevenLabs refused a tool, the agent or the signed URL. The log keeps
        # its status and message; an admin also gets them in the response so
        # the reason shows up without reading the server logs.
        logger.error("ElevenLabs refused the voice session: %s", exc)
        voice_session.status = "error"
        await db.commit()
        if trial_slot_claimed:
            await _release_voice_trial_slot(redis, current_user.id)
        detail: dict = {
            "code": "voice_service_unavailable" if exc.is_config_error else "voice_service_error",
            "message": (
                "Voice service is not configured properly. Please try again later."
                if exc.is_config_error
                else "Voice service is temporarily unavailable. Please try again later."
            ),
        }
        if is_admin:
            detail["provider_error"] = {
                "operation": exc.operation,
                "status": exc.status_code,
                "code": exc.code,
                "message": exc.message,
            }
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=detail)
    except ValueError as exc:
        # Invalid API key or missing config
        logger.error("ElevenLabs config error: %s", exc)
        voice_session.status = "error"
        await db.commit()
        if trial_slot_claimed:
            await _release_voice_trial_slot(redis, current_user.id)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "voice_service_unavailable",
                "message": "Voice service is not configured properly. Please try again later.",
            },
        )
    except Exception as exc:
        logger.error("ElevenLabs API error: %s", exc, exc_info=True)
        voice_session.status = "error"
        await db.commit()
        if trial_slot_claimed:
            await _release_voice_trial_slot(redis, current_user.id)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "voice_service_error",
                "message": "Voice service is temporarily unavailable. Please try again later.",
            },
        )

    # Parse expires_at from ISO string, fallback to +10min
    try:
        from datetime import timedelta

        if expires_at_iso:
            expires_at = datetime.fromisoformat(expires_at_iso.replace("Z", "+00:00")).replace(tzinfo=None)
        else:
            expires_at = datetime.utcnow() + timedelta(minutes=10)
    except (ValueError, TypeError):
        from datetime import timedelta

        expires_at = datetime.utcnow() + timedelta(minutes=10)

    # Compute quota remaining
    max_session_minutes = plan_limits.get("max_session_minutes", 10)
    quota_remaining_seconds = quota_info.get("seconds_remaining", 0) if isinstance(quota_info, dict) else 0
    quota_remaining_minutes = round(quota_remaining_seconds / 60.0, 2)

    # HARD-PIN observability: emit X-TTS-Provider header so dashboards can
    # detect any provider anomaly on Quick Voice Call. See tts-policy.md.
    if response is not None:
        response.headers["X-TTS-Provider"] = VOICE_CALL_PROVIDER

    return VoiceSessionResponse(
        session_id=voice_session.id,
        signed_url=signed_url,
        agent_id=agent_id,
        conversation_token=conversation_token,
        expires_at=expires_at,
        quota_remaining_minutes=quota_remaining_minutes,
        max_session_minutes=max_session_minutes,
        input_mode=user_prefs.input_mode,
        ptt_key=user_prefs.ptt_key,
        playback_rate=playback_rate,
        is_streaming=bool(request.is_streaming),
        is_trial=bool(streaming_quota.is_trial) if streaming_quota else False,
        max_minutes=streaming_quota.max_minutes if streaming_quota else None,
        summary_id=v3_summary.id if v3_summary is not None else None,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# POST /transcripts/append — Persist a single voice turn (Spec #1, Task 7)
# ═══════════════════════════════════════════════════════════════════════════════


@router.post("/transcripts/append", response_model=TranscriptAppendResponse)
async def append_transcript(
    request: TranscriptAppendRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
) -> TranscriptAppendResponse:
    """Persist one voice turn into the unified chat_messages timeline.

    Auth: Bearer JWT (user). IDOR: voice_session.user_id must equal
    current_user.id (returns 404 — same code as a missing session — to
    avoid leaking ownership info). Rate limit: 60 / min / voice_session_id
    (Spec #1).

    Dedup: a 60-second window per (voice_session_id, role, content) returns
    the existing row id with ``created=False``. This guards against
    network retries that emit the same payload twice; the webhook
    reconciler (Task 8) handles content drift across the whole call.
    """
    # ── Rate limit: 60 / min / voice_session_id ─────────────────────────────
    count = await _increment_transcript_append_count(request.voice_session_id)
    if count > _TRANSCRIPT_APPEND_MAX:
        logger.warning(
            "Transcript append rate limit exceeded",
            extra={
                "voice_session_id": request.voice_session_id,
                "user_id": current_user.id,
                "count": count,
            },
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "code": "transcript_append_rate_limited",
                "message": (
                    f"Too many transcript append calls for this voice session (limit: {_TRANSCRIPT_APPEND_MAX}/min)."
                ),
            },
        )

    # ── Lookup voice_session ─────────────────────────────────────────────────
    result = await db.execute(select(VoiceSession).where(VoiceSession.id == request.voice_session_id))
    voice_session = result.scalar_one_or_none()
    if voice_session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "voice_session_not_found",
                "message": "Voice session does not exist.",
            },
        )

    # ── IDOR: caller must own the session ────────────────────────────────────
    # Return 404 (not 403) so an attacker cannot distinguish "session does
    # not exist" from "session exists but belongs to another user".
    if voice_session.user_id != current_user.id:
        logger.warning(
            "Transcript append IDOR attempt",
            extra={
                "voice_session_id": request.voice_session_id,
                "session_user_id": voice_session.user_id,
                "caller_user_id": current_user.id,
            },
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "voice_session_not_found",
                "message": "Voice session does not exist.",
            },
        )

    # ── Persist into chat_messages with source='voice' ──────────────────────
    from datetime import timedelta

    from db.database import ChatMessage

    role = "user" if request.speaker == "user" else "assistant"

    # ── Dedup window: 60s per (voice_session_id, role, content) ─────────────
    # A retry on the same call (e.g. network timeout, frontend re-fire) must
    # not insert a duplicate row. The 60s window is generous enough to absorb
    # mobile reconnects yet short enough that legitimate user repetition is
    # preserved.
    dedup_cutoff = datetime.utcnow() - timedelta(seconds=60)
    dedup_result = await db.execute(
        select(ChatMessage)
        .where(
            ChatMessage.voice_session_id == request.voice_session_id,
            ChatMessage.role == role,
            ChatMessage.content == request.content,
            ChatMessage.created_at > dedup_cutoff,
        )
        .order_by(ChatMessage.created_at.desc())
        .limit(1)
    )
    existing = dedup_result.scalar_one_or_none()
    if existing is not None:
        logger.debug(
            "Transcript append dedup hit",
            extra={
                "voice_session_id": request.voice_session_id,
                "user_id": current_user.id,
                "existing_id": existing.id,
            },
        )
        return TranscriptAppendResponse(
            id=existing.id,
            created=False,
            voice_session_id=request.voice_session_id,
        )

    msg = ChatMessage(
        user_id=current_user.id,
        summary_id=voice_session.summary_id,  # may be None for companion
        role=role,
        content=request.content,
        source="voice",
        voice_session_id=request.voice_session_id,
        voice_speaker=request.speaker,
        time_in_call_secs=request.time_in_call_secs,
    )
    db.add(msg)
    try:
        await db.commit()
    except Exception as exc:
        await db.rollback()
        logger.error(
            "Transcript append: DB commit failed",
            extra={
                "voice_session_id": request.voice_session_id,
                "user_id": current_user.id,
                "error": str(exc),
            },
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "transcript_append_failed",
                "message": "Failed to persist transcript turn.",
            },
        )

    # SQLAlchemy populates msg.id after commit (autoincrement PK).
    await db.refresh(msg)
    return TranscriptAppendResponse(
        id=msg.id,
        created=True,
        voice_session_id=request.voice_session_id,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# POST /webhook — ElevenLabs webhook (public, no auth)
# ═══════════════════════════════════════════════════════════════════════════════


async def _find_webhook_session(db: AsyncSession, data: ElevenLabsPostCallData) -> VoiceSession | None:
    """Session DeepSight visée par un webhook post-appel.

    Chaque session crée son propre agent ElevenLabs (supprimé après l'appel),
    donc ``agent_id`` l'identifie. ``conversation_id`` n'est enregistré qu'au
    premier webhook : il retrouve la session lors des livraisons répétées.
    """
    if data.conversation_id:
        result = await db.execute(
            select(VoiceSession).where(VoiceSession.elevenlabs_conversation_id == data.conversation_id).limit(1)
        )
        voice_session = result.scalars().first()
        if voice_session is not None:
            return voice_session

    if data.agent_id:
        result = await db.execute(
            select(VoiceSession)
            .where(VoiceSession.elevenlabs_agent_id == data.agent_id)
            .order_by(VoiceSession.started_at.desc())
            .limit(1)
        )
        return result.scalars().first()

    return None


async def _record_voice_usage(db: AsyncSession, voice_session: VoiceSession, duration_seconds: int) -> float:
    """Décompte l'appel dans le quota qui l'a autorisé, puis commit.

    * Quick Voice Call (``is_streaming_session``) : quota ``voice_quota``
      (essai Free, minutes Pro/Expert puis packs achetés) ;
    * sinon : quota mensuel historique ``voice_quotas`` (5 s facturées au minimum).

    Les champs de fin de session déjà posés sur ``voice_session`` partent dans
    le même commit. Retourne les minutes décomptées.
    """
    if not voice_session.is_streaming_session:
        try:
            return await deduct_voice_usage(voice_session.user_id, duration_seconds=duration_seconds, db=db)
        except ValueError:
            # Utilisateur supprimé pendant l'appel : on clôt la session sans quota.
            await db.commit()
            return 0.0

    user = await db.get(User, voice_session.user_id)
    if user is None or duration_seconds <= 0:
        # Un appel de 0 s ne consomme pas l'essai Free.
        await db.commit()
        return 0.0

    minutes = duration_seconds / 60.0
    await consume_voice_minutes(user, minutes, db)
    return minutes


def _schedule_voice_session_digest(voice_session_id: str) -> None:
    """Lance le digest de fin de session en tâche de fond, sur sa propre session DB.

    Mistral répond en ~500 ms : on n'attend pas, l'acquittement du webhook doit
    rester rapide sinon ElevenLabs relivre.
    """
    from voice.context_digest import generate_voice_session_digest
    from db.database import async_session_maker

    async def _digest_task() -> None:
        try:
            async with async_session_maker() as bg_db:
                await generate_voice_session_digest(bg_db, voice_session_id)
        except Exception as digest_exc:
            logger.exception(
                "voice end-of-session digest failed",
                extra={"voice_session_id": voice_session_id, "error": str(digest_exc)},
            )

    asyncio.create_task(_digest_task())
    logger.info(
        "Voice end-of-session digest task scheduled",
        extra={"voice_session_id": voice_session_id},
    )


@router.post("/webhook", response_model=WebhookAckResponse)
async def voice_webhook(
    request: Request,
    db: AsyncSession = Depends(get_session),
) -> WebhookAckResponse:
    """Webhook post-appel ElevenLabs (public, signé en HMAC).

    Décompte la durée de l'appel dans le quota de l'utilisateur, enregistre le
    transcript et supprime l'agent ElevenLabs de la session. Tout événement
    correctement signé reçoit un 200, même ignoré : ElevenLabs désactive un
    webhook qui échoue trop souvent.
    """
    from core.config import _settings

    raw_body = await request.body()

    webhook_secret = _settings.ELEVENLABS_WEBHOOK_SECRET
    if not webhook_secret:
        # Sans secret, n'importe qui pourrait écrire dans les quotas : on refuse.
        logger.error("Voice webhook rejected: ELEVENLABS_WEBHOOK_SECRET is not configured")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "webhook_not_configured",
                "message": "Voice webhook is not configured.",
            },
        )

    try:
        verify_elevenlabs_signature(raw_body, request.headers.get("ElevenLabs-Signature"), webhook_secret)
    except WebhookSignatureError as exc:
        logger.warning("Voice webhook: signature rejected", extra={"reason": exc.code})
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": exc.code,
                "message": "Invalid webhook signature.",
            },
        )

    try:
        payload = VoiceWebhookPayload.model_validate_json(raw_body)
        data = (
            ElevenLabsPostCallData.model_validate(payload.data) if payload.type == "post_call_transcription" else None
        )
    except ValidationError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "invalid_payload",
                "message": "Invalid webhook payload.",
            },
        )

    if data is None:
        # post_call_audio, call_initiation_failure… : rien à décompter.
        logger.info("Voice webhook: event ignored", extra={"event_type": payload.type})
        return WebhookAckResponse(status="ignored")

    voice_session = await _find_webhook_session(db, data)
    if voice_session is None:
        # Agent étranger à DeepSight dans le même workspace, ou session supprimée.
        logger.warning(
            "Voice webhook: no matching session",
            extra={"agent_id": data.agent_id, "conversation_id": data.conversation_id},
        )
        return WebhookAckResponse(status="ignored")

    if voice_session.ended_at is not None:
        # ElevenLabs relivre après un échec ou un timeout : appel déjà décompté.
        logger.info("Voice webhook: duplicate delivery", extra={"session_id": voice_session.id})
        return WebhookAckResponse(status="duplicate", session_id=voice_session.id)

    duration_seconds = data.duration_seconds
    if data.conversation_id:
        voice_session.elevenlabs_conversation_id = data.conversation_id
    voice_session.duration_seconds = duration_seconds
    voice_session.status = "failed" if data.status == "failed" else "completed"
    voice_session.ended_at = datetime.utcnow()
    transcript_text = transcript_to_text(data.transcript)
    if transcript_text:
        voice_session.conversation_transcript = transcript_text

    # Fin de session et décompte partent dans le même commit : si le décompte
    # échoue, ended_at reste vide et le retry d'ElevenLabs recommence.
    minutes_deducted = await _record_voice_usage(db, voice_session, duration_seconds)

    logger.info(
        "Voice webhook processed",
        extra={
            "session_id": voice_session.id,
            "conversation_id": data.conversation_id,
            "duration": duration_seconds,
            "status": voice_session.status,
            "streaming": voice_session.is_streaming_session,
        },
    )

    # ── Spec #1, Task 8 — Reconcile transcript with chat_messages rows ──
    # The frontend POSTs each turn live via /transcripts/append, but events
    # may have been dropped on a flaky network. The webhook payload carries
    # the canonical, server-side transcript: we INSERT what was missed and
    # UPDATE rows whose live content drifted from the canonical version.
    try:
        canonical_turns = parse_transcript_canonical([turn.model_dump() for turn in data.transcript])
        if canonical_turns:
            report = await reconcile_voice_transcript(
                db,
                voice_session_id=voice_session.id,
                user_id=voice_session.user_id,
                summary_id=voice_session.summary_id,
                canonical_turns=canonical_turns,
            )
            logger.info(
                "Voice webhook: transcript reconciled",
                extra={
                    "session_id": voice_session.id,
                    "canonical_turns": len(canonical_turns),
                    **report,
                },
            )
    except Exception as reconcile_exc:
        # Non-fatal — webhook still acks so ElevenLabs won't retry.
        logger.warning(
            "Voice webhook: transcript reconciliation failed (non-fatal)",
            extra={
                "session_id": voice_session.id,
                "error": str(reconcile_exc),
            },
        )

    # ── Spec merge voice ↔ chat (2026-04-29), Task 6 ────────────────────
    # End-of-session hook : the digest runs on a fresh DB session, the
    # request-scoped one is closed once the response is returned.
    try:
        _schedule_voice_session_digest(voice_session.id)
    except Exception as schedule_exc:
        logger.warning(
            "Voice webhook: failed to schedule end-of-session digest (non-fatal)",
            extra={
                "session_id": voice_session.id,
                "error": str(schedule_exc),
            },
        )

    # ── Cleanup: delete the ElevenLabs agent (fire-and-forget) ────────
    if voice_session.elevenlabs_agent_id:
        try:
            async with get_elevenlabs_client() as client:
                deleted = await client.delete_agent(voice_session.elevenlabs_agent_id)
                if deleted:
                    logger.info(
                        "Voice agent cleaned up",
                        extra={"agent_id": voice_session.elevenlabs_agent_id},
                    )
        except Exception as cleanup_err:
            logger.warning(
                "Failed to cleanup ElevenLabs agent (non-critical)",
                extra={
                    "agent_id": voice_session.elevenlabs_agent_id,
                    "error": str(cleanup_err),
                },
            )

    return WebhookAckResponse(
        status="ok",
        session_id=voice_session.id,
        minutes_deducted=round(minutes_deducted, 2),
    )


# ═══════════════════════════════════════════════════════════════════════════════
# GET /history/{summary_id} — Voice session history
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("/history/{summary_id}", response_model=VoiceHistoryResponse)
async def get_voice_history(
    summary_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
):
    """Get all voice sessions for a given analysis."""
    # Verify summary ownership
    result = await db.execute(
        select(Summary).where(
            Summary.id == summary_id,
            Summary.user_id == current_user.id,
        )
    )
    summary = result.scalar_one_or_none()
    if not summary:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "summary_not_found",
                "message": "Analysis not found or does not belong to you.",
            },
        )

    # Query voice sessions
    result = await db.execute(
        select(VoiceSession)
        .where(
            VoiceSession.user_id == current_user.id,
            VoiceSession.summary_id == summary_id,
        )
        .order_by(VoiceSession.started_at.desc())
    )
    sessions = result.scalars().all()

    # Build session summaries
    from voice.schemas import VoiceSessionSummary

    session_summaries = [
        VoiceSessionSummary(
            session_id=s.id,
            started_at=s.started_at,
            ended_at=s.ended_at,
            duration_seconds=s.duration_seconds or 0,
            status=s.status or "unknown",
            has_transcript=bool(s.conversation_transcript),
        )
        for s in sessions
    ]

    total_seconds = sum(s.duration_seconds or 0 for s in sessions)

    return VoiceHistoryResponse(
        summary_id=summary_id,
        video_title=summary.video_title or "Vidéo sans titre",
        sessions=session_summaries,
        total_minutes=round(total_seconds / 60.0, 2),
    )


# ═══════════════════════════════════════════════════════════════════════════════
# GET /history/{summary_id}/{session_id}/transcript — Session transcript
# ═══════════════════════════════════════════════════════════════════════════════


@router.get(
    "/history/{summary_id}/{session_id}/transcript",
    response_model=VoiceTranscriptResponse,
)
async def get_voice_transcript(
    summary_id: int,
    session_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
):
    """Get the transcript of a specific voice session."""
    # Verify summary ownership
    result = await db.execute(
        select(Summary).where(
            Summary.id == summary_id,
            Summary.user_id == current_user.id,
        )
    )
    if not result.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "summary_not_found",
                "message": "Analysis not found or does not belong to you.",
            },
        )

    # Get the voice session
    result = await db.execute(
        select(VoiceSession).where(
            VoiceSession.id == session_id,
            VoiceSession.user_id == current_user.id,
            VoiceSession.summary_id == summary_id,
        )
    )
    voice_session = result.scalar_one_or_none()

    if not voice_session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "session_not_found",
                "message": "Voice session not found.",
            },
        )

    if not voice_session.conversation_transcript:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "transcript_not_found",
                "message": "No transcript available for this voice session.",
            },
        )

    return VoiceTranscriptResponse(
        session_id=voice_session.id,
        summary_id=summary_id,
        started_at=voice_session.started_at,
        duration_seconds=voice_session.duration_seconds or 0,
        transcript=voice_session.conversation_transcript,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# GET /history/debate/{debate_id} — Voice session history for a debate
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("/history/debate/{debate_id}", response_model=VoiceHistoryResponse)
async def get_debate_voice_history(
    debate_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
):
    """Get all voice sessions for a given debate."""
    result = await db.execute(
        select(DebateAnalysis).where(
            DebateAnalysis.id == debate_id,
            DebateAnalysis.user_id == current_user.id,
        )
    )
    debate = result.scalar_one_or_none()
    if not debate:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "debate_not_found", "message": "Debate not found."},
        )

    result = await db.execute(
        select(VoiceSession)
        .where(
            VoiceSession.user_id == current_user.id,
            VoiceSession.debate_id == debate_id,
        )
        .order_by(VoiceSession.started_at.desc())
    )
    sessions = result.scalars().all()

    from voice.schemas import VoiceSessionSummary

    session_summaries = [
        VoiceSessionSummary(
            session_id=s.id,
            started_at=s.started_at,
            ended_at=s.ended_at,
            duration_seconds=s.duration_seconds or 0,
            status=s.status or "unknown",
            has_transcript=bool(s.conversation_transcript),
        )
        for s in sessions
    ]
    total_seconds = sum(s.duration_seconds or 0 for s in sessions)

    return VoiceHistoryResponse(
        summary_id=debate_id,
        video_title=debate.detected_topic or "Débat sans sujet",
        sessions=session_summaries,
        total_minutes=round(total_seconds / 60.0, 2),
    )


@router.get(
    "/history/debate/{debate_id}/{session_id}/transcript",
    response_model=VoiceTranscriptResponse,
)
async def get_debate_voice_transcript(
    debate_id: int,
    session_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
):
    """Get the transcript of a specific debate voice session."""
    result = await db.execute(
        select(DebateAnalysis).where(
            DebateAnalysis.id == debate_id,
            DebateAnalysis.user_id == current_user.id,
        )
    )
    if not result.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "debate_not_found", "message": "Debate not found."},
        )

    result = await db.execute(
        select(VoiceSession).where(
            VoiceSession.id == session_id,
            VoiceSession.user_id == current_user.id,
            VoiceSession.debate_id == debate_id,
        )
    )
    voice_session = result.scalar_one_or_none()
    if not voice_session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "session_not_found", "message": "Voice session not found."},
        )
    if not voice_session.conversation_transcript:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "transcript_not_found", "message": "No transcript available."},
        )

    return VoiceTranscriptResponse(
        session_id=voice_session.id,
        summary_id=debate_id,
        started_at=voice_session.started_at,
        duration_seconds=voice_session.duration_seconds or 0,
        transcript=voice_session.conversation_transcript,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# GET /addon/packs — Available voice minute packs
# ═══════════════════════════════════════════════════════════════════════════════

# Pack definitions (id → {name, minutes, price_cents, currency})
VOICE_ADDON_PACKS = {
    "voice_10": {"name": "Pack Découverte", "minutes": 10, "price_cents": 199, "currency": "eur"},
    "voice_30": {"name": "Pack Standard", "minutes": 30, "price_cents": 499, "currency": "eur"},
    "voice_60": {"name": "Pack Pro", "minutes": 60, "price_cents": 899, "currency": "eur"},
}


@router.get("/addon/packs")
async def get_voice_addon_packs(
    current_user: User = Depends(get_current_user),
):
    """Retourne les packs de minutes vocales disponibles."""
    packs = [{"id": pack_id, **pack_info} for pack_id, pack_info in VOICE_ADDON_PACKS.items()]
    return {"packs": packs}


# ═══════════════════════════════════════════════════════════════════════════════
# POST /addon/checkout — Create Stripe checkout for voice pack
# ═══════════════════════════════════════════════════════════════════════════════


def _init_stripe() -> bool:
    """Initialise Stripe avec la bonne clé."""
    key = get_stripe_key()
    if key:
        stripe.api_key = key
        return True
    return False


@router.post("/addon/checkout")
async def create_voice_addon_checkout(
    request: AddonCheckoutRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
):
    """Crée une session Stripe Checkout pour l'achat d'un pack vocal."""
    pack_id = request.pack_id
    # Validate pack_id
    pack = VOICE_ADDON_PACKS.get(pack_id)
    if not pack:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "invalid_pack",
                "message": f"Unknown voice pack: {pack_id}. Valid packs: {', '.join(VOICE_ADDON_PACKS.keys())}",
            },
        )

    if not STRIPE_CONFIG.get("ENABLED"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "stripe_disabled", "message": "Stripe is not enabled."},
        )

    if not _init_stripe():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "stripe_not_configured", "message": "Stripe is not configured."},
        )

    # Create or retrieve Stripe customer
    if current_user.stripe_customer_id:
        customer_id = current_user.stripe_customer_id
    else:
        customer = stripe.Customer.create(
            email=current_user.email,
            name=current_user.username or current_user.email,
            metadata={"user_id": str(current_user.id)},
        )
        customer_id = customer.id
        current_user.stripe_customer_id = customer_id
        await db.commit()

    success_url = f"{FRONTEND_URL}/payment/success?session_id={{CHECKOUT_SESSION_ID}}&type=voice_addon&pack={pack_id}"
    cancel_url = f"{FRONTEND_URL}/payment/cancel"

    try:
        checkout_session = stripe.checkout.Session.create(
            customer=customer_id,
            payment_method_types=["card"],
            line_items=[
                {
                    "price_data": {
                        "currency": pack["currency"],
                        "unit_amount": pack["price_cents"],
                        "product_data": {
                            "name": f"DeepSight — {pack['name']}",
                            "description": f"{pack['minutes']} minutes de chat vocal",
                        },
                    },
                    "quantity": 1,
                }
            ],
            mode="payment",
            success_url=success_url,
            cancel_url=cancel_url,
            metadata={
                "type": "voice_addon",
                "minutes": str(pack["minutes"]),
                "user_id": str(current_user.id),
                "pack_id": pack_id,
            },
        )

        logger.info(
            "Voice addon checkout created",
            extra={
                "user_id": current_user.id,
                "pack_id": pack_id,
                "minutes": pack["minutes"],
                "session_id": checkout_session.id,
            },
        )

        return {"checkout_url": checkout_session.url, "session_id": checkout_session.id}

    except stripe.error.StripeError as e:
        logger.error("Stripe error creating voice addon checkout: %s", e)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "stripe_error", "message": str(e)},
        )


# ═══════════════════════════════════════════════════════════════════════════════
# POST /tools/* — ElevenLabs webhook tool endpoints (public, no auth)
# ═══════════════════════════════════════════════════════════════════════════════


@router.post("/tools/search-transcript")
async def tool_search_transcript(request: Request, db: AsyncSession = Depends(get_session)):
    """ElevenLabs tool webhook: search in video transcript."""
    summary, body = await verify_tool_request(request, db)
    query = body.get("query") or body.get("parameters", {}).get("query", "")
    result = await search_in_transcript(summary.id, query, db)
    return {"result": result}


@router.post("/tools/analysis-section")
async def tool_analysis_section(request: Request, db: AsyncSession = Depends(get_session)):
    """ElevenLabs tool webhook: get a specific analysis section."""
    summary, body = await verify_tool_request(request, db)
    section = body.get("section") or body.get("parameters", {}).get("section", "resume")
    result = await get_analysis_section(summary.id, section, db)
    return {"result": result}


@router.post("/tools/sources")
async def tool_sources(request: Request, db: AsyncSession = Depends(get_session)):
    """ElevenLabs tool webhook: get sources and fact-check info."""
    summary, _body = await verify_tool_request(request, db)
    result = await get_sources(summary.id, db)
    return {"result": result}


@router.post("/tools/flashcards")
async def tool_flashcards(request: Request, db: AsyncSession = Depends(get_session)):
    """ElevenLabs tool webhook: get flashcards for a video."""
    summary, body = await verify_tool_request(request, db)
    count = body.get("count") or body.get("parameters", {}).get("count", 5)
    result = await get_flashcards(summary.id, int(count), db)
    return {"result": result}


@router.post("/tools/web-search")
async def tool_web_search(request: Request, db: AsyncSession = Depends(get_session)):
    """ElevenLabs tool webhook: web search via Brave.

    Quotas (cumulés avec le chat texte — table WebSearchUsage partagée) :
      - Mensuel par plan (web_search_monthly: 0 free / 20 plus / 60 pro)
      - Rate-limit horaire 15 calls / summary_id (anti spam session)
      - Rate-limit horaire 60 calls / user_id   (cap global anti fan-out)
    """
    summary, body = await verify_tool_request(request, db)
    query = body.get("query") or body.get("parameters", {}).get("query", "")

    # Monthly quota (shared with text chat)
    can_search, used, limit = await _check_monthly_web_quota(db, int(summary.user_id))
    if not can_search:
        return {
            "result": (
                f"Quota mensuel de recherches web atteint ({used}/{limit}). "
                "Réponds avec les informations déjà disponibles dans le contexte vidéo."
            )
        }

    # Per-summary rate limit (Spec #0 — raised from 5 to 15)
    summary_count = await _increment_web_search_count(str(summary.id))
    if summary_count > _WEB_SEARCH_MAX:
        return {
            "result": "Limite de recherches web atteinte pour cette session. "
            "Utilisez les informations déjà disponibles."
        }

    # Per-user global cap (Spec #0)
    user_count = await _increment_user_web_search_count(int(summary.user_id))
    if user_count > _WEB_SEARCH_USER_MAX:
        return {"result": "Limite horaire de recherches web atteinte pour ton compte. Réessaie dans quelques minutes."}

    result = await web_search(summary.id, query, db)

    # Track usage for monthly quota + voice attribution
    await record_web_search_usage(
        db,
        user_id=int(summary.user_id),
        summary_id=int(summary.id),
        source="voice",
        query=query,
    )

    return {"result": result}


@router.post("/tools/deep-research")
async def tool_deep_research(request: Request, db: AsyncSession = Depends(get_session)):
    """ElevenLabs tool webhook: deep web research (3 Brave queries fan-out).

    Compté comme 1 appel dans le quota mensuel partagé (l'utilisateur a fait 1 demande),
    mais consomme 1 slot du rate-limit horaire summary + user (anti spam).
    """
    summary, body = await verify_tool_request(request, db)
    query = body.get("query") or body.get("parameters", {}).get("query", "")

    # Monthly quota (shared with text chat)
    can_search, used, limit = await _check_monthly_web_quota(db, int(summary.user_id))
    if not can_search:
        return {
            "result": (
                f"Quota mensuel de recherches web atteint ({used}/{limit}). "
                "Réponds avec les informations déjà disponibles dans le contexte vidéo."
            )
        }

    # Per-summary rate limit
    summary_count = await _increment_web_search_count(str(summary.id))
    if summary_count > _WEB_SEARCH_MAX:
        return {
            "result": "Limite de recherches web atteinte pour cette session. "
            "Utilisez les informations déjà disponibles."
        }

    # Per-user global cap
    user_count = await _increment_user_web_search_count(int(summary.user_id))
    if user_count > _WEB_SEARCH_USER_MAX:
        return {"result": "Limite horaire de recherches web atteinte pour ton compte. Réessaie dans quelques minutes."}

    result = await deep_research(summary.id, query, db)

    await record_web_search_usage(
        db,
        user_id=int(summary.user_id),
        summary_id=int(summary.id),
        source="voice_deep",
        query=query,
    )

    return {"result": result}


@router.post("/tools/check-fact")
async def tool_check_fact(request: Request, db: AsyncSession = Depends(get_session)):
    """ElevenLabs tool webhook: fact-check a claim (1 Brave query).

    Compté dans le quota mensuel partagé chat+voice et dans les rate-limits horaires
    pour préserver l'équité d'usage entre les deux surfaces.
    """
    summary, body = await verify_tool_request(request, db)
    claim = body.get("claim") or body.get("parameters", {}).get("claim", "")

    # Monthly quota (shared with text chat)
    can_search, used, limit = await _check_monthly_web_quota(db, int(summary.user_id))
    if not can_search:
        return {
            "result": (
                f"Quota mensuel de vérification web atteint ({used}/{limit}). "
                "Réponds avec les informations disponibles dans le contexte vidéo."
            )
        }

    # Per-summary rate limit
    summary_count = await _increment_web_search_count(str(summary.id))
    if summary_count > _WEB_SEARCH_MAX:
        return {
            "result": "Limite de vérifications web atteinte pour cette session. "
            "Utilisez les informations déjà disponibles."
        }

    # Per-user global cap
    user_count = await _increment_user_web_search_count(int(summary.user_id))
    if user_count > _WEB_SEARCH_USER_MAX:
        return {
            "result": "Limite horaire de vérifications web atteinte pour ton compte. Réessaie dans quelques minutes."
        }

    result = await check_fact(summary.id, claim, db)

    await record_web_search_usage(
        db,
        user_id=int(summary.user_id),
        summary_id=int(summary.id),
        source="voice_factcheck",
        query=claim,
    )

    return {"result": result}


# ═══════════════════════════════════════════════════════════════════════════════
# POST /tools/companion-* — COMPANION agent tools (public, bearer=voice_session_id)
# ═══════════════════════════════════════════════════════════════════════════════


@router.post("/tools/companion-recos")
async def tool_companion_recos(request: Request, db: AsyncSession = Depends(get_session)):
    """ElevenLabs tool webhook: get more recommendations on a topic.

    Chains 4 sources with fallback: history+similarity → tournesol → youtube → trending.
    Stops once max_count reached.
    """
    voice_session, body = await verify_companion_tool_request(request, db)
    topic = body.get("topic") or body.get("parameters", {}).get("topic", "")

    excluded_q = await db.execute(select(Summary.video_id).where(Summary.user_id == voice_session.user_id))
    excluded: set[str] = {v for (v,) in excluded_q.all() if v}

    async def _none_fn():
        return None

    recos = await get_more_recos_chain(
        topic=topic,
        excluded=excluded,
        history_fn=_none_fn,
        tournesol_fn=_none_fn,
        youtube_fn=_none_fn,
        trending_fn=_none_fn,
        max_count=3,
    )
    return {"result": [r.model_dump() for r in recos]}


_COMPANION_YOUTUBE_URL_RE = __import__("re").compile(
    r"^https?://(?:www\.)?(?:youtube\.com/watch\?v=|youtu\.be/)([\w-]{11})"
)
_COMPANION_START_ANALYSIS_RATE_LIMIT = 3


@router.post("/tools/start-analysis")
async def tool_companion_start_analysis(request: Request, db: AsyncSession = Depends(get_session)):
    """ElevenLabs tool webhook: queue a video analysis from a COMPANION call.

    V1: validates URL + rate-limits per voice_session_id (max 3 analyses per
    call). Returns a placeholder response — full wiring to /videos/analyze
    background queue is follow-up work.
    """
    voice_session, body = await verify_companion_tool_request(request, db)
    video_url = body.get("video_url") or body.get("parameters", {}).get("video_url", "")

    match = _COMPANION_YOUTUBE_URL_RE.match(video_url)
    if not match:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "invalid_youtube_url", "message": "Pas une URL YouTube valide."},
        )
    video_id = match.group(1)

    # Rate limit per voice session via Redis (max 3)
    redis_client = _resolve_redis_client()
    rl_key = f"companion_start_analysis_rl:{voice_session.id}"
    current = 0
    if redis_client is not None:
        try:
            raw = await redis_client.get(rl_key)
            current = int(raw) if raw else 0
        except Exception as exc:  # noqa: BLE001
            logger.warning("companion start_analysis rl read failed: %s", exc)
            current = 0

    if current >= _COMPANION_START_ANALYSIS_RATE_LIMIT:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "code": "rate_limit_exceeded",
                "message": f"Maximum {_COMPANION_START_ANALYSIS_RATE_LIMIT} analyses par appel.",
            },
        )

    if redis_client is not None:
        try:
            await redis_client.set(rl_key, str(current + 1), ex=3600)
        except Exception as exc:  # noqa: BLE001
            logger.warning("companion start_analysis rl write failed: %s", exc)

    return {
        "result": {
            "video_id": video_id,
            "status": "queued",
            "eta_seconds": 120,
            "message": f"Analyse de {video_id} en file d'attente — ETA 2 min.",
        }
    }


_COMPANION_TRANSFER_REDIS_KEY = "companion_transfer:{voice_session_id}"
_COMPANION_TRANSFER_TTL_SECONDS = 60


@router.post("/tools/transfer-to-video")
async def tool_companion_transfer_to_video(request: Request, db: AsyncSession = Depends(get_session)):
    """ElevenLabs tool webhook: transfer the companion call to an EXPLORER
    session on a specific video from the user's history.

    The tool resolves the target Summary, persists the target in Redis under
    a per-session key (consumed by the frontend after detecting the
    `transfer_to_video` tool call via the ElevenLabs SDK), and returns a
    spoken-friendly status payload to the agent. The actual session swap
    happens client-side: the page reads the pending transfer and re-mounts
    the voice overlay in EXPLORER mode on the target summary_id.

    Body (any of, priority order):
        - summary_id: int   — direct lookup
        - video_id:   str   — YouTube/TikTok ID
        - query:      str   — fuzzy ILIKE match on Summary.video_title/channel
    """
    voice_session, body = await verify_companion_tool_request(request, db)
    params = body.get("parameters") or {}
    summary_id = body.get("summary_id") or params.get("summary_id")
    video_id = body.get("video_id") or params.get("video_id")
    query = body.get("query") or params.get("query")

    target: Optional[Summary] = None

    if summary_id:
        try:
            sid = int(summary_id)
        except (TypeError, ValueError):
            return {
                "result": {
                    "status": "not_found",
                    "message": "summary_id invalide.",
                }
            }
        result = await db.execute(
            select(Summary).where(
                Summary.id == sid,
                Summary.user_id == voice_session.user_id,
            )
        )
        target = result.scalar_one_or_none()

    if target is None and video_id:
        result = await db.execute(
            select(Summary).where(
                Summary.video_id == str(video_id),
                Summary.user_id == voice_session.user_id,
            )
        )
        target = result.scalar_one_or_none()

    if target is None and query:
        pattern = f"%{str(query).lower()}%"
        result = await db.execute(
            select(Summary)
            .where(
                Summary.user_id == voice_session.user_id,
                or_(
                    func.lower(Summary.video_title).like(pattern),
                    func.lower(Summary.video_channel).like(pattern),
                ),
            )
            .order_by(Summary.created_at.desc())
            .limit(1)
        )
        target = result.scalar_one_or_none()

    if target is None:
        return {
            "result": {
                "status": "not_found",
                "message": (
                    "Je ne retrouve pas cette analyse dans ton historique. "
                    "Tu peux m'en dire un peu plus, ou je peux la lancer "
                    "via start_analysis si tu as l'URL ?"
                ),
            }
        }

    # Pre-flight quota — explorer requires Pro plan
    user_query = await db.execute(select(User).where(User.id == voice_session.user_id))
    user = user_query.scalar_one_or_none()
    if user is None:
        return {
            "result": {
                "status": "error",
                "message": "Utilisateur introuvable.",
            }
        }

    try:
        await check_voice_quota(user_id=user.id, plan=user.plan, db=db)
    except HTTPException as exc:
        detail = exc.detail
        if isinstance(detail, dict):
            detail = detail.get("message", str(detail))
        return {
            "result": {
                "status": "quota_exceeded",
                "message": str(detail),
            }
        }

    # Persist the pending transfer in Redis for the frontend to consume
    redis_client = _resolve_redis_client()
    payload = {
        "summary_id": target.id,
        "video_id": target.video_id,
        "video_title": target.video_title or "ta vidéo",
        "video_channel": target.video_channel,
        "voice_session_id": voice_session.id,
    }
    if redis_client is not None:
        try:
            await redis_client.set(
                _COMPANION_TRANSFER_REDIS_KEY.format(voice_session_id=voice_session.id),
                json.dumps(payload),
                ex=_COMPANION_TRANSFER_TTL_SECONDS,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("companion transfer redis write failed: %s", exc)

    return {
        "result": {
            "status": "ready",
            "summary_id": target.id,
            "video_title": target.video_title or "ta vidéo",
            "message": (f"Je te bascule sur « {target.video_title or 'cette vidéo'} »."),
        }
    }


@router.get("/companion-pending-transfer/{voice_session_id}")
async def companion_pending_transfer(
    voice_session_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
):
    """Frontend-facing endpoint: read the pending transfer payload for the
    given voice session, written by the `/tools/transfer-to-video` webhook.

    Authorisation: the caller's JWT must own the voice session. Returns 404
    if no transfer is pending (no Redis entry, or entry expired after 60s).
    """
    result = await db.execute(select(VoiceSession).where(VoiceSession.id == voice_session_id))
    voice_session = result.scalar_one_or_none()
    if voice_session is None or voice_session.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Voice session not found.",
        )

    redis_client = _resolve_redis_client()
    if redis_client is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No pending transfer.",
        )

    raw = await redis_client.get(_COMPANION_TRANSFER_REDIS_KEY.format(voice_session_id=voice_session_id))
    if not raw:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No pending transfer.",
        )

    try:
        payload = json.loads(raw)
    except (TypeError, ValueError) as exc:
        logger.warning("companion pending transfer decode failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No pending transfer.",
        ) from exc

    # Consume once — clear the key after read
    try:
        await redis_client.delete(_COMPANION_TRANSFER_REDIS_KEY.format(voice_session_id=voice_session_id))
    except Exception as exc:  # noqa: BLE001
        logger.warning("companion pending transfer cleanup failed: %s", exc)

    return payload


# ═══════════════════════════════════════════════════════════════════════════════
# POST /tools/knowledge-tutor-* — KNOWLEDGE_TUTOR agent tools
# (public, bearer=voice_session_id, calque le pattern COMPANION)
# ═══════════════════════════════════════════════════════════════════════════════


async def _load_voice_session_user(voice_session: VoiceSession, db: AsyncSession) -> Optional[User]:
    """Load the User row owning the given voice session (or None)."""
    result = await db.execute(select(User).where(User.id == voice_session.user_id))
    return result.scalar_one_or_none()


@router.post("/tools/knowledge-tutor-history")
async def tool_knowledge_tutor_history(request: Request, db: AsyncSession = Depends(get_session)):
    """KNOWLEDGE_TUTOR webhook: last N analyses owned by the user."""
    from voice.knowledge_tutor_tools import get_user_history

    voice_session, body = await verify_companion_tool_request(request, db)
    user = await _load_voice_session_user(voice_session, db)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "user_not_found", "message": "User not found."},
        )

    params = body.get("parameters") or {}
    limit = body.get("limit") or params.get("limit", 10)
    days_back = body.get("days_back") or params.get("days_back", 60)

    items = await get_user_history(
        user=user,
        db=db,
        limit=int(limit),
        days_back=int(days_back),
    )
    return {"result": items}


@router.post("/tools/knowledge-tutor-concepts")
async def tool_knowledge_tutor_concepts(request: Request, db: AsyncSession = Depends(get_session)):
    """KNOWLEDGE_TUTOR webhook: top concepts/keywords across history."""
    from voice.knowledge_tutor_tools import get_concept_keys

    voice_session, body = await verify_companion_tool_request(request, db)
    user = await _load_voice_session_user(voice_session, db)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "user_not_found", "message": "User not found."},
        )

    params = body.get("parameters") or {}
    limit = body.get("limit") or params.get("limit", 20)

    items = await get_concept_keys(user=user, db=db, limit=int(limit))
    return {"result": items}


@router.post("/tools/knowledge-tutor-search")
async def tool_knowledge_tutor_search(request: Request, db: AsyncSession = Depends(get_session)):
    """KNOWLEDGE_TUTOR webhook: semantic search (V1) over the user's history."""
    from voice.knowledge_tutor_tools import search_history

    voice_session, body = await verify_companion_tool_request(request, db)
    user = await _load_voice_session_user(voice_session, db)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "user_not_found", "message": "User not found."},
        )

    params = body.get("parameters") or {}
    query = body.get("query") or params.get("query", "")
    top_k = body.get("top_k") or params.get("top_k", 5)

    items = await search_history(user=user, query=str(query), top_k=int(top_k))
    return {"result": items}


@router.post("/tools/knowledge-tutor-summary")
async def tool_knowledge_tutor_summary(request: Request, db: AsyncSession = Depends(get_session)):
    """KNOWLEDGE_TUTOR webhook: full detail of a specific summary owned by the user."""
    from voice.knowledge_tutor_tools import get_summary_detail

    voice_session, body = await verify_companion_tool_request(request, db)
    user = await _load_voice_session_user(voice_session, db)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "user_not_found", "message": "User not found."},
        )

    params = body.get("parameters") or {}
    summary_id = body.get("summary_id") or params.get("summary_id")
    if summary_id is None:
        return {"result": {"error": "missing_summary_id"}}

    detail = await get_summary_detail(user=user, db=db, summary_id=summary_id)
    return {"result": detail}


@router.post("/tools/knowledge-tutor-memory")
async def tool_knowledge_tutor_memory(request: Request, db: AsyncSession = Depends(get_session)):
    """KNOWLEDGE_TUTOR webhook: adaptive memory snapshot (mind-map) of the user.

    Primary orientation tool — replaces the legacy "get_user_history +
    get_concept_keys" startup pair when the agent picks up on a session.
    Compression scales with the user's total analysis count (long / medium /
    short / ultra). Result is cached server-side (30 min TTL).
    """
    from voice.knowledge_tutor_tools import get_tutor_memory_snapshot

    voice_session, _body = await verify_companion_tool_request(request, db)
    user = await _load_voice_session_user(voice_session, db)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "user_not_found", "message": "User not found."},
        )

    snapshot = await get_tutor_memory_snapshot(user=user, db=db)
    return {"result": snapshot}


# ═══════════════════════════════════════════════════════════════════════════════
# POST /tools/debate-* — Debate moderator agent tools (public, bearer=debate_id)
# ═══════════════════════════════════════════════════════════════════════════════


@router.post("/tools/debate-overview")
async def tool_debate_overview(request: Request, db: AsyncSession = Depends(get_session)):
    """ElevenLabs tool webhook: debate overview (topic + theses + summary)."""
    debate, _body = await verify_debate_tool_request(request, db)
    result = await get_debate_overview(debate.id, db)
    return {"result": result}


@router.post("/tools/debate-thesis")
async def tool_debate_thesis(request: Request, db: AsyncSession = Depends(get_session)):
    """ElevenLabs tool webhook: thesis + arguments for video A or B."""
    debate, body = await verify_debate_tool_request(request, db)
    side = body.get("side") or body.get("parameters", {}).get("side", "video_a")
    result = await get_video_thesis(debate.id, side, db)
    return {"result": result}


@router.post("/tools/debate-compare")
async def tool_debate_compare(request: Request, db: AsyncSession = Depends(get_session)):
    """ElevenLabs tool webhook: compare arguments on a sub-topic."""
    debate, body = await verify_debate_tool_request(request, db)
    topic = body.get("topic") or body.get("parameters", {}).get("topic", "")
    result = await get_argument_comparison(debate.id, topic, db)
    return {"result": result}


@router.post("/tools/debate-search")
async def tool_debate_search(request: Request, db: AsyncSession = Depends(get_session)):
    """ElevenLabs tool webhook: search in one or both transcripts."""
    debate, body = await verify_debate_tool_request(request, db)
    query = body.get("query") or body.get("parameters", {}).get("query", "")
    side = body.get("side") or body.get("parameters", {}).get("side", "both")
    result = await search_in_debate_transcript(debate.id, query, side, db)
    return {"result": result}


@router.post("/tools/debate-fact-check")
async def tool_debate_fact_check(request: Request, db: AsyncSession = Depends(get_session)):
    """ElevenLabs tool webhook: fact-check verdicts."""
    debate, _body = await verify_debate_tool_request(request, db)
    result = await get_debate_fact_check(debate.id, db)
    return {"result": result}


@router.post("/tools/debate-web-search")
async def tool_debate_web_search(request: Request, db: AsyncSession = Depends(get_session)):
    """ElevenLabs tool webhook: web search for debate moderator agents.

    Same multi-provider chain as /tools/web-search (Mistral Agent → Perplexity → Brave),
    but authenticates against debate_id instead of summary_id since debate agents
    are not bound to a single video summary.

    Rate-limited:
      - 15 calls / hour / debate_id (anti spam)
      - 60 calls / hour / user_id   (global cap, anti fan-out)
    """
    debate, body = await verify_debate_tool_request(request, db)
    query = body.get("query") or body.get("parameters", {}).get("query", "")

    if not query or not query.strip():
        return {"result": "Aucune requête de recherche fournie."}

    # Per-debate rate limit (reuse summary counter pool with namespaced key)
    debate_count = await _increment_web_search_count(f"debate:{debate.id}")
    if debate_count > _WEB_SEARCH_MAX:
        return {"result": "Limite de recherches web atteinte pour ce débat. Utilise les informations déjà disponibles."}

    # Per-user global cap
    user_count = await _increment_user_web_search_count(int(debate.user_id))
    if user_count > _WEB_SEARCH_USER_MAX:
        return {"result": "Limite horaire de recherches web atteinte pour ton compte. Réessaie dans quelques minutes."}

    # Build context from the debate topic so Perplexity/Brave search is well-grounded
    debate_topic = (debate.detected_topic or "").strip()
    context_str = f"Débat sur : {debate_topic}" if debate_topic else ""

    try:
        from videos.web_search_provider import web_search_and_synthesize

        result = await web_search_and_synthesize(
            query=query.strip(),
            context=context_str,
            purpose="debate",
            lang="fr",
            max_sources=5,
            max_tokens=1500,
            timeout=20.0,
        )
        if result.success:
            answer = result.content
            # Include up to 3 source URLs in plain text for the agent to mention briefly
            if result.sources:
                src_lines = []
                for src in result.sources[:3]:
                    title = src.get("title", "")
                    url = src.get("url", "")
                    if title or url:
                        src_lines.append(f"• {title} — {url}")
                if src_lines:
                    answer = answer + "\n\nSources :\n" + "\n".join(src_lines)
            await record_web_search_usage(
                db,
                user_id=int(debate.user_id),
                summary_id=0,  # debate context, no summary
                source="voice_debate",
                query=query.strip(),
            )
            return {"result": answer[:2000]}
        return {"result": f"Aucun résultat trouvé pour la recherche : {query[:100]}"}
    except Exception as e:
        logger.error("debate-web-search error: %s", e, exc_info=True)
        return {"result": "Une erreur est survenue lors de la recherche web."}


# ═══════════════════════════════════════════════════════════════════════════════
# GET /debate/{debate_id}/avatar — Dynamic avatar for the debate moderator agent
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("/debate/{debate_id}/avatar")
async def get_debate_voice_avatar(
    debate_id: int,
    regenerate: bool = False,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
):
    """Return the dynamic avatar URL for the debate moderator voice agent.

    Response shape:
      { "status": "ready" | "generating" | "unavailable",
        "url": str | None,
        "topic": str | None }

    Strategy:
      - status="ready"      → image cached, URL returned.
      - status="generating" → no cache yet, generation fired in background;
                              client should poll in a few seconds.
      - status="unavailable"→ image pipeline disabled or debate has no topic.
    """
    result = await db.execute(
        select(DebateAnalysis).where(
            DebateAnalysis.id == debate_id,
            DebateAnalysis.user_id == current_user.id,
        )
    )
    debate = result.scalar_one_or_none()
    if not debate:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "debate_not_found", "message": "Debate not found."},
        )

    topic = (debate.detected_topic or "").strip()
    if not topic:
        return {"status": "unavailable", "url": None, "topic": None}

    # Admin override: force regeneration (bypass cache)
    if regenerate and current_user.is_admin:
        url = await generate_debate_avatar(debate)
        return {
            "status": "ready" if url else "unavailable",
            "url": url,
            "topic": topic,
        }

    # Cache lookup
    url = await get_debate_avatar_url(debate)
    if url:
        return {"status": "ready", "url": url, "topic": topic}

    # Not cached → fire background generation, return placeholder
    ensure_debate_avatar(debate)
    return {"status": "generating", "url": None, "topic": topic}


# ═══════════════════════════════════════════════════════════════════════════════
# GET /agents/types — List available agent types
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("/agents/types")
async def get_agent_types():
    """Return all available voice agent types with their descriptions and plan requirements."""
    return {
        "agent_types": list_agent_types(),
        "default": "explorer",
    }


# ═══════════════════════════════════════════════════════════════════════════════
# GET /session/{summary_id}/thumbnail — Visual context for the voice modal
# ═══════════════════════════════════════════════════════════════════════════════

_VOICE_THUMB_GRADIENT = VoiceThumbnailGradient()  # indigo → violet → cyan


def _build_voice_thumb_term(summary: Summary) -> str:
    """Deterministic cache key for a generated voice thumbnail (per video)."""
    title = (summary.video_title or "").strip().lower()[:160]
    channel = (summary.video_channel or "").strip().lower()[:80]
    return f"voice-thumb:{summary.video_id}:{title}:{channel}"


def _is_youtube_cdn_url(url: str) -> bool:
    return url.startswith(("https://i.ytimg.com/", "https://img.youtube.com/"))


async def _kick_voice_thumb_generation(summary: Summary, term: str, pool) -> None:
    """Fire-and-forget generation of a voice thumbnail via the image pipeline."""
    try:
        from images.keyword_images import generate_keyword_image

        definition = (
            f"Illustration pour une conversation vocale au sujet de la vidéo "
            f"« {summary.video_title or 'sans titre'} » "
            f"de la chaîne « {summary.video_channel or 'chaîne inconnue'} ». "
            f"Style : symbolique, moderne, cosmic DeepSight — palette indigo, "
            f"violet et cyan sur fond sombre, sans texte."
        )
        await generate_keyword_image(
            term=term,
            definition=definition,
            category="voice-thumb",
            premium=False,
            pool=pool,
        )
    except Exception as exc:
        logger.warning(
            "voice.thumbnail.generation_failed",
            extra={"summary_id": summary.id, "error": str(exc)},
        )


async def _resolve_voice_thumbnail(summary: Summary) -> tuple[str | None, str]:
    """Return `(url, source)` for the best available thumbnail.

    Resolution order:
      1. YouTube video_id → `img.youtube.com/.../maxresdefault.jpg` (HD).
      2. Stored `summary.thumbnail_url` (TikTok CDN, R2, data:, etc.).
      3. Cached generated image from the `keyword_images` pipeline.
      4. Fire-and-forget generation + gradient-only response.
    """
    stored = (summary.thumbnail_url or "").strip()
    platform = (summary.platform or "youtube").lower()

    # 1. YouTube: CDN is free, cached worldwide, and `maxresdefault` is 1280x720.
    if platform == "youtube" and summary.video_id:
        return (
            f"https://img.youtube.com/vi/{summary.video_id}/maxresdefault.jpg",
            "youtube_hd",
        )

    # 2. Non-YouTube: use whatever we stored (TikTok thumb, R2 URL, data: URL…).
    if stored:
        source = "tiktok_stored" if platform == "tiktok" else "stored"
        # If a non-YouTube platform somehow points at the YouTube CDN, tag it.
        if _is_youtube_cdn_url(stored):
            source = "youtube_standard"
        return (stored, source)

    # 3. No stored image → check the generated cache, kick generation if missing.
    try:
        from images.keyword_images import get_image_url, _get_pool

        term = _build_voice_thumb_term(summary)
        pool = await _get_pool()
        cached = await get_image_url(term, pool=pool)
        if cached:
            return (cached, "generated")

        # Not cached — fire generation in the background (non-blocking).
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(_kick_voice_thumb_generation(summary, term, pool))
            return (None, "generating")
        except RuntimeError:
            # No running loop (unlikely inside FastAPI) — skip silently.
            pass
    except Exception as exc:
        logger.debug(
            "voice.thumbnail.cache_lookup_failed",
            extra={"summary_id": summary.id, "error": str(exc)},
        )

    # 4. Nothing usable → gradient-only fallback.
    return (None, "gradient")


@router.get(
    "/session/{summary_id}/thumbnail",
    response_model=VoiceThumbnailResponse,
)
async def get_voice_session_thumbnail(
    summary_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
):
    """Return the visual context for a voice session (video thumbnail + fallback).

    The voice modal uses this to display the video's thumbnail in HD next to
    the call UI. If no image can be resolved, the frontend falls back to a
    DeepSight gradient (indigo → violet → cyan).

    Resolution cascade:
      1. YouTube → `img.youtube.com/vi/{video_id}/maxresdefault.jpg` (1280×720).
      2. TikTok / others → `summary.thumbnail_url` (may be R2 URL or data: URL).
      3. No stored image → generated image cache (fire-and-forget if absent).
      4. Last resort → gradient-only (frontend renders indigo→violet→cyan).

    The `gradient` field is ALWAYS included so the frontend can show something
    even if the returned URL fails to load (CDN miss, network error, CORS).
    """
    result = await db.execute(
        select(Summary).where(
            Summary.id == summary_id,
            Summary.user_id == current_user.id,
        )
    )
    summary = result.scalar_one_or_none()
    if not summary:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "summary_not_found", "message": "Analyse introuvable."},
        )

    thumbnail_url, source = await _resolve_voice_thumbnail(summary)

    alt_text = f"Miniature de la vidéo « {summary.video_title or 'sans titre'} »" + (
        f" — chaîne {summary.video_channel}" if summary.video_channel else ""
    )

    logger.info(
        "voice.thumbnail.resolved",
        extra={
            "user_id": current_user.id,
            "summary_id": summary.id,
            "video_id": summary.video_id,
            "platform": summary.platform or "youtube",
            "source": source,
            "has_url": thumbnail_url is not None,
        },
    )

    return VoiceThumbnailResponse(
        thumbnail_url=thumbnail_url,
        source=source,
        video_id=summary.video_id,
        video_title=summary.video_title,
        video_channel=summary.video_channel,
        platform=summary.platform or "youtube",
        gradient=_VOICE_THUMB_GRADIENT,
        alt_text=alt_text,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# GET /companion-context — COMPANION agent bootstrap payload (Pro only)
# ═══════════════════════════════════════════════════════════════════════════════


def _resolve_redis_client():
    """Return a redis-asyncio client compatible with build_companion_context.

    The companion_context builder expects ``get(key)``, ``set(key, value, ex=...)``
    and ``delete(key)`` semantics (raw redis-asyncio API). When Redis is
    unavailable we return a no-op stub so the cache layer simply degrades to
    "always cache miss + best-effort write" without crashing the request.
    """
    try:
        from core.cache import cache_service

        if cache_service._redis_available:
            return cache_service.backend.redis
    except Exception as exc:  # pragma: no cover — defensive
        logger.warning("Failed to resolve Redis client for companion context: %s", exc)

    class _NoopRedis:
        async def get(self, _key):
            return None

        async def set(self, _key, _value, ex=None):  # noqa: ARG002
            return True

        async def delete(self, *_keys):
            return 0

    return _NoopRedis()


@router.get("/companion-context", response_model=CompanionContextResponse)
async def companion_context_endpoint(
    refresh: bool = False,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
):
    """Return the COMPANION agent bootstrap payload (profile + initial recos).

    Reserved to Pro users — Free/Plus get a 402 with an upgrade message. The
    builder ``build_companion_context`` handles its own Redis cache (1h TTL);
    pass ``?refresh=true`` to bypass the cache and recompute everything.
    """
    # ── Plan gate: Pro only (admin bypass for testing/support) ────────────
    is_admin = bool(getattr(current_user, "is_admin", False))
    plan = (current_user.plan or "free").lower()

    if not is_admin and plan != "pro":
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=("Upgrade vers Pro requis pour Appel Vocal — https://www.deepsightsynthesis.com/upgrade"),
        )

    redis_client = _resolve_redis_client()
    services = _build_companion_services(db=db, redis=redis_client, user=current_user)
    db_adapter = CompanionDBAdapter(db)

    return await build_companion_context(
        user=current_user,
        db=db_adapter,
        redis=redis_client,
        services=services,
        force_refresh=refresh,
    )


class _CompanionServicesBundle:
    """Services bundle consumed by build_companion_context.

    - themes_fn: extract_top3_themes via Summary.category fallback (no LLM
      in V1 wiring; LLM path is a follow-up once mistral-small client is
      threaded through).
    - initial_recos_fn: orchestrates the parallel pre-fetch of up to 3 recos
      (Tournesol + Trending). History-similarity stays disabled until the
      embedding service is wired through — the orchestrator simply drops it.
    """

    def __init__(self, *, user: User, db_adapter):
        self._user = user
        self._db_adapter = db_adapter

    async def themes_fn(self, *, user_id, db):
        from voice.companion_themes import extract_top3_themes

        return await extract_top3_themes(user_id=user_id, db=db, llm_client=None)

    async def initial_recos_fn(self, *, primary_theme: str):
        from voice.companion_external import TournesolService, TrendingService
        from voice.companion_recos import (
            build_initial_recos,
            fetch_tournesol_reco,
            fetch_trending_reco,
        )

        excluded = await self._db_adapter.fetch_user_analyzed_video_ids(user_id=self._user.id)

        async def _history_fn():
            # History-similarity requires an embedding service — disabled in
            # this wiring. The orchestrator drops None and continues.
            return None

        async def _trending_fn():
            return await fetch_trending_reco(
                theme=primary_theme,
                trending_service=TrendingService(),
                excluded_video_ids=excluded,
            )

        async def _tournesol_fn():
            return await fetch_tournesol_reco(
                theme=primary_theme,
                tournesol_service=TournesolService(),
                excluded_video_ids=excluded,
            )

        return await build_initial_recos(
            primary_theme=primary_theme,
            history_fn=_history_fn,
            trending_fn=_trending_fn,
            tournesol_fn=_tournesol_fn,
        )


def _build_companion_services(*, db, redis, user):  # noqa: ARG001
    """Return the services bundle consumed by build_companion_context.

    `db` is the raw AsyncSession; we wrap it in CompanionDBAdapter so the
    bundle can call fetch_user_analyzed_video_ids() to compute the
    excluded set for parallel reco pre-fetches.
    """
    return _CompanionServicesBundle(user=user, db_adapter=CompanionDBAdapter(db))
