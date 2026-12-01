"""
Tests pour videos/visual_thumbnails_ocr.py — repli vignettes + OCR Mistral.

Couvre :
- YouTube : choix de la plus grande image disponible par emplacement
  (vignette, ~25 %, ~50 %, ~75 %), positions converties en secondes
- TikTok : couverture via oEmbed
- Cas vides : pas de clé Mistral, aucune image, aucun texte lu
- Nettoyage du markdown renvoyé par Mistral OCR

Aucun appel réseau : images servies par httpx.MockTransport, OCR simulé.
"""

import os
import sys

import httpx
import pytest

_src_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "src"))
if _src_dir not in sys.path:
    sys.path.insert(0, _src_dir)

from videos import visual_thumbnails_ocr as vt  # noqa: E402

VIDEO_ID = "dQw4w9WgXcQ"
YT_URL = f"https://www.youtube.com/watch?v={VIDEO_ID}"


def _jpeg(tag: str) -> bytes:
    """Fausse image (> MIN_IMAGE_BYTES), distincte par tag pour router l'OCR simulé."""
    return b"\xff\xd8" + tag.encode() + b"0" * 4000


def _yt(name: str) -> str:
    return f"{vt.YT_THUMB_BASE}/{VIDEO_ID}/{name}"


@pytest.fixture
def images(monkeypatch):
    """Sert `available` (url → bytes) et simule l'OCR (bytes → texte)."""

    def _install(available, ocr):
        requested = []

        def handler(request: httpx.Request) -> httpx.Response:
            requested.append(str(request.url))
            body = available.get(str(request.url))
            if body is None:
                return httpx.Response(404, content=b"placeholder")
            return httpx.Response(200, content=body)

        transport = httpx.MockTransport(handler)
        monkeypatch.setattr(
            vt,
            "_client",
            lambda timeout: httpx.AsyncClient(transport=transport, timeout=timeout),
        )
        monkeypatch.setattr(vt, "get_mistral_key", lambda: "mistral-test-key")

        async def fake_ocr(data, *, log_tag):
            return ocr.get(data, "")

        monkeypatch.setattr(vt, "_ocr_image", fake_ocr)
        return requested

    return _install


