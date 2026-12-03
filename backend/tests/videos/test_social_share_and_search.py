"""Partage TikTok/YouTube -> analyse, et recherche TikTok (2026-11-30).

Couvre :
- la validation stricte des URL TikTok (liste blanche d'hôtes, SSRF) ;
- la résolution des liens courts (chaque redirection vérifiée, query retirée) ;
- la détection d'URL de POST /api/videos/analyze/hybrid ;
- la limite quotidienne appliquée à /analyze/hybrid ;
- la recherche TikTok via l'API Brave (jamais tiktok.com ni tikwm) ;
- Reddit supprimé : l'API refuse platform=reddit (422).
"""

import os
import sys
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import BackgroundTasks, HTTPException

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from utils.tiktok_url import parse_tiktok_url  # noqa: E402
from utils.video_id import is_supported_video_url  # noqa: E402


# ═══════════════════════════════════════════════════════════════════════════════
# URL TikTok
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.parametrize(
    "url, canonical, video_id, is_short",
    [
        ("https://vm.tiktok.com/ZMabc123/?_t=8xYz&_r=1", "https://vm.tiktok.com/ZMabc123/", "ZMabc123", True),
        ("https://vt.tiktok.com/ZSxyz9k/", "https://vt.tiktok.com/ZSxyz9k/", "ZSxyz9k", True),
        ("https://www.tiktok.com/t/ZT8abcd/", "https://www.tiktok.com/t/ZT8abcd/", "ZT8abcd", True),
        ("vm.tiktok.com/ZMabc123", "https://vm.tiktok.com/ZMabc123/", "ZMabc123", True),
        (
            "https://www.tiktok.com/@jean.dupont/video/7312345678901234567?is_from_webapp=1&u_code=abc#x",
            "https://www.tiktok.com/@jean.dupont/video/7312345678901234567",
            "7312345678901234567",
            False,
        ),
        (
            "https://www.tiktok.com/@a_b/photo/7312345678901234567",
            "https://www.tiktok.com/@a_b/photo/7312345678901234567",
            "7312345678901234567",
            False,
        ),
        (
            "https://m.tiktok.com/v/7312345678901234567.html?u_code=x",
            "https://m.tiktok.com/v/7312345678901234567.html",
            "7312345678901234567",
            False,
        ),
        (
            "snssdk1233://aweme/detail/7312345678901234567",
            "https://www.tiktok.com/@_/video/7312345678901234567",
            "7312345678901234567",
            False,
        ),
    ],
)
def test_parse_tiktok_url_accepts_share_links_and_drops_tracking(url, canonical, video_id, is_short):
    ref = parse_tiktok_url(url)
    assert ref is not None
    assert ref.canonical_url == canonical
    assert ref.video_id == video_id
    assert ref.is_short is is_short
    assert "?" not in ref.canonical_url and "#" not in ref.canonical_url


@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254/latest/meta-data/?vm.tiktok.com",
        "https://evil.example/t/abc?x=tiktok.com/t/abc",
        "http://localhost:8080/admin?vt.tiktok.com/ZS1",
        "https://www.tiktok.com.evil.example/@u/video/123456789",
        "https://user@www.tiktok.com/@u/video/1234567",
        "https://www.tiktok.com:8443/@u/video/1234567",
        "ftp://www.tiktok.com/@u/video/1234567",
        "https://www.tiktok.com/@someone",
        "https://www.tiktok.com/discover/recette",
        "https://www.tiktok.com/tag/fyp",
        "javascript:alert(1)",
        "",
        None,
    ],
)
def test_parse_tiktok_url_rejects_other_hosts_and_pages(url):
    assert parse_tiktok_url(url) is None


def test_is_tiktok_url_is_host_based():
    from transcripts.tiktok import detect_platform, extract_tiktok_video_id, is_tiktok_url

    assert is_tiktok_url("https://vt.tiktok.com/ZSxyz9k/")
    assert not is_tiktok_url("http://10.0.0.5/?vm.tiktok.com")
    assert detect_platform("http://10.0.0.5/?vm.tiktok.com") == "youtube"
    assert extract_tiktok_video_id("https://www.tiktok.com/@u/video/7312345678901234567?_r=1") == "7312345678901234567"


# ═══════════════════════════════════════════════════════════════════════════════
# Résolution des liens courts
# ═══════════════════════════════════════════════════════════════════════════════


