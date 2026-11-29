"""
Monitoring — le test Brave est facturé : il doit être mis en cache.

Le job tourne toutes les 5 min sur chaque worker et /api/health/status est
public. Sans cache, chaque passage consomme une requête Brave payante.
"""

from unittest.mock import AsyncMock

import pytest

from monitoring import checks


@pytest.fixture(autouse=True)
def _fresh_cache():
    checks._reset_brave_probe_cache()
    yield
    checks._reset_brave_probe_cache()


def _ok():
    return {
        "name": "web_search",
        "status": "operational",
        "latency_ms": 12.0,
        "message": None,
        "last_checked": "2026-11-29T00:00:00+00:00",
    }


def _degraded():
    return {
        "name": "web_search",
        "status": "degraded",
        "latency_ms": 12.0,
        "message": "HTTP 429",
        "last_checked": "2026-11-29T00:00:00+00:00",
    }


@pytest.mark.asyncio
async def test_brave_probe_runs_once_then_served_from_cache(monkeypatch):
    monkeypatch.setattr("core.config.BRAVE_SEARCH_API_KEY", "brave-key")
    monkeypatch.setattr("core.config.MISTRAL_API_KEY", "mistral-key")
    probe = AsyncMock(return_value=_ok())
    monkeypatch.setattr(checks, "_probe_brave", probe)

    first = await checks.check_web_search()
    for _ in range(5):
        again = await checks.check_web_search()

    assert first["status"] == "operational"
    assert again["status"] == "operational"
    probe.assert_called_once()


@pytest.mark.asyncio
async def test_failed_probe_is_retried_after_short_ttl(monkeypatch):
    monkeypatch.setattr("core.config.BRAVE_SEARCH_API_KEY", "brave-key")
    monkeypatch.setattr("core.config.MISTRAL_API_KEY", "mistral-key")
    probe = AsyncMock(side_effect=[_degraded(), _ok()])
    monkeypatch.setattr(checks, "_probe_brave", probe)

    clock = {"now": 1000.0}
    monkeypatch.setattr(checks, "_clock", lambda: clock["now"])

    assert (await checks.check_web_search())["status"] == "degraded"
    clock["now"] += checks.BRAVE_PROBE_TTL_FAIL_S - 1
    assert (await checks.check_web_search())["status"] == "degraded"
    assert probe.call_count == 1

    clock["now"] += 2
    assert (await checks.check_web_search())["status"] == "operational"
    assert probe.call_count == 2


@pytest.mark.asyncio
async def test_no_probe_without_brave_key(monkeypatch):
    monkeypatch.setattr("core.config.BRAVE_SEARCH_API_KEY", "")
    probe = AsyncMock()
    monkeypatch.setattr(checks, "_probe_brave", probe)

    result = await checks.check_web_search()

    assert result["status"] == "disabled"
    probe.assert_not_called()
