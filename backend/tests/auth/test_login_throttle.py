"""Frein au bruteforce réparti sur un même compte (toutes IP confondues)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

import auth.login_throttle as throttle


@pytest.fixture(autouse=True)
def local_only(monkeypatch):
    monkeypatch.setattr(throttle, "_redis_client", lambda: None)
    monkeypatch.setattr(throttle, "_local", {})
    yield


async def test_locks_after_max_failures_and_is_case_insensitive():
    for _ in range(throttle.MAX_FAILURES - 1):
        await throttle.record_failure("Victim@Example.com")
    assert await throttle.seconds_locked("victim@example.com") == 0
    await throttle.record_failure("victim@example.com ")
    assert 0 < await throttle.seconds_locked("VICTIM@example.com") <= throttle.WINDOW_SECONDS


async def test_other_accounts_are_not_locked():
    for _ in range(throttle.MAX_FAILURES):
        await throttle.record_failure("victim@example.com")
    assert await throttle.seconds_locked("someone@example.com") == 0


async def test_success_resets_the_counter():
    for _ in range(throttle.MAX_FAILURES - 1):
        await throttle.record_failure("me@example.com")
    await throttle.reset("me@example.com")
    await throttle.record_failure("me@example.com")
    assert await throttle.seconds_locked("me@example.com") == 0


async def test_lock_expires_with_the_window(monkeypatch):
    now = [1_000_000.0]
    monkeypatch.setattr(throttle.time, "time", lambda: now[0])
    for _ in range(throttle.MAX_FAILURES):
        await throttle.record_failure("me@example.com")
    assert await throttle.seconds_locked("me@example.com") > 0
    now[0] += throttle.WINDOW_SECONDS + 1
    assert await throttle.seconds_locked("me@example.com") == 0


class _FakeRedis:
    def __init__(self):
        self.values: dict[str, int] = {}
        self.ttls: dict[str, int] = {}

    async def get(self, key):
        value = self.values.get(key)
        return None if value is None else str(value)

    async def incr(self, key):
        self.values[key] = self.values.get(key, 0) + 1
        return self.values[key]

    async def expire(self, key, seconds):
        self.ttls[key] = seconds

    async def ttl(self, key):
        return self.ttls.get(key, -1)

    async def delete(self, key):
        self.values.pop(key, None)
        self.ttls.pop(key, None)


async def test_redis_backend(monkeypatch):
    redis = _FakeRedis()
    monkeypatch.setattr(throttle, "_redis_client", lambda: redis)
    for _ in range(throttle.MAX_FAILURES):
        await throttle.record_failure("me@example.com")
    assert await throttle.seconds_locked("me@example.com") == throttle.WINDOW_SECONDS
    await throttle.reset("me@example.com")
    assert await throttle.seconds_locked("me@example.com") == 0


# ─── Endpoint /api/auth/login ──────────────────────────────────────────────────


async def test_login_endpoint_counts_failures_then_refuses():
    from auth.router import login

    data = SimpleNamespace(email="victim@example.com", password="wrong")
    failing = AsyncMock(return_value=(False, None, "❌ Email ou mot de passe incorrect", None))
    with patch("auth.router.authenticate_user", failing):
        for _ in range(throttle.MAX_FAILURES):
            with pytest.raises(HTTPException) as exc:
                await login(data, session=AsyncMock())
            assert exc.value.status_code == 401
        with pytest.raises(HTTPException) as exc:
            await login(data, session=AsyncMock())
    assert exc.value.status_code == 429
    assert int(exc.value.headers["Retry-After"]) > 0
    # Le mot de passe n'est même plus testé pendant le blocage
    assert failing.await_count == throttle.MAX_FAILURES


async def test_unverified_email_is_not_counted_as_a_failure():
    from auth.router import login

    data = SimpleNamespace(email="new@example.com", password="right")
    user = SimpleNamespace(email="new@example.com")
    unverified = AsyncMock(return_value=(False, user, "📧 VERIFICATION_REQUIRED", None))
    with patch("auth.router.authenticate_user", unverified):
        for _ in range(throttle.MAX_FAILURES + 2):
            with pytest.raises(HTTPException) as exc:
                await login(data, session=AsyncMock())
            assert exc.value.status_code == 403
