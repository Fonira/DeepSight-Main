"""
Suppression d'un compte (RGPD article 17), partagée entre DELETE /api/auth/account
et la tâche des comptes inactifs (privacy/retention.py).

1. Purge des fichiers du compte sur R2 (audio des synthèses), avant la cascade.
2. Invalidation de la session, journal d'audit (sans e-mail).
3. Suppression des événements de statistiques du compte : leur JSON garde
   l'identifiant même quand la clé étrangère passe à NULL.
4. Suppression de l'utilisateur : la cascade emporte analyses, conversations,
   quotas, sessions, etc. Les sauvegardes expirent à J+30.

Le caller ne commite pas : cette fonction le fait.
"""

from __future__ import annotations

import logging

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from auth.service import invalidate_user_session
from db.database import AnalyticsEvent, Summary, User
from services.audit_log import log_audit

logger = logging.getLogger(__name__)


async def _purge_r2_audio(session: AsyncSession, user_id: int) -> None:
    """Best-effort : un R2 indisponible ne bloque pas l'effacement (article 17 prioritaire)."""
    try:
        from storage.r2 import delete_objects_by_prefix
        from tts.audio_summary import R2_AUDIO_PREFIX

        summary_ids = list((await session.scalars(select(Summary.id).where(Summary.user_id == user_id))).all())
        objects_deleted = 0
        for summary_id in summary_ids:
            objects_deleted += await delete_objects_by_prefix(f"{R2_AUDIO_PREFIX}/{summary_id}/")
        logger.info(
            "R2 purge during account deletion: user_id=%s summaries=%d objects_deleted=%d",
            user_id,
            len(summary_ids),
            objects_deleted,
        )
    except Exception as exc:
        logger.error(
            "R2 purge failed during account deletion (proceeding with PG cascade): user_id=%s error=%s",
            user_id,
            exc,
        )


async def delete_user_account(session: AsyncSession, user: User, *, reason: str, auth_method: str) -> None:
    """Supprime définitivement un compte et ses données. reason : user_request ou inactivity."""
    user_id = user.id
    await _purge_r2_audio(session, user_id)
    await invalidate_user_session(session, user_id)

    # Audit log RGPD AVANT delete — capture user_id avant la cascade SET NULL.
    await log_audit(
        session,
        action="account.deleted",
        user_id=user_id,
        details={"plan": user.plan, "auth_method": auth_method, "reason": reason},
    )
    await session.execute(delete(AnalyticsEvent).where(AnalyticsEvent.user_id == user_id))
    await session.delete(user)
    await session.commit()