class TestYouTube:
    @pytest.mark.asyncio
    async def test_largest_available_image_per_slot(self, images):
        thumb, frame1, frame2 = _jpeg("thumb"), _jpeg("f1"), _jpeg("f2")
        images(
            available={
                _yt("sddefault.jpg"): thumb,  # maxresdefault absent
                _yt("hq1.jpg"): frame1,  # maxres1 et sd1 absents
                _yt("maxres2.jpg"): frame2,
                # aucune image pour le 3e emplacement
            },
            ocr={thumb: "TITRE CHOC", frame1: "Slide 1 : Introduction", frame2: ""},
        )

        analysis, reason = await vt.run_thumbnails_ocr(
            YT_URL, platform="youtube", video_id=VIDEO_ID, duration_s=400, lang="fr"
        )

        assert reason == "ok"
        assert analysis["source"] == "thumbnails_ocr"
        assert analysis["model_used"] == vt.MISTRAL_OCR_MODEL
        assert analysis["frames_analyzed"] == 3  # 3 images lues, dont une sans texte
        assert analysis["thumbnail_text"] == "TITRE CHOC"
        assert analysis["screen_text"] == [
            {
                "timestamp_s": 100.0,
                "position_pct": 25,
                "text": "Slide 1 : Introduction",
                "visual": "",
                "approx": True,
            }
        ]
        assert analysis["visible_text"] == "TITRE CHOC | Slide 1 : Introduction"
        assert analysis["summary_visual"].startswith("Analyse visuelle partielle")
        assert analysis["key_moments"] == []

    @pytest.mark.asyncio
    async def test_tries_sizes_in_order(self, images):
        requested = images(available={}, ocr={})
        await vt.run_thumbnails_ocr(YT_URL, platform="youtube", video_id=VIDEO_ID)
        thumb_requests = [u for u in requested if "default" in u]
        assert thumb_requests == [_yt("maxresdefault.jpg"), _yt("sddefault.jpg"), _yt("hqdefault.jpg")]

    @pytest.mark.asyncio
    async def test_unknown_duration_keeps_position_only(self, images):
        frame2 = _jpeg("f2")
        images(available={_yt("hq2.jpg"): frame2}, ocr={frame2: "Graphique des ventes"})

        analysis, reason = await vt.run_thumbnails_ocr(YT_URL, platform="youtube", video_id=VIDEO_ID, duration_s=None)

        assert reason == "ok"
        assert analysis["screen_text"][0]["timestamp_s"] is None
        assert analysis["screen_text"][0]["position_pct"] == 50

    @pytest.mark.asyncio
    async def test_english_summary(self, images):
        thumb = _jpeg("thumb")
        images(available={_yt("hqdefault.jpg"): thumb}, ocr={thumb: "BIG NEWS"})
        analysis, _ = await vt.run_thumbnails_ocr(YT_URL, platform="youtube", video_id=VIDEO_ID, lang="en")
        assert analysis["summary_visual"].startswith("Partial visual analysis")

    @pytest.mark.asyncio
    async def test_tiny_placeholder_is_ignored(self, images):
        images(available={_yt("maxresdefault.jpg"): b"tiny"}, ocr={})
        analysis, reason = await vt.run_thumbnails_ocr(YT_URL, platform="youtube", video_id=VIDEO_ID)
        assert (analysis, reason) == (None, "download_failed")

    @pytest.mark.asyncio
    async def test_no_text_returns_none(self, images):
        thumb = _jpeg("thumb")
        images(available={_yt("maxresdefault.jpg"): thumb}, ocr={thumb: ""})
        analysis, reason = await vt.run_thumbnails_ocr(YT_URL, platform="youtube", video_id=VIDEO_ID)
        assert (analysis, reason) == (None, "no_text")

    @pytest.mark.asyncio
    async def test_no_mistral_key(self, images, monkeypatch):
        requested = images(available={}, ocr={})
        monkeypatch.setattr(vt, "get_mistral_key", lambda: "")
        analysis, reason = await vt.run_thumbnails_ocr(YT_URL, platform="youtube", video_id=VIDEO_ID)
        assert (analysis, reason) == (None, "no_mistral_key")
        assert requested == []


class TestTikTok:
    @pytest.mark.asyncio
    async def test_uses_oembed_cover(self, images, monkeypatch):
        cover_url = "https://p16-sign.tiktokcdn.com/cover.jpeg"
        cover = _jpeg("cover")
        images(available={cover_url: cover}, ocr={cover: "3 astuces pour dormir"})

        async def fake_cover(url, *, log_tag):
            return cover_url

        monkeypatch.setattr(vt, "_tiktok_cover_url", fake_cover)

        analysis, reason = await vt.run_thumbnails_ocr(
            "https://www.tiktok.com/@user/video/123",
            platform="tiktok",
            video_id="123",
            duration_s=45,
        )

        assert reason == "ok"
        assert analysis["thumbnail_text"] == "3 astuces pour dormir"
        assert analysis["screen_text"] == []
        assert analysis["frames_analyzed"] == 1

    @pytest.mark.asyncio
    async def test_without_cover(self, images, monkeypatch):
        images(available={}, ocr={})

        async def no_cover(url, *, log_tag):
            return None

        monkeypatch.setattr(vt, "_tiktok_cover_url", no_cover)
        analysis, reason = await vt.run_thumbnails_ocr(
            "https://www.tiktok.com/@user/video/123", platform="tiktok", video_id="123"
        )
        assert (analysis, reason) == (None, "no_images")


class TestCleanOcrText:
    def test_strips_markdown_artifacts(self):
        markdown = "# Titre\n![img-0.jpeg](img-0.jpeg)\n| a | b |\n|---|---|\n**Gras**"
        assert vt.clean_ocr_text(markdown) == "Titre a b Gras"

    def test_truncates(self):
        assert len(vt.clean_ocr_text("mot " * 500, limit=50)) == 50

    def test_empty(self):
        assert vt.clean_ocr_text("") == ""