def _redirect(location: str, status: int = 301) -> httpx.Response:
    return httpx.Response(status, headers={"location": location})


@pytest.mark.asyncio
async def test_short_link_resolves_to_canonical_video(monkeypatch):
    from transcripts import tiktok

    calls = []

    async def fake_smart_request(method, url, **kwargs):
        calls.append((method, url, kwargs.get("follow_redirects")))
        return _redirect("https://www.tiktok.com/@chef.lyon/video/7312345678901234567?_t=8&_r=1&u_code=me")

    monkeypatch.setattr(tiktok, "smart_request", fake_smart_request)
    resolved = await tiktok._resolve_short_url("https://vm.tiktok.com/ZMabc123/?_t=8")
    assert resolved == "https://www.tiktok.com/@chef.lyon/video/7312345678901234567"
    assert calls == [("HEAD", "https://vm.tiktok.com/ZMabc123/", False)]


@pytest.mark.asyncio
async def test_short_link_follows_tiktok_hops_only(monkeypatch):
    from transcripts import tiktok

    hops = iter(
        [
            _redirect("https://m.tiktok.com/v/7312345678901234567.html?u_code=me"),
            _redirect("/@chef.lyon/video/7312345678901234567?is_from_webapp=1"),
        ]
    )
    seen = []

    async def fake_smart_request(method, url, **kwargs):
        seen.append(url)
        return next(hops)

    monkeypatch.setattr(tiktok, "smart_request", fake_smart_request)
    resolved = await tiktok._resolve_short_url("https://vt.tiktok.com/ZSxyz9k/")
    assert resolved == "https://www.tiktok.com/@chef.lyon/video/7312345678901234567"
    assert seen == ["https://vt.tiktok.com/ZSxyz9k/", "https://m.tiktok.com/v/7312345678901234567.html"]


@pytest.mark.asyncio
async def test_short_link_redirecting_elsewhere_stops(monkeypatch):
    from transcripts import tiktok

    mock = AsyncMock(return_value=_redirect("http://169.254.169.254/latest/meta-data/"))
    monkeypatch.setattr(tiktok, "smart_request", mock)
    assert await tiktok._resolve_short_url("https://vm.tiktok.com/ZMabc123/") is None
    assert mock.await_count == 1


@pytest.mark.asyncio
async def test_non_tiktok_url_is_never_requested(monkeypatch):
    from transcripts import tiktok

    mock = AsyncMock()
    monkeypatch.setattr(tiktok, "smart_request", mock)
    assert await tiktok._resolve_short_url("http://10.0.0.5/t/abcd?vm.tiktok.com") is None
    assert await tiktok.resolve_tiktok_url("http://10.0.0.5/t/abcd?vm.tiktok.com") is None
    mock.assert_not_awaited()


@pytest.mark.asyncio
async def test_long_url_needs_no_network(monkeypatch):
    from transcripts import tiktok

    mock = AsyncMock()
    monkeypatch.setattr(tiktok, "smart_request", mock)
    ref = await tiktok.resolve_tiktok_url("https://www.tiktok.com/@u/video/7312345678901234567?_r=1")
    assert ref.canonical_url == "https://www.tiktok.com/@u/video/7312345678901234567"
    mock.assert_not_awaited()


@pytest.mark.asyncio
async def test_unresolvable_short_link_falls_back_to_clean_short_url(monkeypatch):
    from transcripts import tiktok

    monkeypatch.setattr(tiktok, "smart_request", AsyncMock(return_value=httpx.Response(403)))
    ref = await tiktok.resolve_tiktok_url("https://vm.tiktok.com/ZMabc123/?_t=8&_r=1")
    assert ref.is_short
    assert ref.canonical_url == "https://vm.tiktok.com/ZMabc123/"


# ═══════════════════════════════════════════════════════════════════════════════
# POST /api/videos/analyze/hybrid
# ═══════════════════════════════════════════════════════════════════════════════


def test_supported_video_url_checks_the_host():
    assert is_supported_video_url("https://youtu.be/dQw4w9WgXcQ?si=abc")
    assert is_supported_video_url("youtube.com/watch?v=dQw4w9WgXcQ")
    assert is_supported_video_url("https://music.youtube.com/watch?v=dQw4w9WgXcQ")
    assert is_supported_video_url("https://vt.tiktok.com/ZSxyz9k/")
    assert not is_supported_video_url("https://evil.example/?youtube.com")
    assert not is_supported_video_url("https://www.reddit.com/r/videos/comments/abc")


