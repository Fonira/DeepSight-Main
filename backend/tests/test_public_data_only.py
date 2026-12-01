"""
PUBLIC_DATA_ONLY — règle produit « pas de scraping ».

Actif (toujours en production), DeepSight ne garde que Supadata et les API
officielles : chaque point d'entrée de scraping doit sortir tout de suite, sans
lancer yt-dlp, sans appeler Invidious / Piped / Innertube / tikwm / Decodo, et
sans contourner un blocage par proxy.
"""

from contextlib import asynccontextmanager
from unittest.mock import AsyncMock

import httpx
import pytest

from core import config


class _FakeSettings:
    def __init__(self, *, is_production: bool, public_data_only: bool = False):
        self.is_production = is_production
        self.PUBLIC_DATA_ONLY = public_data_only


@pytest.fixture
def public_data_only(monkeypatch):
    monkeypatch.setenv("PUBLIC_DATA_ONLY", "true")


def _forbidden(name: str):
    async def _boom(*args, **kwargs):
        raise AssertionError(f"{name} must not run when PUBLIC_DATA_ONLY is on")

    return _boom


# ═══════════════════════════════════════════════════════════════════════════════
# Résolution du flag
# ═══════════════════════════════════════════════════════════════════════════════


def test_on_by_default_in_production(monkeypatch):
    monkeypatch.delenv("PUBLIC_DATA_ONLY", raising=False)
    monkeypatch.setattr(config, "_settings", _FakeSettings(is_production=True))
    assert config.is_public_data_only() is True


def test_off_by_default_outside_production(monkeypatch):
    monkeypatch.delenv("PUBLIC_DATA_ONLY", raising=False)
    monkeypatch.setattr(config, "_settings", _FakeSettings(is_production=False))
    assert config.is_public_data_only() is False


def test_setting_turns_it_on_outside_production(monkeypatch):
    monkeypatch.delenv("PUBLIC_DATA_ONLY", raising=False)
    monkeypatch.setattr(config, "_settings", _FakeSettings(is_production=False, public_data_only=True))
    assert config.is_public_data_only() is True


@pytest.mark.parametrize("raw,expected", [("true", True), ("1", True), ("on", True), ("false", False), ("0", False)])
def test_env_variable_wins(monkeypatch, raw, expected):
    monkeypatch.setenv("PUBLIC_DATA_ONLY", raw)
    monkeypatch.setattr(config, "_settings", _FakeSettings(is_production=not expected))
    assert config.is_public_data_only() is expected


# ═══════════════════════════════════════════════════════════════════════════════
# Transcriptions
# ═══════════════════════════════════════════════════════════════════════════════


def _patch_youtube_chain(monkeypatch, supadata_result, *, voxtral: bool = False, stt_result=None):
    """Supadata mocké ; chaque méthode de scraping note son appel (la chaîne avale les exceptions).

    `voxtral` simule une clé Mistral (exception « sans sous-titres ») ; `stt_result`
    est ce que renvoie alors transcribe_without_captions.
    """
    from transcripts import youtube

    monkeypatch.setattr(youtube, "TRANSCRIPT_CACHE_AVAILABLE", False)
    monkeypatch.setattr(youtube, "transcript_metrics", None)
    youtube._circuit_breakers.clear()
    monkeypatch.setattr(youtube, "get_transcript_supadata", AsyncMock(return_value=supadata_result))
    monkeypatch.setattr(youtube, "voxtral_stt_enabled", lambda: voxtral)
    monkeypatch.setattr(youtube, "transcribe_without_captions", AsyncMock(return_value=stt_result))
    calls = []
    for name in (
        "get_transcript_ytapi",
        "get_transcript_invidious",
        "get_transcript_piped",
        "get_transcript_ytdlp",
        "get_transcript_ytdlp_auto",
        "get_transcript_whisper",
        "get_transcript_voxtral",
        "get_transcript_deepgram",
    ):
        if hasattr(youtube, name):

            async def _record(*args, _name=name, **kwargs):
                calls.append(_name)
                return None, None, None

            monkeypatch.setattr(youtube, name, _record)
    return youtube, calls


