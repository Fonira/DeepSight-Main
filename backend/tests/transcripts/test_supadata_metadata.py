"""
Durée et miniature des réponses Supadata GET /v1/metadata.

Le format unifié range la durée sous `media.duration` et la miniature sous
`media.thumbnailUrl`. Le code lisait `duration` / `thumbnail` à la racine :
toutes les vidéos passaient pour « durée 0 » (limite invité de 5 min
contournée, routage par durée faussé). Ces tests verrouillent les deux formats.
"""

from contextlib import asynccontextmanager
from unittest.mock import AsyncMock

import httpx
import pytest

from transcripts.supadata_metadata import supadata_media_duration, supadata_thumbnail_url

UNIFIED_YOUTUBE = {
    "platform": "youtube",
    "type": "video",
    "id": "SupaDur0001",
    "title": "Les trous noirs en 10 minutes",
    "author": {"displayName": "Science Chaîne", "username": "science"},
    "stats": {"views": 1200, "likes": 80},
    "media": {"type": "video", "duration": 613, "thumbnailUrl": "https://i.ytimg.com/vi/SupaDur0001/maxresdefault.jpg"},
    "createdAt": "2026-11-01T10:00:00Z",
}


class TestHelpers:
    def test_unified_format(self):
        assert supadata_media_duration(UNIFIED_YOUTUBE) == 613.0
        assert supadata_thumbnail_url(UNIFIED_YOUTUBE).endswith("/maxresdefault.jpg")

    def test_legacy_flat_format(self):
        legacy = {"duration": 42, "thumbnail": "https://example.com/t.jpg"}
        assert supadata_media_duration(legacy) == 42.0
        assert supadata_thumbnail_url(legacy) == "https://example.com/t.jpg"

    def test_media_wins_over_root(self):
        data = {"duration": 10, "media": {"duration": 20}}
        assert supadata_media_duration(data) == 20.0

    @pytest.mark.parametrize(
        "data",
        [None, [], {}, {"media": {"duration": 0}}, {"duration": "n/a"}, {"duration": True}, {"media": "x"}],
    )
    def test_missing_or_invalid(self, data):
        assert supadata_media_duration(data) is None
        assert supadata_thumbnail_url(data) == ""


def _metadata_client(payload):
    """Faux client HTTP : renvoie `payload` sur /v1/metadata, 404 ailleurs."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/metadata":
            return httpx.Response(200, json=payload)
        return httpx.Response(404)

    @asynccontextmanager
    async def client(**kwargs):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            yield c

    return client


@pytest.mark.asyncio
async def test_youtube_video_info_reads_unified_duration(monkeypatch):
    from transcripts import youtube

    monkeypatch.setattr(youtube, "get_supadata_key", lambda: "test-key")
    monkeypatch.setattr(youtube, "shared_http_client", _metadata_client(UNIFIED_YOUTUBE))
    # Si la durée n'était pas lue, le code tomberait sur oEmbed (sans durée).
    monkeypatch.setattr(youtube, "smart_request", AsyncMock(side_effect=AssertionError("oEmbed fallback")))

    info = await youtube.get_video_info("SupaDur0001")

    assert info["duration"] == 613
    assert info["title"] == "Les trous noirs en 10 minutes"
    assert info["channel"] == "Science Chaîne"
    assert info["thumbnail_url"] == "https://i.ytimg.com/vi/SupaDur0001/maxresdefault.jpg"


@pytest.mark.asyncio
async def test_tiktok_video_info_reads_unified_duration(monkeypatch):
    from transcripts import tiktok

    payload = {
        "platform": "tiktok",
        "type": "video",
        "id": "7300000000000000001",
        "title": "3 astuces pour dormir",
        "author": {"displayName": "Coach Sommeil", "username": "coach"},
        "media": {"type": "video", "duration": 47, "thumbnailUrl": "https://p16.tiktokcdn.com/cover.jpeg"},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/metadata":
            return httpx.Response(200, json=payload)
        return httpx.Response(404)

    real_client = httpx.AsyncClient

    def fake_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(tiktok, "get_supadata_key", lambda: "test-key")
    monkeypatch.setattr(tiktok.httpx, "AsyncClient", fake_client)
    monkeypatch.setattr(tiktok, "_get_info_via_oembed", AsyncMock(side_effect=AssertionError("oEmbed")))

    info = await tiktok.get_tiktok_video_info("https://www.tiktok.com/@coach/video/7300000000000000001")

    assert info["duration"] == 47
    assert info["thumbnail_url"] == "https://p16.tiktokcdn.com/cover.jpeg"
    assert info["title"] == "3 astuces pour dormir"