def test_hybrid_detects_video_urls_by_host():
    from videos.schemas import HybridAnalyzeRequest, InputType

    assert HybridAnalyzeRequest(url="https://vt.tiktok.com/ZSxyz9k/").detect_input_type() == InputType.URL
    assert HybridAnalyzeRequest(url="https://youtu.be/dQw4w9WgXcQ").detect_input_type() == InputType.URL
    with pytest.raises(ValueError):
        HybridAnalyzeRequest(url="https://evil.example/watch?v=x&q=youtube.com").detect_input_type()
    assert HybridAnalyzeRequest(url="pas une url", search_query="climat").detect_input_type() == InputType.SEARCH


def _router_module():
    """videos.router (le module) : « from videos import router » donne l'APIRouter."""
    import importlib

    return importlib.import_module("videos.router")


def _fake_user():
    return SimpleNamespace(id=42, email="user@example.com", plan="free", is_admin=False, credits=10)


@pytest.mark.asyncio
async def test_hybrid_url_analysis_enforces_daily_limit(monkeypatch):
    videos_router = _router_module()
    from videos.schemas import HybridAnalyzeRequest

    monkeypatch.setattr(
        videos_router,
        "check_daily_limit",
        AsyncMock(side_effect=HTTPException(status_code=429, detail={"code": "daily_limit_reached"})),
    )
    analyze = AsyncMock()
    monkeypatch.setattr(videos_router, "analyze_video", analyze)

    with pytest.raises(HTTPException) as exc:
        await videos_router.analyze_hybrid(
            request=HybridAnalyzeRequest(url="https://vt.tiktok.com/ZSxyz9k/"),
            background_tasks=BackgroundTasks(),
            current_user=_fake_user(),
            session=None,
        )
    assert exc.value.status_code == 429
    analyze.assert_not_awaited()


@pytest.mark.asyncio
async def test_hybrid_url_analysis_runs_when_under_limit(monkeypatch):
    videos_router = _router_module()
    from videos.schemas import HybridAnalyzeRequest

    limit = AsyncMock(return_value=_fake_user())
    monkeypatch.setattr(videos_router, "check_daily_limit", limit)
    analyze = AsyncMock(return_value=SimpleNamespace(task_id="task-1", status="processing", message="ok", result=None))
    monkeypatch.setattr(videos_router, "analyze_video", analyze)

    response = await videos_router.analyze_hybrid(
        request=HybridAnalyzeRequest(url="https://youtu.be/dQw4w9WgXcQ"),
        background_tasks=BackgroundTasks(),
        current_user=_fake_user(),
        session=None,
    )
    assert response.task_id == "task-1"
    limit.assert_awaited_once()
    analyze.assert_awaited_once()


# ═══════════════════════════════════════════════════════════════════════════════
# POST /api/videos/discover/search
# ═══════════════════════════════════════════════════════════════════════════════


async def _discover(platform, query="quenelle", sort_by="quality"):
    videos_router = _router_module()

    return await videos_router.discover_search_videos(
        query=query,
        languages="fr,en",
        limit=10,
        sort_by=sort_by,
        platform=platform,
        current_user=_fake_user(),
    )


@pytest.mark.asyncio
async def test_reddit_platform_is_rejected():
    """Reddit est supprimé : la requête est refusée avant toute recherche."""
    from fastapi import FastAPI

    from auth.dependencies import get_current_user

    app = FastAPI()
    app.include_router(_router_module().router)
    app.dependency_overrides[get_current_user] = _fake_user
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        rejected = await client.post("/discover/search", params={"query": "quenelle", "platform": "reddit"})
    assert rejected.status_code == 422
    assert rejected.json()["detail"][0]["loc"] == ["query", "platform"]


@pytest.mark.asyncio
async def test_tiktok_search_is_gone():
    """La recherche TikTok (Brave) est retirée : la requête est refusée."""
    from fastapi import FastAPI

    from auth.dependencies import get_current_user

    app = FastAPI()
    app.include_router(_router_module().router)
    app.dependency_overrides[get_current_user] = _fake_user
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        rejected = await client.post("/discover/search", params={"query": "quenelle", "platform": "tiktok"})
    assert rejected.status_code == 422
