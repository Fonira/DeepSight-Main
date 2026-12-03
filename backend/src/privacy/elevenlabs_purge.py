"""
Effacement unique des données DeepSight encore stockées chez ElevenLabs.

ElevenLabs n'est plus un sous-traitant (core/subprocessors.py) : sa clé est
retirée de l'environnement au démarrage, mais gardée en mémoire pour ce seul
usage. Par défaut, ElevenLabs conserve 2 ans l'audio et la transcription des
appels. La tâche :

1. efface chez ElevenLabs les conversations DeepSight : celles des agents dont
   le nom contient « DeepSight » et celles référencées dans voice_sessions ;
2. efface les agents « DeepSight » restants, avec leurs outils ;
3. efface en base ce qui ne sert plus : voice_sessions, quotas vocaux,
   préférences vocales, et désactive les packs de minutes. Les achats
   (voice_credit_purchases) restent : ce sont des pièces de facturation.

L'étape 3 n'a lieu que si l'étape 1 n'a laissé aucun échec, pour garder les
identifiants des conversations à réessayer. Sans clé, seule l'étape 3 a lieu.
Un verrou Redis évite que les 4 workers la lancent ensemble, et un drapeau
« fait » évite de la relancer. Aucun contenu n'est journalisé.
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass
from typing import Any, Optional, Protocol

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from core.subprocessors import purge_key
from db.database import User, VoiceCreditPack, VoiceQuota, VoiceQuotaStreaming, VoiceSession
from services.audit_log import log_audit

logger = logging.getLogger(__name__)

AGENT_NAME_MARKER = "deepsight"
LOCK_KEY = "privacy:elevenlabs_purge:lock"
DONE_KEY = "privacy:elevenlabs_purge:done"
LOCK_TTL_SECONDS = 1800
MAX_PAGES = 500


class PurgeClient(Protocol):
    async def list_conversations(self, *, cursor: Optional[str] = None) -> dict: ...

    async def delete_conversation(self, conversation_id: str) -> bool: ...

    async def list_agents(self, *, search: Optional[str] = None, cursor: Optional[str] = None) -> dict: ...

    async def delete_agent(self, agent_id: str) -> bool: ...


@dataclass
class PurgeReport:
    remote_skipped: bool = False
    conversations_deleted: int = 0
    conversations_failed: int = 0
    agents_deleted: int = 0
    agents_failed: int = 0
    voice_sessions_deleted: int = 0
    voice_quotas_deleted: int = 0
    voice_preferences_cleared: int = 0
    voice_packs_disabled: int = 0

    @property
    def remote_complete(self) -> bool:
        return self.remote_skipped or (self.conversations_failed == 0 and self.agents_failed == 0)


def _is_deepsight_name(name: Any) -> bool:
    return AGENT_NAME_MARKER in str(name or "").lower()


async def _collect_pages(fetch, items_key: str) -> list[dict]:
    """Toutes les entrées d'une liste paginée par curseur (avant toute suppression)."""
    items: list[dict] = []
    cursor: Optional[str] = None
    for _ in range(MAX_PAGES):
        page = await fetch(cursor)
        items.extend(item for item in page.get(items_key) or [] if isinstance(item, dict))
        cursor = page.get("next_cursor")
        if not page.get("has_more") or not cursor:
            break
    return items


async def purge_remote(
    client: PurgeClient,
    *,
    known_conversation_ids: set[str],
    known_agent_ids: set[str],
    report: PurgeReport,
) -> None:
    """Efface chez ElevenLabs les conversations puis les agents DeepSight."""
    conversations = await _collect_pages(lambda c: client.list_conversations(cursor=c), "conversations")
    to_delete: set[str] = set(known_conversation_ids)
    for conversation in conversations:
        conversation_id = conversation.get("conversation_id")
        if not conversation_id:
            continue
        if _is_deepsight_name(conversation.get("agent_name")) or conversation.get("agent_id") in known_agent_ids:
            to_delete.add(str(conversation_id))

    for conversation_id in sorted(to_delete):
        if await client.delete_conversation(conversation_id):
            report.conversations_deleted += 1
        else:
            report.conversations_failed += 1

    agents = await _collect_pages(lambda c: client.list_agents(search="DeepSight", cursor=c), "agents")
    agent_ids: set[str] = set(known_agent_ids)
    for agent in agents:
        if agent.get("agent_id") and _is_deepsight_name(agent.get("name")):
            agent_ids.add(str(agent["agent_id"]))
    for agent_id in sorted(agent_ids):
        if await client.delete_agent(agent_id):
            report.agents_deleted += 1
        else:
            report.agents_failed += 1


async def purge_local(session: AsyncSession, report: PurgeReport) -> None:
    """Efface en base les données vocales devenues inutiles."""
    result = await session.execute(delete(VoiceSession))
    report.voice_sessions_deleted = result.rowcount or 0
    quotas = await session.execute(delete(VoiceQuota))
    streaming = await session.execute(delete(VoiceQuotaStreaming))
    report.voice_quotas_deleted = (quotas.rowcount or 0) + (streaming.rowcount or 0)
    prefs = await session.execute(
        update(User).where(User.voice_preferences.is_not(None)).values(voice_preferences=None)
    )
    report.voice_preferences_cleared = prefs.rowcount or 0
    packs = await session.execute(
        update(VoiceCreditPack).where(VoiceCreditPack.is_active.is_(True)).values(is_active=False)
    )
    report.voice_packs_disabled = packs.rowcount or 0


async def run_purge(
    session_maker: async_sessionmaker,
    *,
    client: Optional[PurgeClient] = None,
) -> PurgeReport:
    """Purge distante puis locale. Le client est créé avec la clé mise de côté."""
    report = PurgeReport()
    async with session_maker() as session:
        query = select(VoiceSession.elevenlabs_conversation_id, VoiceSession.elevenlabs_agent_id)
        rows = (await session.execute(query)).all()
    known_conversation_ids = {str(row[0]) for row in rows if row[0]}
    known_agent_ids = {str(row[1]) for row in rows if row[1]}

    owned_client = None
    if client is None:
        api_key = purge_key("ELEVENLABS_API_KEY")
        if api_key:
            from voice.elevenlabs import ElevenLabsClient

            owned_client = ElevenLabsClient(api_key)
            client = owned_client
    try:
        if client is None:
            report.remote_skipped = True
            logger.warning(
                "RGPD: pas de clé ElevenLabs, les conversations restantes doivent être effacées depuis le tableau de bord ElevenLabs"
            )
        else:
            await purge_remote(
                client,
                known_conversation_ids=known_conversation_ids,
                known_agent_ids=known_agent_ids,
                report=report,
            )
    finally:
        if owned_client is not None:
            await owned_client.close()

    if report.remote_complete:
        async with session_maker() as session:
            await purge_local(session, report)
            await log_audit(session, action="privacy.elevenlabs_purged", details=asdict(report))
            await session.commit()
    logger.info("RGPD: purge ElevenLabs %s", asdict(report))
    return report


async def run_purge_once(session_maker: async_sessionmaker, redis: Any = None) -> Optional[PurgeReport]:
    """Lance la purge si elle n'a pas déjà réussi et qu'aucun autre worker ne la mène."""
    if redis is not None:
        if await redis.get(DONE_KEY):
            return None
        if not await redis.set(LOCK_KEY, "1", nx=True, ex=LOCK_TTL_SECONDS):
            return None
    try:
        report = await run_purge(session_maker)
        if redis is not None and report.remote_complete:
            await redis.set(DONE_KEY, "1")
        return report
    finally:
        if redis is not None:
            await redis.delete(LOCK_KEY)
