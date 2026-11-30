"""Plafond journalier global des analyses sans compte (invité, démo)."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

import core.anonymous_budget as budget


@pytest.fixture(autouse=True)
def no_redis(monkeypatch):
    monkeypatch.setattr(budget, "_redis_client", lambda: None)
    monkeypatch.setattr(budget, "_local_counts", {})
    yield


DAY_1 = datetime(2026, 11, 30, 10, tzinfo=timezone.utc)
DAY_2 = datetime(2026, 12, 1, 0, 5, tzinfo=timezone.utc)


async def test_cap_is_enforced_per_day(monkeypatch):
    monkeypatch.setenv("ANON_DAILY_CAP_GUEST_ANALYSIS", "2")
    assert await budget.consume_anonymous_budget(budget.GUEST_ANALYSIS, now=DAY_1)
    assert await budget.consume_anonymous_budget(budget.GUEST_ANALYSIS, now=DAY_1)
    assert not await budget.consume_anonymous_budget(budget.GUEST_ANALYSIS, now=DAY_1)
    # Nouveau jour UTC : compteur remis à zéro
    assert await budget.consume_anonymous_budget(budget.GUEST_ANALYSIS, now=DAY_2)


async def test_kinds_are_counted_separately(monkeypatch):
    monkeypatch.setenv("ANON_DAILY_CAP_GUEST_ANALYSIS", "1")
    monkeypatch.setenv("ANON_DAILY_CAP_DEMO_ANALYSIS", "1")
    assert await budget.consume_anonymous_budget(budget.GUEST_ANALYSIS, now=DAY_1)
    assert await budget.consume_anonymous_budget(budget.DEMO_ANALYSIS, now=DAY_1)
    assert not await budget.consume_anonymous_budget(budget.GUEST_ANALYSIS, now=DAY_1)


async def test_zero_disables_the_cap(monkeypatch):
    monkeypatch.setenv("ANON_DAILY_CAP_DEMO_ANALYSIS", "0")
    for _ in range(5):
        assert await budget.consume_anonymous_budget(budget.DEMO_ANALYSIS, now=DAY_1)


def test_default_and_invalid_values(monkeypatch):
    monkeypatch.delenv("ANON_DAILY_CAP_GUEST_ANALYSIS", raising=False)
    assert budget.daily_cap(budget.GUEST_ANALYSIS) == 500
    monkeypatch.setenv("ANON_DAILY_CAP_GUEST_ANALYSIS", "beaucoup")
    assert budget.daily_cap(budget.GUEST_ANALYSIS) == 500


class _FakeRedis:
    def __init__(self, fail: bool = False):
        self.counts: dict[str, int] = {}
        self.expiry: dict[str, int] = {}
        self.fail = fail

    async def incr(self, key):
        if self.fail:
            raise ConnectionError("redis down")
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key]

    async def expire(self, key, seconds):
        self.expiry[key] = seconds


async def test_redis_counter_is_shared_and_expires(monkeypatch):
    redis = _FakeRedis()
    monkeypatch.setattr(budget, "_redis_client", lambda: redis)
    monkeypatch.setenv("ANON_DAILY_CAP_GUEST_ANALYSIS", "1")
    assert await budget.consume_anonymous_budget(budget.GUEST_ANALYSIS, now=DAY_1)
    assert not await budget.consume_anonymous_budget(budget.GUEST_ANALYSIS, now=DAY_1)
    key = "deepsight:anon_budget:guest_analysis:20261130"
    assert redis.counts[key] == 2
    assert redis.expiry[key] == 2 * 86400


async def test_redis_failure_uses_local_counter(monkeypatch):
    monkeypatch.setattr(budget, "_redis_client", lambda: _FakeRedis(fail=True))
    monkeypatch.setenv("ANON_DAILY_CAP_GUEST_ANALYSIS", "1")
    assert await budget.consume_anonymous_budget(budget.GUEST_ANALYSIS, now=DAY_1)
    assert not await budget.consume_anonymous_budget(budget.GUEST_ANALYSIS, now=DAY_1)