@pytest.mark.asyncio
async def test_youtube_chain_stops_after_supadata(monkeypatch, public_data_only):
    youtube, calls = _patch_youtube_chain(monkeypatch, (None, None, None))

    result = await youtube._get_transcript_with_timestamps_inner("dQw4w9WgXcQ", "supadata-key")

    assert result == (None, None, None)
    assert calls == []
    # Sans Voxtral, Supadata garde sa génération IA (mode auto) et rien d'autre ne tourne.
    assert youtube.get_transcript_supadata.await_args.kwargs["mode"] == "auto"
    youtube.transcribe_without_captions.assert_not_awaited()


@pytest.mark.asyncio
async def test_youtube_chain_returns_supadata_plain_text(monkeypatch, public_data_only):
    youtube, calls = _patch_youtube_chain(monkeypatch, ("texte complet", None, "fr"))

    result = await youtube._get_transcript_with_timestamps_inner("dQw4w9WgXcQ", "supadata-key")

    assert result == ("texte complet", "texte complet", "fr")
    assert calls == []


# ─── Exception du 01/12/2026 : sans sous-titres, Voxtral transcrit l'audio ───


@pytest.mark.asyncio
async def test_youtube_without_captions_goes_to_voxtral(monkeypatch, public_data_only):
    from transcripts.voxtral_stt import NoCaptionTranscript

    stt = NoCaptionTranscript("texte voxtral", "[00:00] texte voxtral", "en", "Voxtral STT")
    youtube, calls = _patch_youtube_chain(monkeypatch, (None, None, None), voxtral=True, stt_result=stt)

    result = await youtube._get_transcript_with_timestamps_inner("dQw4w9WgXcQ", "supadata-key", False, 600, "pro")

    assert result == ("texte voxtral", "[00:00] texte voxtral", "en")
    assert youtube.get_transcript_supadata.await_args.kwargs["mode"] == "native"
    youtube.transcribe_without_captions.assert_awaited_once_with(
        platform="youtube", video_id="dQw4w9WgXcQ", duration=600, user_plan="pro"
    )
    assert calls == []  # aucune méthode de scraping


@pytest.mark.asyncio
async def test_youtube_captions_found_never_reach_voxtral(monkeypatch, public_data_only):
    youtube, calls = _patch_youtube_chain(monkeypatch, ("texte", "[00:00] texte", "fr"), voxtral=True)

    result = await youtube._get_transcript_with_timestamps_inner("dQw4w9WgXcQ", "supadata-key")

    assert result == ("texte", "[00:00] texte", "fr")
    youtube.transcribe_without_captions.assert_not_awaited()


@pytest.mark.asyncio
async def test_youtube_no_captions_does_not_open_the_supadata_circuit(monkeypatch, public_data_only):
    youtube, _ = _patch_youtube_chain(monkeypatch, (None, None, None), voxtral=True)

    for _ in range(10):
        await youtube._get_transcript_with_timestamps_inner("dQw4w9WgXcQ", "supadata-key")

    assert youtube.get_circuit_breaker("supadata").can_execute()
    assert youtube.get_transcript_supadata.await_count == 10


@pytest.mark.asyncio
async def test_youtube_voxtral_failure_returns_nothing(monkeypatch, public_data_only):
    youtube, calls = _patch_youtube_chain(monkeypatch, (None, None, None), voxtral=True, stt_result=None)

    assert await youtube._get_transcript_with_timestamps_inner("dQw4w9WgXcQ", "supadata-key") == (None, None, None)
    assert calls == []


def _patch_tiktok_chain(monkeypatch, *, voxtral: bool, stt_result=None):
    from transcripts import tiktok

    monkeypatch.setattr(tiktok, "TRANSCRIPT_CACHE_AVAILABLE", False)
    monkeypatch.setattr(tiktok, "_circuit_breaker", tiktok.CircuitBreaker())
    monkeypatch.setattr(tiktok, "_get_transcript_supadata_tiktok", AsyncMock(return_value=(None, None, None)))
    monkeypatch.setattr(tiktok, "voxtral_stt_enabled", lambda: voxtral)
    monkeypatch.setattr(tiktok, "transcribe_without_captions", AsyncMock(return_value=stt_result))
    for name in ("_download_with_retry", "download_audio_ytdlp", "_download_audio_direct", "_download_video_bytes"):
        monkeypatch.setattr(tiktok, name, _forbidden(name))
    return tiktok


