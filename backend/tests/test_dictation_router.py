"""Dictée : POST /api/dictation/transcribe (Voxtral simulé, Redis fakeredis)."""

import base64
import os
import sys
from unittest.mock import AsyncMock, MagicMock

import pytest

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///test.db")
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-minimum-32-characters-long!")
os.environ.setdefault("MISTRAL_API_KEY", "test-key")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import fakeredis.aioredis  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

CLIP = base64.b64encode(b"fake-m4a-audio" * 10).decode("ascii")


def _user(uid: int = 1, plan: str = "free") -> MagicMock:
    user = MagicMock()
    user.id = uid
    user.email = f"user{uid}@test.fr"
    user.plan = plan
    user.is_admin = False
    return user


@pytest.fixture
def app():
    from main import app

    yield app
    app.dependency_overrides.clear()


@pytest.fixture
async def fake_redis():
    client = fakeredis.aioredis.FakeRedis(decode_responses=True)
    from core.cache import cache_service

    saved = cache_service.backend
    backend = MagicMock()
    backend.redis = client
    cache_service.backend = backend
    try:
        yield client
    finally:
        cache_service.backend = saved
        await client.flushall()
        await client.aclose()


@pytest.fixture
async def client(app, fake_redis):
    from auth.dependencies import get_current_user

    async def override_user():
        return _user()

    app.dependency_overrides[get_current_user] = override_user
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.fixture
def voxtral(monkeypatch):
    mock = AsyncMock(return_value="  Pourquoi la photosynthèse produit-elle de l'oxygène ?  ")
    monkeypatch.setattr("dictation.service.transcribe_clip", mock)
    return mock


async def test_dictation_returns_the_text(client, voxtral, fake_redis):
    response = await client.post(
        "/api/dictation/transcribe",
        json={"audio_b64": CLIP, "mime": "audio/mp4", "duration_ms": 4200},
    )

    assert response.status_code == 200, response.text
    data = response.json()
    assert data["text"] == "Pourquoi la photosynthèse produit-elle de l'oxygène ?"
    assert data["seconds_left_today"] == 20 * 60 - 5
    assert voxtral.await_args.args[0] == b"fake-m4a-audio" * 10
    assert voxtral.await_args.kwargs["filename"] == "dictation.m4a"


async def test_dictation_accepts_a_data_url(client, voxtral):
    response = await client.post(
        "/api/dictation/transcribe",
        json={"audio_b64": f"data:audio/mp4;base64,{CLIP}", "duration_ms": 1000},
    )
    assert response.status_code == 200


async def test_dictation_requires_an_account(app, fake_redis, voxtral):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anonymous:
        response = await anonymous.post(
            "/api/dictation/transcribe",
            json={"audio_b64": CLIP, "duration_ms": 1000},
        )
    assert response.status_code in (401, 403)
    voxtral.assert_not_awaited()


async def test_dictation_rejects_a_too_long_recording(client, voxtral):
    response = await client.post(
        "/api/dictation/transcribe",
        json={"audio_b64": CLIP, "duration_ms": 121_000},
    )
    assert response.status_code == 413
    voxtral.assert_not_awaited()


async def test_dictation_rejects_an_oversized_file(client, voxtral, monkeypatch):
    monkeypatch.setattr("dictation.service.CLIP_MAX_BYTES", 10)
    response = await client.post(
        "/api/dictation/transcribe",
        json={"audio_b64": CLIP, "duration_ms": 1000},
    )
    assert response.status_code == 413


async def test_silence_gives_422_and_refunds_the_seconds(client, fake_redis, monkeypatch):
    monkeypatch.setattr("dictation.service.transcribe_clip", AsyncMock(return_value="   "))
    response = await client.post(
        "/api/dictation/transcribe",
        json={"audio_b64": CLIP, "duration_ms": 3000},
    )
    assert response.status_code == 422
    keys = await fake_redis.keys("dictation:seconds:1:*")
    assert len(keys) == 1
    assert int(await fake_redis.get(keys[0])) == 0


async def test_voxtral_failure_gives_502(client, monkeypatch):
    from transcripts.voxtral_stt import VoxtralError

    monkeypatch.setattr("dictation.service.transcribe_clip", AsyncMock(side_effect=VoxtralError("down")))
    response = await client.post(
        "/api/dictation/transcribe",
        json={"audio_b64": CLIP, "duration_ms": 3000},
    )
    assert response.status_code == 502


async def test_daily_cap_gives_429(client, voxtral, fake_redis):
    from dictation.service import _quota_key

    await fake_redis.set(_quota_key(1), 20 * 60 - 2)
    response = await client.post(
        "/api/dictation/transcribe",
        json={"audio_b64": CLIP, "duration_ms": 5000},
    )
    assert response.status_code == 429
    assert response.json()["detail"]["code"] == "dictation_quota_exceeded"
    assert int(await fake_redis.get(_quota_key(1))) == 20 * 60 - 2
    voxtral.assert_not_awaited()


async def test_a_low_declared_duration_is_floored_by_the_file_size(client, voxtral, fake_redis):
    from dictation.service import _quota_key

    big = base64.b64encode(b"x" * 160_000).decode("ascii")  # 160 ko ≈ 10 s à 128 kb/s
    response = await client.post(
        "/api/dictation/transcribe",
        json={"audio_b64": big, "duration_ms": 500},
    )
    assert response.status_code == 200
    assert int(await fake_redis.get(_quota_key(1))) == 10


async def test_nothing_is_written_to_the_database(client, voxtral, monkeypatch):
    from db import database

    def _forbidden(*_args, **_kwargs):
        raise AssertionError("la dictée ne doit rien écrire en base")

    monkeypatch.setattr(database, "async_session_maker", _forbidden)
    response = await client.post(
        "/api/dictation/transcribe",
        json={"audio_b64": CLIP, "duration_ms": 1000},
    )
    assert response.status_code == 200
