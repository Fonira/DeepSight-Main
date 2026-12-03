"""GDPR Articles 15 and 20 — right of access and data portability.

Builds an in-memory ZIP archive of a user's personal data, served via the
GET /api/auth/me/export endpoint (web account page, mobile Profile screen).

The archive contains JSON files for each personal-data table:
- user.json (profile, no password, no tokens)
- analyses.json (video analyses: titles, content, notes)
- chats.json (chat messages, typed or dictated)
- study.json (revision progress: stats, sessions, flashcard reviews)
- devices.json (signed-in devices, without token or IP fingerprints)
- push_tokens.json (devices registered for notifications, token shortened)
- transactions.json (billing history)
- audit_logs.json (sensitive action history)
- README.md (human-readable explanation)

Defensive: uses getattr() for optional columns so schema drifts don't crash
the export. The export is best-effort — partial data is better than no
data when the user is exercising their access right.
"""

from __future__ import annotations

import io
import json
import zipfile
from datetime import date, datetime, timezone
from typing import Any, Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db.database import (
    AuditLog,
    ChatMessage,
    CreditTransaction,
    FlashcardReview,
    PushToken,
    StudyDailyActivity,
    StudySession,
    Summary,
    User,
    UserSession,
    UserStudyStats,
)

PRIVACY_CONTACT = "maximeleparc3@proton.me"


def _iso(dt) -> str | None:
    if isinstance(dt, (datetime, date)):
        return dt.isoformat()
    return None


def _serialize_user(user: User) -> dict[str, Any]:
    """User profile WITHOUT password_hash or sensitive auth tokens."""
    return {
        "id": user.id,
        "username": getattr(user, "username", None),
        "email": user.email,
        "plan": user.plan,
        "credits_remaining": getattr(user, "credits_remaining", None),
        "auth_method": "google" if getattr(user, "google_id", None) else "email",
        "google_id": getattr(user, "google_id", None),
        "stripe_customer_id": getattr(user, "stripe_customer_id", None),
        "preferences": getattr(user, "preferences", None),
        "is_legacy_pricing": getattr(user, "is_legacy_pricing", False),
        "email_verified": getattr(user, "email_verified", False),
        "two_factor_enabled": getattr(user, "totp_enabled", False),
        "last_login": _iso(getattr(user, "last_login", None)),
        "created_at": _iso(getattr(user, "created_at", None)),
        "updated_at": _iso(getattr(user, "updated_at", None)),
    }


def _serialize_summary(s: Summary) -> dict[str, Any]:
    return {
        "id": s.id,
        "platform": getattr(s, "platform", None),
        "video_id": getattr(s, "video_id", None),
        "video_url": getattr(s, "video_url", None),
        "video_title": getattr(s, "video_title", None),
        "video_channel": getattr(s, "video_channel", None),
        "video_duration": getattr(s, "video_duration", None),
        "lang": getattr(s, "lang", None),
        "mode": getattr(s, "mode", None),
        "content": getattr(s, "summary_content", None),
        "notes": getattr(s, "notes", None),
        "tags": getattr(s, "tags", None),
        "is_favorite": getattr(s, "is_favorite", False),
        "created_at": _iso(getattr(s, "created_at", None)),
    }


def _serialize_chat(c: ChatMessage) -> dict[str, Any]:
    return {
        "id": c.id,
        "summary_id": getattr(c, "summary_id", None),
        "role": getattr(c, "role", None),
        "content": getattr(c, "content", None),
        "source": getattr(c, "source", None),
        "web_search_used": getattr(c, "web_search_used", False),
        "created_at": _iso(getattr(c, "created_at", None)),
    }


def _serialize_transaction(t: CreditTransaction) -> dict[str, Any]:
    return {
        "id": t.id,
        "transaction_type": getattr(t, "transaction_type", None),
        "amount": getattr(t, "amount", None),
        "credits_delta": getattr(t, "credits_delta", None),
        "stripe_session_id": getattr(t, "stripe_session_id", None),
        "created_at": _iso(getattr(t, "created_at", None)),
    }


def _serialize_audit(a: AuditLog) -> dict[str, Any]:
    return {
        "id": a.id,
        "action": a.action,
        "details": a.details,
        "ip_address": a.ip_address,
        "user_agent": a.user_agent,
        "created_at": _iso(a.created_at),
    }


def _serialize_device(d: UserSession) -> dict[str, Any]:
    return {
        "device": getattr(d, "device_label", None),
        "user_agent": getattr(d, "user_agent", None),
        "stay_signed_in": getattr(d, "stay_signed_in", None),
        "signed_in_at": _iso(getattr(d, "issued_at", None)),
        "last_seen_at": _iso(getattr(d, "last_seen_at", None)),
        "revoked_at": _iso(getattr(d, "revoked_at", None)),
    }


def _serialize_push_token(p: PushToken) -> dict[str, Any]:
    token = getattr(p, "token", None) or ""
    return {
        "platform": getattr(p, "platform", None),
        "token_start": f"{token[:12]}…" if token else None,
        "is_active": getattr(p, "is_active", None),
        "created_at": _iso(getattr(p, "created_at", None)),
        "updated_at": _iso(getattr(p, "updated_at", None)),
    }


