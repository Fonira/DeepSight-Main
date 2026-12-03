"""
Client Supadata partagé (transcripts.supadata_transcript) — endpoint unifié /v1/transcript.

Verrouille : le paramètre `mode`, le 206 « pas de sous-titres », les segments en
liste (offset en ms) → texte horodaté, les travaux asynchrones (202 + jobId), et
la régression TikTok où `content` en liste levait une exception (`.strip()`).
"""

from __future__ import annotations

import httpx
import pytest

from transcripts import supadata_transcript as st

SEGMENTS = [
    {"lang": "fr", "text": "bonjour à toutes et à tous", "offset": 7440, "duration": 2990},
    {"lang": "fr", "text": "aujourd'hui on parle d'énergie", "offset": 9050, "duration": 2200},
    {"lang": "fr", "text": "une minute plus tard autre sujet", "offset": 65000, "duration": 3000},
]


@pytest.fixture
def fake_supadata(monkeypatch):
    """Installe un transport httpx simulé ; renvoie la liste des requêtes reçues."""
    requests: list[httpx.Request] = []
    state: dict = {"handler": None}

    def transport_handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return state["handler"](request)

    def _client(timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(transport_handler), timeout=timeout)

    monkeypatch.setattr(st, "_client", _client)
    monkeypatch.setattr(st, "get_supadata_key", lambda: "test-key")
    monkeypatch.setattr(st, "POLL_INTERVAL_SECONDS", 0.001)

    def install(handler):
        state["handler"] = handler
        return requests

    return install


@pytest.mark.asyncio
async def test_native_mode_without_captions_returns_none(fake_supadata):
    requests = fake_supadata(lambda r: httpx.Response(206, json={"error": "transcript-unavailable"}))

    assert await st.fetch_supadata_transcript("https://www.youtube.com/watch?v=abcdefghijk", mode="native") is None
    assert requests[0].url.params["mode"] == "native"
    assert requests[0].url.params["url"] == "https://www.youtube.com/watch?v=abcdefghijk"
    assert requests[0].headers["x-api-key"] == "test-key"


@pytest.mark.asyncio
async def test_segment_list_gives_text_and_timestamps(fake_supadata):
    fake_supadata(lambda r: httpx.Response(200, json={"content": SEGMENTS, "lang": "fr"}))

    simple, timestamped, lang = await st.fetch_supadata_transcript("https://x", mode="native")

    assert simple.startswith("bonjour à toutes et à tous aujourd'hui")
    assert timestamped.startswith("[00:07] bonjour")
    assert "[01:05] une minute plus tard" in timestamped
    assert lang == "fr"


@pytest.mark.asyncio
async def test_plain_text_content_has_no_timestamps(fake_supadata):
    fake_supadata(
        lambda r: httpx.Response(200, json={"content": "un texte brut assez long pour compter", "lang": "en"})
    )

    assert await st.fetch_supadata_transcript("https://x", mode="auto") == (
        "un texte brut assez long pour compter",
        None,
        "en",
    )


@pytest.mark.asyncio
async def test_async_job_is_polled_until_completed(fake_supadata):
    polls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/transcript":
            return httpx.Response(202, json={"jobId": "job-1"})
        assert request.url.path == "/v1/transcript/job-1"
        polls["n"] += 1
        if polls["n"] == 1:
            return httpx.Response(200, json={"status": "active"})
        return httpx.Response(200, json={"status": "completed", "content": SEGMENTS, "lang": "fr"})

    requests = fake_supadata(handler)

    result = await st.fetch_supadata_transcript("https://x", mode="generate")

    assert result is not None and result[1].startswith("[00:07]")
    assert requests[0].url.params["mode"] == "generate"
    assert polls["n"] == 2


@pytest.mark.asyncio
async def test_failed_job_returns_none(fake_supadata):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/transcript":
            return httpx.Response(202, json={"jobId": "job-2"})
        return httpx.Response(200, json={"status": "failed", "error": {"error": "internal-error"}})

    fake_supadata(handler)

    assert await st.fetch_supadata_transcript("https://x", mode="generate") is None


@pytest.mark.asyncio
async def test_job_still_running_after_poll_timeout_returns_none(fake_supadata):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/transcript":
            return httpx.Response(202, json={"jobId": "job-3"})
        return httpx.Response(200, json={"status": "queued"})

    requests = fake_supadata(handler)

    assert await st.fetch_supadata_transcript("https://x", mode="generate", poll_timeout=0.005) is None
    polls = max(1, int(0.005 // st.POLL_INTERVAL_SECONDS))
    assert len(requests) == 1 + polls  # requête initiale + interrogations bornées


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 402, 429, 500])
async def test_http_errors_return_none(fake_supadata, status):
    fake_supadata(lambda r: httpx.Response(status, json={"error": "x"}))

    assert await st.fetch_supadata_transcript("https://x", mode="native") is None


@pytest.mark.asyncio
async def test_network_error_returns_none(fake_supadata):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    fake_supadata(handler)

    assert await st.fetch_supadata_transcript("https://x", mode="native") is None


@pytest.mark.asyncio
async def test_too_short_transcript_returns_none(fake_supadata):
    fake_supadata(lambda r: httpx.Response(200, json={"content": [{"text": "ok", "offset": 0}], "lang": "fr"}))

    assert await st.fetch_supadata_transcript("https://x", mode="native") is None


@pytest.mark.asyncio
async def test_no_api_key_skips_the_request(fake_supadata, monkeypatch):
    requests = fake_supadata(lambda r: httpx.Response(200, json={}))
    monkeypatch.setattr(st, "get_supadata_key", lambda: "")

    assert await st.fetch_supadata_transcript("https://x", mode="native") is None
    assert requests == []


# ═══════════════════════════════════════════════════════════════════════════════
# TikTok — régression : `content` en liste ne doit plus faire perdre la transcription
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_tiktok_supadata_reads_segment_list(fake_supadata):
    from transcripts import tiktok

    requests = fake_supadata(lambda r: httpx.Response(200, json={"content": SEGMENTS, "lang": "fr"}))

    simple, timestamped, lang = await tiktok._get_transcript_supadata_tiktok(
        "https://www.tiktok.com/@user/video/7300000000000000000", "7300000000000000000", mode="native"
    )

    assert simple.startswith("bonjour")
    assert timestamped.startswith("[00:07] bonjour")
    assert lang == "fr"
    assert requests[0].url.params["mode"] == "native"


@pytest.mark.asyncio
async def test_tiktok_supadata_plain_text_keeps_text_in_both_channels(fake_supadata):
    from transcripts import tiktok

    fake_supadata(lambda r: httpx.Response(200, json={"content": "texte brut sans horodatage du tout", "lang": "fr"}))

    simple, timestamped, _ = await tiktok._get_transcript_supadata_tiktok(
        "https://www.tiktok.com/@u/video/1234567", "1"
    )

    assert simple == timestamped == "texte brut sans horodatage du tout"