@pytest.mark.asyncio
async def test_tiktok_without_captions_goes_to_voxtral(monkeypatch, public_data_only):
    from transcripts.voxtral_stt import NoCaptionTranscript

    url = "https://www.tiktok.com/@user/video/7300000000000000000"
    stt = NoCaptionTranscript("texte voxtral", "[00:00] texte voxtral", "fr", "Voxtral STT")
    tiktok = _patch_tiktok_chain(monkeypatch, voxtral=True, stt_result=stt)

    result = await tiktok.get_tiktok_transcript(url, "7300000000000000000", duration=45, user_plan="expert")

    assert result == ("texte voxtral", "[00:00] texte voxtral", "fr")
    assert tiktok._get_transcript_supadata_tiktok.await_args.kwargs["mode"] == "native"
    tiktok.transcribe_without_captions.assert_awaited_once_with(
        platform="tiktok", video_id="7300000000000000000", url=url, duration=45, user_plan="expert"
    )


@pytest.mark.asyncio
async def test_tiktok_without_voxtral_stops_after_supadata(monkeypatch, public_data_only):
    tiktok = _patch_tiktok_chain(monkeypatch, voxtral=False)

    result = await tiktok.get_tiktok_transcript("https://www.tiktok.com/@user/video/7300000000000000000")

    assert result == (None, None, None)
    assert tiktok._get_transcript_supadata_tiktok.await_args.kwargs["mode"] == "auto"
    tiktok.transcribe_without_captions.assert_not_awaited()


@pytest.mark.asyncio
async def test_resilient_extractor_only_tries_supadata(monkeypatch, public_data_only):
    from transcripts import ultra_resilient as ur

    called = []
    extractor = ur.UltraResilientTranscriptExtractor()
    for attr in dir(extractor):
        if attr.startswith("_method_"):

            async def _fail(video_id, languages, _name=attr):
                called.append(_name)
                raise RuntimeError("no transcript")

            monkeypatch.setattr(extractor, attr, _fail)

    try:
        await extractor.extract("dQw4w9WgXcQ")
    except Exception:
        pass  # the extractor may raise once every method failed; only the calls matter here

    assert called == ["_method_supadata_api"]


@pytest.mark.asyncio
async def test_audio_download_disabled(public_data_only):
    from transcripts.audio_utils import download_audio_ytdlp

    assert await download_audio_ytdlp("https://www.youtube.com/watch?v=dQw4w9WgXcQ") == (None, ".mp3")


# ═══════════════════════════════════════════════════════════════════════════════
# Recherche, commentaires, pages externes, académique
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_discovery_searches_disabled(public_data_only):
    from images.screenshot_detection import _ytdlp_search, _ytdlp_search_tiktok
    from videos.intelligent_discovery import YouTubeSearcher

    assert await YouTubeSearcher.search("climat") == []
    # TikTokSearcher passe par l'API Brave (officielle) : elle reste active en
    # mode PUBLIC_DATA_ONLY (voir tests/videos/test_social_share_and_search.py).
    assert await _ytdlp_search("climat") is None
    assert await _ytdlp_search_tiktok("climat") is None


@pytest.mark.asyncio
async def test_comment_scrapers_disabled(public_data_only):
    from comments.tiktok_scraper import fetch_tiktok_comments
    from comments.youtube_scraper import fetch_youtube_comments
    from videos.youtube_comments import fetch_youtube_comments as fetch_with_ytdlp

    yt = await fetch_youtube_comments("dQw4w9WgXcQ")
    tt = await fetch_tiktok_comments("7300000000000000000")

    assert yt.disabled is True and yt.platform == "youtube"
    assert tt.disabled is True and tt.platform == "tiktok"
    assert await fetch_with_ytdlp("dQw4w9WgXcQ") == []


