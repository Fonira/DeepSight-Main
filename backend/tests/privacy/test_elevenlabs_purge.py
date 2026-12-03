"""Purge unique des données DeepSight restées chez ElevenLabs (privacy/elevenlabs_purge.py)."""

import os
import sys
from datetime import datetime, timezone

import pytest

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///test.db")
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-minimum-32-characters-long!")
os.environ.setdefault("MISTRAL_API_KEY", "test-key")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

import fakeredis.aioredis  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine  # noqa: E402

from db.database import (  # noqa: E402
    AuditLog,
    Base,
    User,
    VoiceCreditPack,
    VoiceCreditPurchase,
    VoiceQuota,
    VoiceQuotaStreaming,
    VoiceSession,
)
from privacy import elevenlabs_purge  # noqa: E402
from privacy.elevenlabs_purge import DONE_KEY, LOCK_KEY, run_purge, run_purge_once  # noqa: E402


class FakeElevenLabs:
    """Conversations et agents d'un compte ElevenLabs, sur deux pages."""

    def __init__(self, conversations, agents, failing=()):
        self.conversations = {c["conversation_id"]: c for c in conversations}
        self.agents = {a["agent_id"]: a for a in agents}
        self.failing = set(failing)
        self.deleted_conversations: list[str] = []
        self.deleted_agents: list[str] = []

    @staticmethod
    def _page(items, cursor):
        start = int(cursor or 0)
        chunk = items[start : start + 2]
        more = start + 2 < len(items)
        return chunk, (str(start + 2) if more else None), more

    async def list_conversations(self, *, cursor=None):
        chunk, nxt, more = self._page(list(self.conversations.values()), cursor)
        return {"conversations": chunk, "next_cursor": nxt, "has_more": more}

    async def delete_conversation(self, conversation_id):
        if conversation_id in self.failing:
            return False
        self.conversations.pop(conversation_id, None)
        self.deleted_conversations.append(conversation_id)
        return True

    async def list_agents(self, *, search=None, cursor=None):
        chunk, nxt, more = self._page(list(self.agents.values()), cursor)
        return {"agents": chunk, "next_cursor": nxt, "has_more": more}

    async def delete_agent(self, agent_id):
        self.agents.pop(agent_id, None)
        self.deleted_agents.append(agent_id)
        return True


@pytest.fixture
async def session_maker(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'purge.db').as_posix()}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as session:
        user = User(
            username="alice",
            email="alice@example.com",
            password_hash="x",
            voice_preferences='{"voice_id": "v1"}',
        )
        session.add(user)
        await session.flush()
        now = datetime.now(timezone.utc)
        session.add_all(
            [
                VoiceSession(
                    user_id=user.id,
                    elevenlabs_agent_id="agent-gone",
                    elevenlabs_conversation_id="conv-known",
                    conversation_transcript="secret words",
                ),
                VoiceQuota(user_id=user.id, year=2026, month=12, seconds_limit=1800),
                VoiceQuotaStreaming(user_id=user.id, plan="pro", monthly_period_start=now),
                VoiceCreditPack(slug="pack-30", name="30 min", minutes=30, price_cents=299),
            ]
        )
        await session.flush()
        session.add(
            VoiceCreditPurchase(
                user_id=user.id,
                pack_id=1,
                minutes_purchased=30,
                price_paid_cents=299,
                stripe_session_id="cs_test",
            )
        )
        await session.commit()
    yield maker
    await engine.dispose()


def _account():
    return FakeElevenLabs(
        conversations=[
            {"conversation_id": "conv-a", "agent_id": "agent-1", "agent_name": "DeepSight explorer 1a2b3c4d"},
            {"conversation_id": "conv-other", "agent_id": "agent-x", "agent_name": "Autre projet"},
            {"conversation_id": "conv-b", "agent_id": "agent-gone", "agent_name": ""},
            {"conversation_id": "conv-known", "agent_id": "agent-gone", "agent_name": None},
        ],
        agents=[
            {"agent_id": "agent-1", "name": "DeepSight explorer 1a2b3c4d"},
            {"agent_id": "agent-x", "name": "Autre projet"},
        ],
    )


async def test_purge_deletes_deepsight_data_then_local_voice_data(session_maker):
    client = _account()

    report = await run_purge(session_maker, client=client)

    assert sorted(client.deleted_conversations) == ["conv-a", "conv-b", "conv-known"]
    assert "conv-other" in client.conversations
    assert sorted(client.deleted_agents) == ["agent-1", "agent-gone"]
    assert "agent-x" in client.agents
    assert report.conversations_deleted == 3 and report.conversations_failed == 0

    async with session_maker() as session:
        assert (await session.execute(select(VoiceSession))).first() is None
        assert (await session.execute(select(VoiceQuota))).first() is None
        assert (await session.execute(select(VoiceQuotaStreaming))).first() is None
        assert (await session.execute(select(User.voice_preferences))).scalar_one() is None
        assert (await session.execute(select(VoiceCreditPack.is_active))).scalar_one() is False
        # Les achats restent : ce sont des pièces de facturation.
        assert (await session.execute(select(VoiceCreditPurchase))).first() is not None
        audit = (await session.execute(select(AuditLog))).scalar_one()
    assert audit.action == "privacy.elevenlabs_purged"
    assert audit.details["voice_sessions_deleted"] == 1
    assert "secret words" not in str(audit.details)


async def test_failed_remote_deletion_keeps_local_rows_for_a_retry(session_maker):
    client = _account()
    client.failing = {"conv-known"}

    report = await run_purge(session_maker, client=client)

    assert report.conversations_failed == 1
    assert not report.remote_complete
    async with session_maker() as session:
        assert (await session.execute(select(VoiceSession))).first() is not None
        assert (await session.execute(select(AuditLog))).first() is None


async def test_without_key_only_local_data_is_purged(session_maker, monkeypatch):
    monkeypatch.setattr(elevenlabs_purge, "purge_key", lambda _key: None)

    report = await run_purge(session_maker)

    assert report.remote_skipped
    async with session_maker() as session:
        assert (await session.execute(select(VoiceSession))).first() is None


async def test_run_once_sets_the_done_flag_and_skips_afterwards(session_maker, monkeypatch):
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(elevenlabs_purge, "purge_key", lambda _key: None)

    first = await run_purge_once(session_maker, redis)
    second = await run_purge_once(session_maker, redis)

    assert first is not None and first.remote_skipped
    assert second is None
    assert await redis.get(DONE_KEY) == "1"
    assert await redis.get(LOCK_KEY) is None


async def test_run_once_skips_while_another_worker_holds_the_lock(session_maker):
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    await redis.set(LOCK_KEY, "1")

    assert await run_purge_once(session_maker, redis) is None
    async with session_maker() as session:
        assert (await session.execute(select(VoiceSession))).first() is not None
