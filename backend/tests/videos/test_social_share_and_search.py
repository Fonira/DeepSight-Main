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
# Recherche TikTok via Brave
# ═══════════════════════════════════════════════════════════════════════════════

BRAVE_VIDEOS_PAYLOAD = {
    "type": "videos",
    "results": [
        {
            "url": "https://www.tiktok.com/@chef.lyon/video/7312345678901234567?lang=fr",
            "title": "<strong>Recette</strong> de la quenelle | TikTok",
            "description": "La vraie quenelle lyonnaise &amp; sa sauce",
            "page_age": "2026-10-02T10:00:00",
            "thumbnail": {"src": "https://imgs.search.brave.com/abc.jpg"},
            "video": {"duration": "01:05", "views": 12000},
        },
        # Doublon de la même vidéo : ignoré.
        {"url": "https://www.tiktok.com/@chef.lyon/video/7312345678901234567"},
        # Pages qui ne sont pas des vidéos : ignorées.
        {"url": "https://www.tiktok.com/@chef.lyon"},
        {"url": "https://www.tiktok.com/discover/quenelle"},
        {"url": "https://evil.example/@x/video/7312345678901234999"},
        # Compte opposé à la recherche (SOCIAL_SEARCH_OPTOUT).
        {"url": "https://www.tiktok.com/@ne.pas.indexer/video/7312345678901234000"},
        {
            "url": "https://www.tiktok.com/@cuisine/photo/7312345678901234111",
            "title": "cuisine on TikTok",
            "description": "Carrousel de recettes",
            "thumbnail": {"src": "http://insecure.example/thumb.jpg"},
        },
    ],
}


def _patch_brave(monkeypatch, responses):
    """Remplace le client HTTP de la recherche ; mémorise les URL appelées."""
    from videos import intelligent_discovery

    requested = []
    queue = list(responses)

    class FakeClient:
        async def get(self, url, params=None, headers=None, timeout=None):
            requested.append((url, dict(params or {}), dict(headers or {})))
            return queue.pop(0)

    @asynccontextmanager
    async def fake_shared_http_client(**kwargs):
        yield FakeClient()

    monkeypatch.setattr(intelligent_discovery, "shared_http_client", fake_shared_http_client)
    return requested


@pytest.mark.asyncio
async def test_tiktok_search_uses_brave_only(monkeypatch):
    import core.config as config
    from videos.intelligent_discovery import TikTokSearcher

    monkeypatch.setattr(config, "get_brave_key", lambda: "brave-test-key")
    monkeypatch.setenv("SOCIAL_SEARCH_OPTOUT", "@Ne.Pas.Indexer, autre")
    requested = _patch_brave(monkeypatch, [httpx.Response(200, json=BRAVE_VIDEOS_PAYLOAD)])

    results = await TikTokSearcher.search("quenelle", max_results=10, language="fr,en")

    assert [c.video_id for c in results] == ["7312345678901234567", "7312345678901234111"]
    first, carousel = results
    assert first.title == "Recette de la quenelle"
    assert first.description == "La vraie quenelle lyonnaise & sa sauce"
    assert first.channel == "@chef.lyon"
    assert first.duration == 65 and first.view_count == 12000
    assert first.thumbnail_url == "https://imgs.search.brave.com/abc.jpg"
    assert first.source_url == "https://www.tiktok.com/@chef.lyon/video/7312345678901234567"
    assert carousel.source_url.endswith("/photo/7312345678901234111")
    assert carousel.title == "Carrousel de recettes"
    assert carousel.thumbnail_url == ""

    assert len(requested) == 1
    url, params, headers = requested[0]
    assert url.startswith("https://api.search.brave.com/")
    assert params["q"] == "quenelle site:tiktok.com"
    assert params["search_lang"] == "fr" and params["country"] == "FR"
    assert params["safesearch"] == "strict"
    assert headers["X-Subscription-Token"] == "brave-test-key"


