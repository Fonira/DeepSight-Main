"""
Durées de conservation (RGPD article 5.1.e), appliquées une fois par jour.

- Statistiques (analytics_events) : effacées après 13 mois.
- Journaux d'audit (IP, navigateur) : effacés après 12 mois.
- Cache des transcriptions (paroles des créateurs, données de la chaîne) :
  effacé 12 mois après sa dernière mise à jour ; une nouvelle analyse le recrée.
- Comptes inactifs : sans activité depuis 3 ans, un e-mail de préavis part ;
  toujours inactif 30 jours plus tard, le compte est supprimé
  (auth/account_deletion.py). L'activité, c'est la dernière connexion
  (users.last_login, à défaut la création) ou le dernier usage d'une session
  (user_sessions.last_seen_at). Revenir annule le préavis. Ne sont jamais
  concernés : les administrateurs et les comptes payants (contrat en cours).

Un verrou Redis par jour fait tourner la tâche sur un seul worker.
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any, Awaitable, Callable, Optional

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from db.database import AnalyticsEvent, AuditLog, TranscriptCache, TranscriptCacheChunk, User, UserSession

logger = logging.getLogger(__name__)

ANALYTICS_RETENTION_DAYS = 395  # 13 mois
AUDIT_RETENTION_DAYS = 365  # 12 mois
TRANSCRIPT_CACHE_RETENTION_DAYS = 365  # 12 mois
INACTIVITY_DAYS = 3 * 365
NOTICE_DAYS = 30
MAX_ACCOUNTS_PER_RUN = 100
FREE_PLANS = ("free",)
RUN_KEY_PREFIX = "privacy:retention:"

Notifier = Callable[[User, datetime], Awaitable[bool]]


@dataclass
class RetentionReport:
    analytics_deleted: int = 0
    audit_logs_deleted: int = 0
    transcripts_deleted: int = 0
    notices_sent: int = 0
    notices_cleared: int = 0
    accounts_deleted: int = 0


async def purge_old_records(session: AsyncSession, now: datetime, report: RetentionReport) -> None:
    """Statistiques (13 mois), journaux d'audit et cache des transcriptions (12 mois)."""
    analytics = await session.execute(
        delete(AnalyticsEvent).where(AnalyticsEvent.created_at < now - timedelta(days=ANALYTICS_RETENTION_DAYS))
    )
    audit = await session.execute(delete(AuditLog).where(AuditLog.created_at < now - timedelta(days=AUDIT_RETENTION_DAYS)))
    report.analytics_deleted = analytics.rowcount or 0
    report.audit_logs_deleted = audit.rowcount or 0

    stale = select(TranscriptCache.id).where(
        func.coalesce(TranscriptCache.updated_at, TranscriptCache.created_at)
        < now - timedelta(days=TRANSCRIPT_CACHE_RETENTION_DAYS)
    )
    await session.execute(delete(TranscriptCacheChunk).where(TranscriptCacheChunk.cache_id.in_(stale)))
    transcripts = await session.execute(delete(TranscriptCache).where(TranscriptCache.id.in_(stale)))
    report.transcripts_deleted = transcripts.rowcount or 0
    await session.commit()


async def last_activity(session: AsyncSession, user: User) -> Optional[datetime]:
    """Dernière connexion ou dernier usage d'une session, None si rien n'est connu."""
    seen = (
        await session.execute(select(func.max(UserSession.last_seen_at)).where(UserSession.user_id == user.id))
    ).scalar()
    dates = [value for value in (user.last_login or user.created_at, seen) if value is not None]
    return max(dates) if dates else None


async def send_inactivity_notice(user: User, deletion_date: datetime) -> bool:
    """E-mail de préavis (file d'envoi Resend). False si l'e-mail n'a pas pu partir."""
    from services.email_service import email_service
    from core.config import APP_NAME, FRONTEND_URL

    username = user.username or (user.email or "").split("@")[0]
    when = deletion_date.strftime("%d/%m/%Y")
    html = email_service._render("inactivity_notice.html", username=username, deletion_date=when)
    return await email_service.send_email(
        to=user.email,
        subject=f"Votre compte {APP_NAME} sera supprimé le {when}",
        html_content=html,
        text_content=(
            f"Bonjour {username},\n\n"
            f"Vous ne vous êtes pas connecté à {APP_NAME} depuis plus de 3 ans. "
            f"Sans connexion d'ici le {when}, votre compte, vos analyses et vos conversations seront supprimés.\n\n"
            f"Pour garder votre compte, connectez-vous : {FRONTEND_URL}/login\n\n"
            f"— {APP_NAME}"
        ),
        priority=True,
        user_id=user.id,
        template_name="inactivity_notice.html",
    )


async def handle_inactive_accounts(
    session_maker: async_sessionmaker,
    now: datetime,
    report: RetentionReport,
    notify: Notifier = send_inactivity_notice,
) -> None:
    """Préavis, annulation du préavis au retour, suppression après 30 jours."""
    from auth.account_deletion import delete_user_account

    cutoff = now - timedelta(days=INACTIVITY_DAYS)
    async with session_maker() as session:
        query = (
            select(User.id)
            .where(
                User.is_admin.is_not(True),
                or_(User.plan.in_(FREE_PLANS), User.plan.is_(None)),
                or_(
                    User.inactivity_notice_sent_at.is_not(None),
                    func.coalesce(User.last_login, User.created_at) < cutoff,
                ),
            )
            .order_by(User.id)
            .limit(MAX_ACCOUNTS_PER_RUN)
        )
        user_ids = list((await session.execute(query)).scalars().all())

    for user_id in user_ids:
        async with session_maker() as session:
            user = await session.get(User, user_id)
            if user is None:
                continue
            activity = await last_activity(session, user)
            notice = user.inactivity_notice_sent_at
            if notice is not None:
                if activity is not None and activity > notice:
                    user.inactivity_notice_sent_at = None
                    await session.commit()
                    report.notices_cleared += 1
                elif now - notice >= timedelta(days=NOTICE_DAYS):
                    await delete_user_account(session, user, reason="inactivity", auth_method="-")
                    report.accounts_deleted += 1
                continue
            if activity is not None and activity >= cutoff:
                continue
            if await notify(user, now + timedelta(days=NOTICE_DAYS)):
                user.inactivity_notice_sent_at = now
                await session.commit()
                report.notices_sent += 1


async def run_retention(
    session_maker: async_sessionmaker,
    *,
    now: Optional[datetime] = None,
    notify: Notifier = send_inactivity_notice,
) -> RetentionReport:
    report = RetentionReport()
    moment = now or datetime.utcnow()
    async with session_maker() as session:
        await purge_old_records(session, moment, report)
    await handle_inactive_accounts(session_maker, moment, report, notify)
    logger.info("RGPD: conservation %s", asdict(report))
    return report


async def run_retention_once_a_day(
    session_maker: async_sessionmaker,
    redis: Any,
    *,
    now: Optional[datetime] = None,
) -> Optional[RetentionReport]:
    """Un seul worker par jour : sans Redis, rien ne part (pas de préavis en double)."""
    moment = now or datetime.utcnow()
    if redis is None:
        logger.warning("RGPD: Redis indisponible, tâche de conservation reportée")
        return None
    key = f"{RUN_KEY_PREFIX}{moment:%Y%m%d}"
    if not await redis.set(key, "1", nx=True, ex=2 * 24 * 3600):
        return None
    return await run_retention(session_maker, now=moment)
