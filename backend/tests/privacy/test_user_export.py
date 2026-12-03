"""Export des données du compte (GET /api/auth/me/export, auth/export.py)."""

import io
import json
import os
import sys
import zipfile
from datetime import datetime, timedelta

import pytest

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///test.db")
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-minimum-32-characters-long!")
os.environ.setdefault("MISTRAL_API_KEY", "test-key")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine  # noqa: E402

from auth.export import build_user_export_zip  # noqa: E402
from db.database import (  # noqa: E402
    Base,
    ChatMessage,
    PushToken,
    StudySession,
    Summary,
    User,
    UserSession,
    UserStudyStats,
)

NOW = datetime(2026, 12, 3, 10, 0, 0)


@pytest.fixture
async def maker(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'export.db').as_posix()}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


async def test_export_contains_the_users_data_without_secrets(maker):
    async with maker() as session:
        user = User(username="alice", email="alice@example.com", password_hash="bcrypt-secret")
        session.add(user)
        await session.flush()
        summary = Summary(
            user_id=user.id,
            video_id="abc",
            video_title="La photosynthèse",
            summary_content="Contenu de l'analyse",
            notes="ma note",
            platform="youtube",
        )
        session.add(summary)
        await session.flush()
        session.add_all(
            [
                ChatMessage(user_id=user.id, summary_id=summary.id, role="user", content="Question dictée"),
                ChatMessage(user_id=user.id, summary_id=None, role="user", content="Hors analyse"),
                UserSession(
                    user_id=user.id,
                    refresh_token_hash="r" * 64,
                    ip_hash="i" * 64,
                    device_label="iPhone",
                    sliding_expires_at=NOW + timedelta(days=30),
                    absolute_expires_at=NOW + timedelta(days=90),
                ),
                PushToken(user_id=user.id, token="ExponentPushToken[abcdefghijklmnop]", platform="ios"),
                UserStudyStats(user_id=user.id, total_xp=120),
                StudySession(user_id=user.id, summary_id=summary.id, session_type="flashcards", cards_reviewed=8),
            ]
        )
        await session.commit()

        archive = zipfile.ZipFile(io.BytesIO(await build_user_export_zip(session, user)))

    names = set(archive.namelist())
    assert {"README.md", "user.json", "analyses.json", "chats.json", "study.json", "devices.json"} <= names
    assert {"push_tokens.json", "transactions.json", "audit_logs.json"} <= names

    analyses = json.loads(archive.read("analyses.json"))
    assert analyses[0]["video_title"] == "La photosynthèse"
    assert analyses[0]["content"] == "Contenu de l'analyse"
    assert analyses[0]["notes"] == "ma note"
    assert len(json.loads(archive.read("chats.json"))) == 2
    study = json.loads(archive.read("study.json"))
    assert study["stats"][0]["total_xp"] == 120
    assert study["sessions"][0]["cards_reviewed"] == 8
    assert json.loads(archive.read("devices.json"))[0]["device"] == "iPhone"
    assert json.loads(archive.read("push_tokens.json"))[0]["token_start"] == "ExponentPush…"

    everything = b"".join(archive.read(name) for name in names).decode("utf-8")
    assert "bcrypt-secret" not in everything
    assert "r" * 64 not in everything
    assert "i" * 64 not in everything
    assert "abcdefghijklmnop" not in everything
    assert "maximeleparc3@proton.me" in archive.read("README.md").decode("utf-8")