@pytest.mark.asyncio
async def test_tiktok_search_falls_back_to_brave_web_index(monkeypatch):
    import core.config as config
    from videos.intelligent_discovery import TikTokSearcher

    monkeypatch.setattr(config, "get_brave_key", lambda: "brave-test-key")
    web_payload = {"web": {"results": [{"url": "https://www.tiktok.com/@a/video/7312345678901234567"}]}}
    requested = _patch_brave(
        monkeypatch,
        [httpx.Response(200, json={"results": []}), httpx.Response(200, json=web_payload)],
    )

    results = await TikTokSearcher.search("climat")

    assert [c.video_id for c in results] == ["7312345678901234567"]
    assert [r[0] for r in requested] == [
        "https://api.search.brave.com/res/v1/videos/search",
        "https://api.search.brave.com/res/v1/web/search",
    ]


@pytest.mark.asyncio
async def test_tiktok_search_without_brave_key_makes_no_request(monkeypatch):
    import core.config as config
    from videos.intelligent_discovery import TikTokSearcher

    monkeypatch.setattr(config, "get_brave_key", lambda: "")
    requested = _patch_brave(monkeypatch, [])
    assert await TikTokSearcher.search("climat") == []
    assert requested == []


@pytest.mark.asyncio
async def test_tiktok_search_works_in_public_data_only_mode(monkeypatch):
    """Brave est une API officielle : la recherche TikTok reste active en prod."""
    import core.config as config
    from videos.intelligent_discovery import TikTokSearcher

    monkeypatch.setenv("PUBLIC_DATA_ONLY", "true")
    monkeypatch.setattr(config, "get_brave_key", lambda: "brave-test-key")
    requested = _patch_brave(monkeypatch, [httpx.Response(200, json=BRAVE_VIDEOS_PAYLOAD)])
    assert await TikTokSearcher.search("quenelle")
    assert all(url.startswith("https://api.search.brave.com/") for url, _, _ in requested)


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
async def test_tiktok_search_unavailable_without_brave(monkeypatch):
    from videos.intelligent_discovery import TikTokSearcher

    monkeypatch.setattr(TikTokSearcher, "is_available", staticmethod(lambda: False))
    response = await _discover("tiktok")
    assert response["unavailable"] is True
    assert response["videos"] == []


@pytest.mark.asyncio
async def test_tiktok_search_endpoint_returns_analyzable_urls(monkeypatch):
    videos_router = _router_module()
    from videos.intelligent_discovery import TikTokSearcher

    monkeypatch.delenv("SOCIAL_SEARCH_OPTOUT", raising=False)
    candidates = TikTokSearcher._to_candidates(BRAVE_VIDEOS_PAYLOAD["results"], 10)
    monkeypatch.setattr(TikTokSearcher, "is_available", staticmethod(lambda: True))
    search = AsyncMock(return_value=candidates)
    monkeypatch.setattr(videos_router.TikTokSearcher, "search", search)

    response = await _discover("tiktok", query="quenelle endpoint test", sort_by="views")

    assert response["platform"] == "tiktok"
    # Tri par vues (12 000 pour la première) ; ordre stable pour les autres.
    assert [v["video_url"] for v in response["videos"]] == [
        "https://www.tiktok.com/@chef.lyon/video/7312345678901234567",
        "https://www.tiktok.com/@ne.pas.indexer/video/7312345678901234000",
        "https://www.tiktok.com/@cuisine/photo/7312345678901234111",
    ]
    assert all(v["quality_score"] == 0 for v in response["videos"])
    assert all(is_supported_video_url(v["video_url"]) for v in response["videos"])
    search.assert_awaited_once()

    # Deuxième appel identique : servi par le cache transitoire, sans Brave.
    again = await _discover("tiktok", query="Quenelle  endpoint test", sort_by="views")
    assert [v["video_id"] for v in again["videos"]] == [v["video_id"] for v in response["videos"]]
    search.assert_awaited_once()