def _columns(row: Any, names: Iterable[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name in names:
        value = getattr(row, name, None)
        out[name] = _iso(value) if isinstance(value, (datetime, date)) else value
    return out


_STATS_FIELDS = (
    "total_xp",
    "level",
    "current_streak",
    "longest_streak",
    "last_study_date",
    "total_cards_reviewed",
    "total_cards_mastered",
    "total_sessions",
    "total_time_seconds",
)
_SESSION_FIELDS = (
    "summary_id",
    "session_type",
    "cards_reviewed",
    "cards_correct",
    "xp_earned",
    "duration_seconds",
    "started_at",
    "completed_at",
)
_REVIEW_FIELDS = ("summary_id", "card_index", "card_front", "reps", "lapses", "last_rating", "due_date", "last_review")
_DAILY_FIELDS = ("date", "cards_reviewed", "xp_earned", "sessions_count", "time_seconds")


async def _all(session: AsyncSession, model: Any, user_id: int) -> list[Any]:
    return list((await session.execute(select(model).where(model.user_id == user_id))).scalars().all())


def _dump(data: Any) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False, default=str)


async def build_user_export_zip(session: AsyncSession, user: User) -> bytes:
    """Build a ZIP of all the user's personal data (Articles 15 and 20 GDPR).

    Returns the raw bytes of the ZIP. The caller is responsible for
    serving it as an HTTP attachment with Content-Disposition.
    """
    summaries = await _all(session, Summary, user.id)
    chats = await _all(session, ChatMessage, user.id)
    transactions = await _all(session, CreditTransaction, user.id)
    audit_logs = await _all(session, AuditLog, user.id)
    devices = await _all(session, UserSession, user.id)
    push_tokens = await _all(session, PushToken, user.id)
    stats = await _all(session, UserStudyStats, user.id)
    study_sessions = await _all(session, StudySession, user.id)
    reviews = await _all(session, FlashcardReview, user.id)
    daily = await _all(session, StudyDailyActivity, user.id)

    study = {
        "stats": [_columns(s, _STATS_FIELDS) for s in stats],
        "sessions": [_columns(s, _SESSION_FIELDS) for s in study_sessions],
        "flashcard_reviews": [_columns(r, _REVIEW_FIELDS) for r in reviews],
        "daily_activity": [_columns(d, _DAILY_FIELDS) for d in daily],
    }

    now_iso = datetime.now(timezone.utc).isoformat()
    readme = (
        f"# DeepSight — Export de vos données personnelles\n\n"
        f"Généré : {now_iso}\n"
        f"Compte : {user.email} (id={user.id})\n\n"
        f"Cette archive contient vos données personnelles au format JSON,\n"
        f"conformément aux articles 15 (droit d'accès) et 20 (portabilité) du RGPD.\n\n"
        f"## Fichiers\n"
        f"- `user.json` : profil (sans mot de passe ni jeton)\n"
        f"- `analyses.json` : analyses vidéo ({len(summaries)} entrées)\n"
        f"- `chats.json` : messages de chat, écrits ou dictés ({len(chats)} entrées)\n"
        f"- `study.json` : progression de révision ({len(study_sessions)} sessions,"
        f" {len(reviews)} cartes suivies)\n"
        f"- `devices.json` : appareils connectés ({len(devices)} entrées)\n"
        f"- `push_tokens.json` : appareils inscrits aux notifications ({len(push_tokens)} entrées)\n"
        f"- `transactions.json` : historique de facturation ({len(transactions)} entrées)\n"
        f"- `audit_logs.json` : historique des actions sensibles des 12 derniers mois"
        f" ({len(audit_logs)} entrées)\n\n"
        f"## Ce qui n'y figure pas\n\n"
        f"La dictée n'est pas conservée : l'audio est effacé dès la transcription,\n"
        f"et le texte n'existe que dans les messages que vous avez envoyés.\n"
        f"Les sessions du Tuteur sont effacées une heure après leur fin.\n\n"
        f"## Format\n\n"
        f"Tous les fichiers sont en JSON UTF-8, avec horodatages ISO 8601 (UTC).\n"
        f"Politique de confidentialité : https://www.deepsightsynthesis.com/legal/privacy\n\n"
        f"## Questions\n\n"
        f"Pour toute question relative à vos données : {PRIVACY_CONTACT}\n"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("README.md", readme)
        zf.writestr("user.json", _dump(_serialize_user(user)))
        zf.writestr("analyses.json", _dump([_serialize_summary(s) for s in summaries]))
        zf.writestr("chats.json", _dump([_serialize_chat(c) for c in chats]))
        zf.writestr("study.json", _dump(study))
        zf.writestr("devices.json", _dump([_serialize_device(d) for d in devices]))
        zf.writestr("push_tokens.json", _dump([_serialize_push_token(p) for p in push_tokens]))
        zf.writestr("transactions.json", _dump([_serialize_transaction(t) for t in transactions]))
        zf.writestr("audit_logs.json", _dump([_serialize_audit(a) for a in audit_logs]))

    return buf.getvalue()