@pytest.mark.asyncio
async def test_external_pages_disabled(public_data_only):
    from videos.external_pages.orchestrator import extract_external_pages

    video_info = {"description": "Source : https://example.org/etude", "title": "T", "channel": "C"}
    assert await extract_external_pages(video_info, user_plan="expert") is None


@pytest.mark.asyncio
async def test_scholar_crawl_disabled_even_with_decodo_key(monkeypatch, public_data_only):
    from academic.aggregator import AcademicAggregator
    from academic.schemas import AcademicSearchRequest

    monkeypatch.setenv("DECODO_SCRAPING_API_KEY", "test-decodo-key")
    aggregator = AcademicAggregator()

    async def _empty(query, request):
        return []

    for name in ("_search_openalex", "_search_crossref", "_search_semantic_scholar", "_search_arxiv"):
        monkeypatch.setattr(aggregator, name, _empty)
    scholar_calls = []

    async def _record_scholar(query, request):
        scholar_calls.append(query)
        return []

    monkeypatch.setattr(aggregator, "_search_scholar", _record_scholar)

    response = await aggregator.search(AcademicSearchRequest(keywords=["test"], deep_search=True), user_plan="expert")

    assert "scholar" not in response.sources_queried
    assert scholar_calls == []


# ═══════════════════════════════════════════════════════════════════════════════
# Pas de contournement de blocage
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_smart_request_does_not_fall_back_to_proxy(monkeypatch, public_data_only):
    from core import http_client

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text="blocked")

    @asynccontextmanager
    async def fake_shared_client(**kwargs):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            yield client

    @asynccontextmanager
    async def forbidden_proxy(*args, **kwargs):
        raise AssertionError("proxy fallback must not run when PUBLIC_DATA_ONLY is on")
        yield  # pragma: no cover

    monkeypatch.setattr(http_client, "shared_http_client", fake_shared_client)
    monkeypatch.setattr(http_client, "get_proxied_client", forbidden_proxy)

    response = await http_client.smart_request("GET", "https://www.youtube.com/oembed", provider="youtube_oembed")

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_video_info_skips_invidious(monkeypatch, public_data_only):
    """Sans métadonnées Supadata, get_video_info ne doit pas interroger Invidious."""
    from transcripts import youtube

    requested = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        return httpx.Response(404)

    @asynccontextmanager
    async def recording_client(**kwargs):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            yield client

    monkeypatch.setattr(youtube, "get_supadata_key", lambda: "")
    monkeypatch.setattr(youtube, "shared_http_client", recording_client)
    monkeypatch.setattr(youtube, "smart_request", AsyncMock(return_value=httpx.Response(404)))

    await youtube.get_video_info("dQw4w9WgXcQ")

    assert not any("/api/v1/videos/" in url for url in requested), requested


@pytest.mark.asyncio
async def test_playlists_stop_after_supadata(monkeypatch, public_data_only):
    from transcripts import youtube

    requested = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        return httpx.Response(404)

    @asynccontextmanager
    async def recording_client(**kwargs):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            yield client

    monkeypatch.setattr(youtube, "get_playlist_videos_supadata", AsyncMock(return_value=[]))
    monkeypatch.setattr(youtube, "get_playlist_info_supadata", AsyncMock(return_value=None))
    monkeypatch.setattr(youtube, "shared_http_client", recording_client)

    assert await youtube.get_playlist_videos("PL123") == []
    info = await youtube.get_playlist_info("PL123")

    assert info["video_count"] == 0
    assert requested == []


@pytest.mark.asyncio
async def test_tiktok_metadata_falls_back_to_oembed_only(monkeypatch, public_data_only):
    from transcripts import tiktok

    oembed = {"title": "oEmbed title", "duration": 0}
    monkeypatch.setattr(tiktok, "get_supadata_key", lambda: "")
    monkeypatch.setattr(tiktok, "_get_info_via_oembed", AsyncMock(return_value=oembed))

    info = await tiktok.get_tiktok_video_info("https://www.tiktok.com/@user/video/7300000000000000000")

    assert info == oembed
    assert await tiktok.get_tiktok_account_context("user") is None
