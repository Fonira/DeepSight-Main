"""Durées de conservation (privacy/retention.py) et suppression de compte partagée."""

import os
import sys
from datetime import datetime, timedelta

import pytest

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///test.db")
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-minimum-32-characters-long!")
os.environ.setdefault("MISTRAL_API_KEY", "test-key")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

import fakeredis.aioredis  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine  # noqa: E402

from db.database import (  # noqa: E402
    AnalyticsEvent,
    AuditLog,
    Base,
    TranscriptCache,
    TranscriptCacheChunk,
    User,
    UserSession,
)
from privacy.retention import (  # noqa: E402
    INACTIVITY_DAYS,
    NOTICE_DAYS,
    run_retention,
    run_retention_once_a_day,
)

NOW = datetime(2030, 6, 1, 12, 0, 0)
LONG_AGO = NOW - timedelta(days=INACTIVITY_DAYS + 10)


class Notifier:
    def __init__(self, ok: bool = True):
        self.ok = ok
        self.sent: list[int] = []

    async def __call__(self, user, deletion_date):
        self.sent.append(user.id)
        assert deletion_date == NOW + timedelta(days=NOTICE_DAYS)
        return self.ok


@pytest.fixture
async def maker(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'retention.db').as_posix()}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


async def _add_user(maker, name, *, last_login=LONG_AGO, plan="free", is_admin=False, notice=None):
    async with maker() as session:
        user = User(
            username=name,
            email=f"{name}@example.com",
            password_hash="x",
            plan=plan,
            is_admin=is_admin,
            last_login=last_login,
            created_at=LONG_AGO,
            inactivity_notice_sent_at=notice,
        )
        session.add(user)
        await session.commit()
        return user.id


async def _user(maker, user_id):
    async with maker() as session:
        return await session.get(User, user_id)


async def test_old_statistics_and_audit_logs_are_deleted(maker):
    async with maker() as session:
        session.add_all(
            [
                AnalyticsEvent(event_name="payment_cancel_reason", session_id="s", created_at=NOW - timedelta(days=400)),
                AnalyticsEvent(event_name="payment_cancel_reason", session_id="s", created_at=NOW - timedelta(days=30)),
                AuditLog(action="auth.session_created", created_at=NOW - timedelta(days=370)),
                AuditLog(action="auth.session_created", created_at=NOW - timedelta(days=10)),
            ]
        )
        await session.commit()

    report = await run_retention(maker, now=NOW, notify=Notifier())

    assert report.analytics_deleted == 1
    assert report.audit_logs_deleted == 1
    async with maker() as session:
        assert len((await session.execute(select(AnalyticsEvent))).all()) == 1
        assert len((await session.execute(select(AuditLog))).all()) == 1


async def test_old_transcripts_leave_the_cache(maker):
    async with maker() as session:
        old = TranscriptCache(video_id="old", updated_at=NOW - timedelta(days=400), created_at=NOW - timedelta(days=400))
        fresh = TranscriptCache(video_id="fresh", updated_at=NOW - timedelta(days=20), created_at=NOW - timedelta(days=400))
        session.add_all([old, fresh])
        await session.flush()
        session.add_all(
            [
                TranscriptCacheChunk(cache_id=old.id, transcript_simple="paroles du créateur"),
                TranscriptCacheChunk(cache_id=fresh.id, transcript_simple="récent"),
            ]
        )
        await session.commit()

    report = await run_retention(maker, now=NOW, notify=Notifier())

    assert report.transcripts_deleted == 1
    async with maker() as session:
        assert [row[0] for row in (await session.execute(select(TranscriptCache.video_id))).all()] == ["fresh"]
        chunks = (await session.execute(select(TranscriptCacheChunk.transcript_simple))).scalars().all()
    assert chunks == ["récent"]


async def test_an_inactive_free_account_gets_a_notice(maker):
    user_id = await _add_user(maker, "dormant")
    notifier = Notifier()

    report = await run_retention(maker, now=NOW, notify=notifier)

    assert notifier.sent == [user_id]
    assert report.notices_sent == 1
    assert (await _user(maker, user_id)).inactivity_notice_sent_at == NOW


async def test_no_notice_is_recorded_when_the_email_fails(maker):
    user_id = await _add_user(maker, "dormant")

    report = await run_retention(maker, now=NOW, notify=Notifier(ok=False))

    assert report.notices_sent == 0
    assert (await _user(maker, user_id)).inactivity_notice_sent_at is None


async def test_recent_session_activity_counts_as_activity(maker):
    user_id = await _add_user(maker, "mobile")
    async with maker() as session:
        session.add(
            UserSession(
                user_id=user_id,
                refresh_token_hash="h" * 64,
                last_seen_at=NOW - timedelta(days=5),
                sliding_expires_at=NOW + timedelta(days=30),
                absolute_expires_at=NOW + timedelta(days=90),
            )
        )
        await session.commit()
    notifier = Notifier()

    await run_retention(maker, now=NOW, notify=notifier)

    assert notifier.sent == []


async def test_paid_and_admin_accounts_are_never_touched(maker):
    await _add_user(maker, "payer", plan="pro")
    await _add_user(maker, "boss", is_admin=True)
    notifier = Notifier()

    await run_retention(maker, now=NOW, notify=notifier)

    assert notifier.sent == []


async def test_account_is_deleted_30_days_after_the_notice(maker):
    user_id = await _add_user(maker, "gone", notice=NOW - timedelta(days=NOTICE_DAYS))
    async with maker() as session:
        session.add(AnalyticsEvent(event_name="login", session_id="s", user_id=user_id, created_at=NOW))
        await session.commit()

    report = await run_retention(maker, now=NOW, notify=Notifier())

    assert report.accounts_deleted == 1
    assert await _user(maker, user_id) is None
    async with maker() as session:
        assert (await session.execute(select(AnalyticsEvent))).first() is None
        audit = (await session.execute(select(AuditLog).where(AuditLog.action == "account.deleted"))).scalar_one()
    assert audit.details["reason"] == "inactivity"


async def test_a_notice_waits_30_days(maker):
    user_id = await _add_user(maker, "waiting", notice=NOW - timedelta(days=NOTICE_DAYS - 1))

    report = await run_retention(maker, now=NOW, notify=Notifier())

    assert report.accounts_deleted == 0
    assert await _user(maker, user_id) is not None


async def test_coming_back_cancels_the_notice(maker):
    notice = NOW - timedelta(days=NOTICE_DAYS + 5)
    user_id = await _add_user(maker, "back", last_login=notice + timedelta(days=1), notice=notice)

    report = await run_retention(maker, now=NOW, notify=Notifier())

    assert report.notices_cleared == 1
    user = await _user(maker, user_id)
    assert user is not None and user.inactivity_notice_sent_at is None


async def test_runs_once_a_day_and_never_without_redis(maker):
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)

    assert await run_retention_once_a_day(maker, None, now=NOW) is None
    assert await run_retention_once_a_day(maker, redis, now=NOW) is not None
    assert await run_retention_once_a_day(maker, redis, now=NOW) is None
    assert await run_retention_once_a_day(maker, redis, now=NOW + timedelta(days=1)) is not None
