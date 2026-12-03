"""
Tests pour videos/visual_integration.py — Phase 2 backend integration.

Couvre :
- Helpers purs : _current_period, get_quota_for_plan, format_visual_context_for_prompt
- can_consume : Free refusé, Expert OK illimité, Pro avec/sans quota dépassé
- maybe_enrich_with_visual : flag off, not_supported, plan_not_allowed, Supadata Extract,
  repli vignettes + OCR Mistral, durée via /v1/metadata (refonte 2026-12-01)
- Mode ultra opt-in (Sprint C 2026-05-11) : grille adaptative + select_mode
- Logs WARNING explicites sur tous les silent skips (Sprint C 2026-05-11)
"""

import logging
import os
import sys
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

_src_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "src"))
if _src_dir not in sys.path:
    sys.path.insert(0, _src_dir)


# ═══════════════════════════════════════════════════════════════════════════════
# 🛠️ Helpers purs
# ═══════════════════════════════════════════════════════════════════════════════


class TestCurrentPeriod:
    def test_format_yyyy_mm(self):
        from videos.visual_integration import _current_period

        period = _current_period()
        assert len(period) == 7
        assert period[4] == "-"
        year, month = period.split("-")
        assert 2024 <= int(year) <= 2030
        assert 1 <= int(month) <= 12


class TestGetQuotaForPlan:
    def test_free_returns_zero(self):
        from videos.visual_integration import get_quota_for_plan

        assert get_quota_for_plan("free") == 0
        assert get_quota_for_plan("FREE") == 0
        assert get_quota_for_plan("") == 0
        assert get_quota_for_plan(None) == 0

    def test_pro_returns_30(self):
        from videos.visual_integration import get_quota_for_plan

        assert get_quota_for_plan("pro") == 30

    def test_expert_returns_none_unlimited(self):
        from videos.visual_integration import get_quota_for_plan

        assert get_quota_for_plan("expert") is None

    def test_legacy_aliases(self):
        from videos.visual_integration import get_quota_for_plan

        assert get_quota_for_plan("starter") == 30
        assert get_quota_for_plan("plus") == 30


class TestFormatVisualContextForPrompt:
    def test_status_not_ok_returns_empty(self):
        from videos.visual_integration import (
            STATUS_PLAN_NOT_ALLOWED,
            format_visual_context_for_prompt,
        )

        assert format_visual_context_for_prompt({"status": STATUS_PLAN_NOT_ALLOWED}) == ""
        assert format_visual_context_for_prompt({}) == ""

    def test_ok_with_full_analysis(self):
        from videos.visual_integration import STATUS_OK, format_visual_context_for_prompt

        result = {
            "status": STATUS_OK,
            "analysis": {
                "visual_hook": "Plan large lumineux",
                "visual_structure": "talking_head",
                "summary_visual": "Vidéo posée plan unique",
                "key_moments": [
                    {"timestamp_s": 1.0, "description": "Entrée écran", "type": "hook"},
                    {"timestamp_s": 12.5, "description": "Reveal", "type": "reveal"},
                ],
                "visible_text": "DeepSight",
            },
        }
        out = format_visual_context_for_prompt(result)
        assert "COUCHE VISUELLE" in out
        assert "Plan large lumineux" in out
        assert "talking_head" in out
        assert "DeepSight" in out
        assert "[1.0s][hook]" in out
        assert "[12.5s][reveal]" in out

    def test_caps_at_8_moments(self):
        from videos.visual_integration import STATUS_OK, format_visual_context_for_prompt

        moments = [
            {"timestamp_s": float(i), "description": f"m{i}", "type": "peak"}
            for i in range(20)
        ]
        result = {
            "status": STATUS_OK,
            "analysis": {"key_moments": moments, "visual_hook": "x"},
        }
        out = format_visual_context_for_prompt(result)
        # m0..m7 présents, m8+ absents
        assert "m0" in out
        assert "m7" in out
        assert "m8" not in out

    def test_screen_text_timeline_supadata(self):
        from videos.visual_integration import STATUS_OK, format_visual_context_for_prompt

        result = {
            "status": STATUS_OK,
            "analysis": {
                "source": "supadata_extract",
                "summary_visual": "Slides commentées",
                "screen_text": [
                    {"timestamp_s": 0, "text": "Plan du cours", "visual": "Slide de titre"},
                    {"timestamp_s": 95.0, "text": "", "visual": "Démonstration dans le terminal"},
                    {"timestamp_s": 3725, "text": "Merci", "visual": ""},
                ],
                "visible_text": "Plan du cours | Merci",
            },
        }
        out = format_visual_context_for_prompt(result)
        assert "regardée image par image" in out
        assert "Texte et images à l'écran (relevés horodatés) :" in out
        assert "  • [00:00] « Plan du cours » — Slide de titre" in out
        assert "  • [01:35] Démonstration dans le terminal" in out
        assert "  • [1:02:05] « Merci »" in out
        # Le texte brut n'est pas répété quand les relevés horodatés sont là.
        assert "Texte visible à l'écran" not in out

    def test_thumbnails_fallback_block(self):
        from videos.visual_integration import STATUS_OK, format_visual_context_for_prompt

        result = {
            "status": STATUS_OK,
            "analysis": {
                "source": "thumbnails_ocr",
                "thumbnail_text": "TITRE CHOC",
                "screen_text": [
                    {"timestamp_s": 100.0, "position_pct": 25, "text": "Slide 1", "visual": "", "approx": True},
                    {"timestamp_s": None, "position_pct": 50, "text": "Slide 2", "visual": "", "approx": True},
                ],
                "visible_text": "TITRE CHOC | Slide 1 | Slide 2",
            },
        }
        out = format_visual_context_for_prompt(result)
        assert "couverture visuelle partielle" in out
        assert "  • [≈ 01:40] « Slide 1 »" in out
        assert "  • [≈ 50 % de la vidéo] « Slide 2 »" in out
        assert "Texte de la vignette : TITRE CHOC" in out
        assert "Texte visible à l'écran" not in out

    def test_screen_text_block_is_bounded(self):
        from videos import visual_integration as vi

        entries = [{"timestamp_s": float(i), "text": "x" * 500, "visual": ""} for i in range(100)]
        out = vi.format_visual_context_for_prompt({"status": vi.STATUS_OK, "analysis": {"screen_text": entries}})
        assert "(relevés suivants omis)" in out
        assert len(out) < vi.MAX_SCREEN_TEXT_PROMPT_CHARS + 1000


# ═══════════════════════════════════════════════════════════════════════════════
# 🚦 can_consume — plan gating + quota
# ═══════════════════════════════════════════════════════════════════════════════


def _make_user(plan: str, user_id: int = 1):
    user = MagicMock()
    user.id = user_id
    user.plan = plan
    return user


def _make_db_with_quota(count_value):
    """Mock AsyncSession qui renvoie une row quota avec count=count_value."""
    db = AsyncMock()
    quota_row = SimpleNamespace(user_id=1, period="2026-05", count=count_value)

    result_mock = MagicMock()
    result_mock.scalar_one_or_none = MagicMock(return_value=quota_row)

    db.execute = AsyncMock(return_value=result_mock)
    db.flush = AsyncMock()
    return db


def _make_db_with_no_quota_row():
    """Mock qui renvoie None la première fois (création requise), puis row avec count=0."""
    db = AsyncMock()
    result_mock = MagicMock()
    result_mock.scalar_one_or_none = MagicMock(return_value=None)
    db.execute = AsyncMock(return_value=result_mock)
    db.flush = AsyncMock()
    return db


class TestCanConsume:
    @pytest.mark.asyncio
    async def test_free_refused(self):
        from videos.visual_integration import STATUS_PLAN_NOT_ALLOWED, can_consume

        db = AsyncMock()
        user = _make_user("free")
        allowed, reason = await can_consume(db, user)
        assert allowed is False
        assert reason == STATUS_PLAN_NOT_ALLOWED

    @pytest.mark.asyncio
    async def test_admin_allowed_whatever_the_plan(self):
        """L'admin passe même en Free et sans regarder le quota (comme la limite d'analyses)."""
        from videos.visual_integration import STATUS_OK, can_consume

        db = AsyncMock()
        user = _make_user("free")
        user.is_admin = True
        allowed, reason = await can_consume(db, user)
        assert allowed is True
        assert reason == STATUS_OK
        db.execute.assert_not_called()

    @pytest.mark.asyncio
    async def test_expert_unlimited_no_db_check(self):
        from videos.visual_integration import STATUS_OK, can_consume

        db = AsyncMock()
        user = _make_user("expert")
        allowed, reason = await can_consume(db, user)
        assert allowed is True
        assert reason == STATUS_OK
        # Pas d'appel DB pour Expert (illimité)
        db.execute.assert_not_called()

    @pytest.mark.asyncio
    async def test_pro_under_quota_allowed(self):
        from videos.visual_integration import STATUS_OK, can_consume

        db = _make_db_with_quota(count_value=10)
        user = _make_user("pro")
        allowed, reason = await can_consume(db, user)
        assert allowed is True
        assert reason == STATUS_OK

    @pytest.mark.asyncio
    async def test_pro_at_quota_limit_refused(self):
        from videos.visual_integration import STATUS_QUOTA_EXCEEDED, can_consume

        db = _make_db_with_quota(count_value=30)  # Pile au cap
        user = _make_user("pro")
        allowed, reason = await can_consume(db, user)
        assert allowed is False
        assert reason == STATUS_QUOTA_EXCEEDED

    @pytest.mark.asyncio
    async def test_pro_no_row_yet_allowed(self):
        from videos.visual_integration import STATUS_OK, can_consume

        db = _make_db_with_no_quota_row()
        user = _make_user("pro")
        allowed, reason = await can_consume(db, user)
        assert allowed is True
        assert reason == STATUS_OK


# Résultats types des deux sources de la couche visuelle.
SUPADATA_ANALYSIS = {
    "visual_hook": "Titre plein écran",
    "visual_structure": "slides",
    "key_moments": [],
    "visible_text": "Plan du cours | 1. Définitions",
    "visual_seo_indicators": {},
    "summary_visual": "Slides commentées",
    "model_used": "supadata-extract",
    "frames_analyzed": 2,
    "frames_downsampled": False,
    "screen_text": [
        {"timestamp_s": 0.0, "text": "Plan du cours", "visual": "Slide de titre"},
        {"timestamp_s": 30.0, "text": "1. Définitions", "visual": "Slide à puces"},
    ],
    "source": "supadata_extract",
}

THUMBS_ANALYSIS = {
    "visual_hook": "",
    "visual_structure": "",
    "key_moments": [],
    "visible_text": "TITRE CHOC",
    "visual_seo_indicators": {},
    "summary_visual": "Analyse visuelle partielle",
    "model_used": "mistral-ocr-latest",
    "frames_analyzed": 4,
    "frames_downsampled": False,
    "screen_text": [],
    "thumbnail_text": "TITRE CHOC",
    "source": "thumbnails_ocr",
}


def _patch_sources(monkeypatch, *, supadata=(None, "too_long", 0), thumbs=(None, "no_text"), metadata_duration=None):
    """Remplace Supadata Extract, le repli vignettes et /v1/metadata ; renvoie les appels reçus."""
    from videos import visual_integration as vi

    calls = {"supadata": [], "thumbs": [], "metadata": []}

    async def fake_supadata(url, **kwargs):
        calls["supadata"].append({"url": url, **kwargs})
        return supadata

    async def fake_thumbs(url, **kwargs):
        calls["thumbs"].append({"url": url, **kwargs})
        return thumbs

    async def fake_metadata(url, **kwargs):
        calls["metadata"].append(url)
        return metadata_duration

    monkeypatch.setattr(vi, "run_supadata_extract", fake_supadata)
    monkeypatch.setattr(vi, "run_thumbnails_ocr", fake_thumbs)
    monkeypatch.setattr(vi, "fetch_duration_via_metadata", fake_metadata)
    monkeypatch.setattr(vi, "is_supadata_visual_enabled", lambda: True)
    return calls


# ═══════════════════════════════════════════════════════════════════════════════
# 🔌 maybe_enrich_with_visual — failure & happy paths
# ═══════════════════════════════════════════════════════════════════════════════


class TestMaybeEnrichWithVisual:
    @pytest.mark.asyncio
    async def test_flag_off_returns_disabled(self):
        from videos.visual_integration import (
            STATUS_DISABLED,
            maybe_enrich_with_visual,
        )

        db = AsyncMock()
        user = _make_user("pro")
        result = await maybe_enrich_with_visual(
            db, user, "https://www.youtube.com/watch?v=dQw4w9WgXcQ", flag_enabled=False
        )
        assert result["status"] == STATUS_DISABLED

    @pytest.mark.asyncio
    async def test_free_plan_returns_plan_not_allowed(self):
        from videos.visual_integration import (
            STATUS_PLAN_NOT_ALLOWED,
            maybe_enrich_with_visual,
        )

        db = AsyncMock()
        user = _make_user("free")
        result = await maybe_enrich_with_visual(
            db, user, "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        )
        assert result["status"] == STATUS_PLAN_NOT_ALLOWED

    @pytest.mark.asyncio
    async def test_unsupported_platform_returns_not_supported(self, monkeypatch):
        """Vimeo (et tout host non YouTube/TikTok) → STATUS_NOT_SUPPORTED."""
        from videos import visual_integration as vi
        from videos.visual_integration import STATUS_NOT_SUPPORTED

        db = AsyncMock()
        user = _make_user("expert")  # Bypass quota
        result = await vi.maybe_enrich_with_visual(
            db, user, "https://vimeo.com/123456789"
        )
        assert result["status"] == STATUS_NOT_SUPPORTED

    @pytest.mark.asyncio
    async def test_quota_exceeded(self):
        from videos.visual_integration import (
            STATUS_QUOTA_EXCEEDED,
            maybe_enrich_with_visual,
        )

        db = _make_db_with_quota(count_value=30)
        user = _make_user("pro")
        result = await maybe_enrich_with_visual(
            db, user, "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        )
        assert result["status"] == STATUS_QUOTA_EXCEEDED

    @pytest.mark.asyncio
    async def test_extract_failed(self, monkeypatch):
        """Supadata inutilisable et aucun texte sur les vignettes → EXTRACT_FAILED."""
        from videos import visual_integration as vi
        from videos.visual_integration import STATUS_EXTRACT_FAILED

        _patch_sources(monkeypatch, supadata=(None, "too_long", 0), thumbs=(None, "no_text"))

        result = await vi.maybe_enrich_with_visual(
            AsyncMock(),
            _make_user("expert"),
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            duration_hint=7200.0,
        )

        assert result["status"] == STATUS_EXTRACT_FAILED
        assert result["video_id"] == "dQw4w9WgXcQ"
        assert result["supadata_reason"] == "too_long"
        assert result["fallback_reason"] == "no_text"

    @pytest.mark.asyncio
    async def test_happy_path_supadata(self, monkeypatch):
        """Supadata Extract OK → STATUS_OK, pas de repli, quota incrémenté."""
        from videos import visual_integration as vi
        from videos.visual_integration import STATUS_OK

        calls = _patch_sources(monkeypatch, supadata=(SUPADATA_ANALYSIS, "ok", 50))

        result = await vi.maybe_enrich_with_visual(
            _make_db_with_no_quota_row(),
            _make_user("expert"),
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            duration_hint=600.0,
        )

        assert result["status"] == STATUS_OK
        assert result["video_id"] == "dQw4w9WgXcQ"
        assert result["platform"] == "youtube"
        assert result["visual_mode"] == "supadata_extract"
        assert result["frame_count"] == 2
        assert result["model_used"] == "supadata-extract"
        assert result["duration_s"] == 600.0
        assert result["supadata_credits"] == 50
        assert result["quota_count_after"] == 1
        assert result["analysis"] is SUPADATA_ANALYSIS
        assert "elapsed_s" in result
        supadata_call = calls["supadata"][0]
        assert supadata_call["url"] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        assert supadata_call["duration_s"] == 600.0
        assert supadata_call["plan"] == "expert"
        assert supadata_call["lang"] == "fr"
        assert calls["thumbs"] == []
        assert calls["metadata"] == []  # durée connue : pas d'appel /v1/metadata

    @pytest.mark.asyncio
    async def test_fallback_to_thumbnails_ocr(self, monkeypatch):
        """Supadata refusé (réserve de crédits) → vignettes + OCR Mistral."""
        from videos import visual_integration as vi
        from videos.visual_integration import STATUS_OK

        calls = _patch_sources(monkeypatch, supadata=(None, "credit_reserve", 0), thumbs=(THUMBS_ANALYSIS, "ok"))

        result = await vi.maybe_enrich_with_visual(
            _make_db_with_no_quota_row(),
            _make_user("pro"),
            "https://youtu.be/dQw4w9WgXcQ",
            duration_hint=300.0,
            lang="en",
        )

        assert result["status"] == STATUS_OK
        assert result["visual_mode"] == "thumbnails_ocr"
        assert result["supadata_reason"] == "credit_reserve"
        assert result["model_used"] == "mistral-ocr-latest"
        thumbs_call = calls["thumbs"][0]
        assert thumbs_call["url"] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        assert thumbs_call["platform"] == "youtube"
        assert thumbs_call["video_id"] == "dQw4w9WgXcQ"
        assert thumbs_call["duration_s"] == 300.0
        assert thumbs_call["lang"] == "en"

    @pytest.mark.asyncio
    async def test_shorts_url_is_canonicalized(self, monkeypatch):
        from videos import visual_integration as vi

        calls = _patch_sources(monkeypatch, supadata=(SUPADATA_ANALYSIS, "ok", 5))

        await vi.maybe_enrich_with_visual(
            _make_db_with_no_quota_row(),
            _make_user("expert"),
            "https://www.youtube.com/shorts/dQw4w9WgXcQ?feature=share",
            duration_hint=40.0,
        )

        assert calls["supadata"][0]["url"] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"

    @pytest.mark.asyncio
    async def test_duration_fetched_when_hint_missing(self, monkeypatch):
        """Sans durée amont → GET /v1/metadata, puis la durée part à Supadata."""
        from videos import visual_integration as vi

        calls = _patch_sources(monkeypatch, supadata=(SUPADATA_ANALYSIS, "ok", 30), metadata_duration=321.0)

        result = await vi.maybe_enrich_with_visual(
            _make_db_with_no_quota_row(), _make_user("expert"), "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        )

        assert calls["metadata"] == ["https://www.youtube.com/watch?v=dQw4w9WgXcQ"]
        assert calls["supadata"][0]["duration_s"] == 321.0
        assert result["duration_s"] == 321.0

    @pytest.mark.asyncio
    async def test_unknown_duration_passes_none(self, monkeypatch):
        """Durée introuvable → Supadata reçoit None (il refuse) et le repli tourne quand même."""
        from videos import visual_integration as vi

        calls = _patch_sources(
            monkeypatch,
            supadata=(None, "unknown_duration", 0),
            thumbs=(THUMBS_ANALYSIS, "ok"),
            metadata_duration=None,
        )

        result = await vi.maybe_enrich_with_visual(
            _make_db_with_no_quota_row(),
            _make_user("expert"),
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            duration_hint=0,
        )

        assert calls["supadata"][0]["duration_s"] is None
        assert calls["thumbs"][0]["duration_s"] is None
        assert result["visual_mode"] == "thumbnails_ocr"
        assert result["duration_s"] is None

    @pytest.mark.asyncio
    async def test_metadata_skipped_when_supadata_disabled(self, monkeypatch):
        from videos import visual_integration as vi

        calls = _patch_sources(
            monkeypatch,
            supadata=(None, "disabled", 0),
            thumbs=(THUMBS_ANALYSIS, "ok"),
            metadata_duration=99.0,
        )
        monkeypatch.setattr(vi, "is_supadata_visual_enabled", lambda: False)

        await vi.maybe_enrich_with_visual(
            _make_db_with_no_quota_row(), _make_user("expert"), "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        )

        assert calls["metadata"] == []


# ═══════════════════════════════════════════════════════════════════════════════
# 🔍 _detect_visual_platform — routing par URL
# ═══════════════════════════════════════════════════════════════════════════════


class TestDetectVisualPlatform:
    def test_youtube_watch_url(self):
        from videos.visual_integration import _detect_visual_platform

        assert _detect_visual_platform("https://www.youtube.com/watch?v=dQw4w9WgXcQ") == "youtube"

    def test_youtube_short_url(self):
        from videos.visual_integration import _detect_visual_platform

        assert _detect_visual_platform("https://youtu.be/dQw4w9WgXcQ") == "youtube"

    def test_youtube_shorts_url(self):
        from videos.visual_integration import _detect_visual_platform

        assert _detect_visual_platform("https://www.youtube.com/shorts/dQw4w9WgXcQ") == "youtube"

    def test_tiktok_canonical_url(self):
        from videos.visual_integration import _detect_visual_platform

        assert _detect_visual_platform("https://www.tiktok.com/@user/video/12345") == "tiktok"

    def test_tiktok_short_url(self):
        from videos.visual_integration import _detect_visual_platform

        assert _detect_visual_platform("https://vm.tiktok.com/ABCDE/") == "tiktok"

    def test_vimeo_returns_unknown(self):
        from videos.visual_integration import _detect_visual_platform

        assert _detect_visual_platform("https://vimeo.com/123456") == "unknown"

    def test_empty_url_returns_unknown(self):
        from videos.visual_integration import _detect_visual_platform

        assert _detect_visual_platform("") == "unknown"


# ═══════════════════════════════════════════════════════════════════════════════
# 🎵 maybe_enrich_with_visual — branche TikTok
# ═══════════════════════════════════════════════════════════════════════════════

TIKTOK_URL = "https://www.tiktok.com/@khaby.lame/video/7459716872551976210"


class TestMaybeEnrichWithVisualTiktok:
    @pytest.mark.asyncio
    async def test_tiktok_extract_failed(self, monkeypatch):
        """Supadata échoue et pas de couverture lisible → EXTRACT_FAILED, crédits tracés."""
        from videos import visual_integration as vi
        from videos.visual_integration import STATUS_EXTRACT_FAILED

        _patch_sources(monkeypatch, supadata=(None, "job_failed:invalid-request", 5), thumbs=(None, "no_images"))

        result = await vi.maybe_enrich_with_visual(AsyncMock(), _make_user("expert"), TIKTOK_URL, duration_hint=30.0)

        assert result["status"] == STATUS_EXTRACT_FAILED
        assert result["platform"] == "tiktok"
        assert result["video_id"] == "7459716872551976210"
        assert result["supadata_credits"] == 5

    @pytest.mark.asyncio
    async def test_tiktok_happy_path(self, monkeypatch):
        """TikTok : l'URL d'origine part telle quelle à Supadata."""
        from videos import visual_integration as vi
        from videos.visual_integration import STATUS_OK

        calls = _patch_sources(monkeypatch, supadata=(SUPADATA_ANALYSIS, "ok", 5))

        result = await vi.maybe_enrich_with_visual(
            _make_db_with_no_quota_row(), _make_user("expert"), TIKTOK_URL, duration_hint=15.0
        )

        assert result["status"] == STATUS_OK
        assert result["platform"] == "tiktok"
        assert result["visual_mode"] == "supadata_extract"
        assert calls["supadata"][0]["url"] == TIKTOK_URL

    @pytest.mark.asyncio
    async def test_tiktok_fallback_uses_platform_and_id(self, monkeypatch):
        from videos import visual_integration as vi

        calls = _patch_sources(monkeypatch, supadata=(None, "too_long", 0), thumbs=(THUMBS_ANALYSIS, "ok"))

        await vi.maybe_enrich_with_visual(
            _make_db_with_no_quota_row(), _make_user("pro"), TIKTOK_URL, duration_hint=1500.0
        )

        thumbs_call = calls["thumbs"][0]
        assert thumbs_call["url"] == TIKTOK_URL
        assert thumbs_call["platform"] == "tiktok"
        assert thumbs_call["video_id"] == "7459716872551976210"


# ═══════════════════════════════════════════════════════════════════════════════
# 🎚️ Mode par plan + crédits différenciés
# ═══════════════════════════════════════════════════════════════════════════════


class TestVisualModeByPlan:
    """Vérifie que le plan utilisateur sélectionne le bon mode + bon cap + bons crédits."""

    def test_select_mode_for_plan_helper(self):
        from videos.visual_integration import _select_mode_for_plan

        assert _select_mode_for_plan("expert") == "expert"
        assert _select_mode_for_plan("EXPERT") == "expert"
        assert _select_mode_for_plan("pro") == "default"
        assert _select_mode_for_plan("starter") == "default"
        assert _select_mode_for_plan("plus") == "default"
        assert _select_mode_for_plan(None) == "default"
        assert _select_mode_for_plan("free") == "default"  # Free filtré en amont par can_consume

    def test_constants_consistency(self):
        from videos.visual_integration import (
            MAX_FRAMES_CAP_BY_MODE,
            VISUAL_CREDITS_COST,
            VISUAL_CREDITS_COST_BY_MODE,
        )

        assert MAX_FRAMES_CAP_BY_MODE["default"] == 24
        assert MAX_FRAMES_CAP_BY_MODE["expert"] == 64
        assert VISUAL_CREDITS_COST_BY_MODE["default"] == 2
        assert VISUAL_CREDITS_COST_BY_MODE["expert"] == 3
        # Rétro-compat : VISUAL_CREDITS_COST pointe sur la valeur 'default'
        assert VISUAL_CREDITS_COST == VISUAL_CREDITS_COST_BY_MODE["default"]

    @pytest.mark.asyncio
    @pytest.mark.parametrize("plan", ["pro", "starter", "expert"])
    async def test_user_plan_passed_to_supadata(self, monkeypatch, plan):
        """Le plan part tel quel : visual_supadata en déduit les plafonds (durée, relevés)."""
        from videos import visual_integration as vi

        calls = _patch_sources(monkeypatch, supadata=(SUPADATA_ANALYSIS, "ok", 5))
        db = _make_db_with_quota(count_value=10)  # sous le quota Pro de 30

        await vi.maybe_enrich_with_visual(
            db, _make_user(plan), "https://www.youtube.com/watch?v=dQw4w9WgXcQ", duration_hint=60.0
        )

        assert calls["supadata"][0]["plan"] == plan


# ═══════════════════════════════════════════════════════════════════════════════
# 🚀 Mode ULTRA opt-in (Sprint C 2026-05-11)
# ═══════════════════════════════════════════════════════════════════════════════


class TestUltraModeConstants:
    """Vérifie que le mode ultra est correctement câblé dans les constantes."""

    def test_ultra_in_credits_cost_map(self):
        from videos.visual_integration import VISUAL_CREDITS_COST_BY_MODE

        assert VISUAL_CREDITS_COST_BY_MODE["ultra"] == 4
        assert (
            VISUAL_CREDITS_COST_BY_MODE["default"]
            < VISUAL_CREDITS_COST_BY_MODE["expert"]
            < VISUAL_CREDITS_COST_BY_MODE["ultra"]
        )

    def test_ultra_in_max_frames_cap_map(self):
        from videos.visual_integration import MAX_FRAMES_CAP_BY_MODE

        assert MAX_FRAMES_CAP_BY_MODE["ultra"] == 96
        assert (
            MAX_FRAMES_CAP_BY_MODE["default"]
            < MAX_FRAMES_CAP_BY_MODE["expert"]
            < MAX_FRAMES_CAP_BY_MODE["ultra"]
        )

    def test_ultra_grid_present_in_frame_extractor(self):
        from videos.frame_extractor import FRAME_BUDGET_GRID

        assert "ultra" in FRAME_BUDGET_GRID
        ultra = FRAME_BUDGET_GRID["ultra"]
        # 7 paliers documentés
        assert len(ultra) == 7
        durations = [d for d, _ in ultra]
        frames = [f for _, f in ultra]
        assert durations == [
            1800.0,
            3600.0,
            7200.0,
            10800.0,
            14400.0,
            21600.0,
            float("inf"),
        ]
        assert frames == [16, 24, 32, 48, 64, 80, 96]

    def test_ultra_grid_compute_frame_budget_2h(self):
        """Vidéo 2h exactement → 32 frames en mode ultra."""
        from videos.frame_extractor import compute_frame_budget

        _, target_frames, _ = compute_frame_budget(7200.0, mode="ultra")
        assert target_frames == 32

    def test_ultra_grid_compute_frame_budget_3h(self):
        """Vidéo 3h → palier 48 frames en mode ultra."""
        from videos.frame_extractor import compute_frame_budget

        _, target_frames, _ = compute_frame_budget(10000.0, mode="ultra")
        assert target_frames == 48

    def test_ultra_grid_compute_frame_budget_7h(self):
        """Vidéo 7h → cap 96 frames en mode ultra (palier float inf)."""
        from videos.frame_extractor import compute_frame_budget

        _, target_frames, _ = compute_frame_budget(25200.0, mode="ultra")
        assert target_frames == 96


class TestSelectModeForPlanUltra:
    """Logique d'activation du mode ultra."""

    def test_expert_long_video_flag_off_stays_expert(self, monkeypatch):
        """Expert + vidéo 3h + flag OFF → reste en 'expert'."""
        monkeypatch.setattr("core.config.VISUAL_ULTRA_ENABLED", False, raising=False)
        from videos.visual_integration import _select_mode_for_plan

        assert _select_mode_for_plan("expert", duration_s=10800.0) == "expert"

    def test_expert_long_video_flag_on_returns_ultra(self, monkeypatch):
        """Expert + vidéo >2h + flag ON → 'ultra'."""
        monkeypatch.setattr("core.config.VISUAL_ULTRA_ENABLED", True, raising=False)
        from videos.visual_integration import _select_mode_for_plan

        assert _select_mode_for_plan("expert", duration_s=7300.0) == "ultra"
        assert _select_mode_for_plan("EXPERT", duration_s=14400.0) == "ultra"

    def test_expert_short_video_flag_on_stays_expert(self, monkeypatch):
        """Expert + vidéo ≤2h + flag ON → 'expert' (sous le seuil ultra)."""
        monkeypatch.setattr("core.config.VISUAL_ULTRA_ENABLED", True, raising=False)
        from videos.visual_integration import _select_mode_for_plan

        # Pile au seuil → reste expert (strict supérieur requis)
        assert _select_mode_for_plan("expert", duration_s=7200.0) == "expert"
        assert _select_mode_for_plan("expert", duration_s=3600.0) == "expert"

    def test_expert_no_duration_hint_stays_expert(self, monkeypatch):
        """Expert sans duration_s connue → 'expert' (back-compat)."""
        monkeypatch.setattr("core.config.VISUAL_ULTRA_ENABLED", True, raising=False)
        from videos.visual_integration import _select_mode_for_plan

        assert _select_mode_for_plan("expert", duration_s=None) == "expert"
        assert _select_mode_for_plan("expert") == "expert"

    def test_pro_long_video_flag_on_stays_default(self, monkeypatch):
        """Pro + vidéo très longue + flag ON → 'default' (jamais ultra pour Pro)."""
        monkeypatch.setattr("core.config.VISUAL_ULTRA_ENABLED", True, raising=False)
        from videos.visual_integration import _select_mode_for_plan

        assert _select_mode_for_plan("pro", duration_s=14400.0) == "default"

    def test_ultra_min_duration_threshold_constant(self):
        from videos.visual_integration import ULTRA_MIN_DURATION_S

        # 2 heures = seuil documenté
        assert ULTRA_MIN_DURATION_S == 7200.0


# ═══════════════════════════════════════════════════════════════════════════════
# 📢 Logs WARNING explicites sur tous les silent skips (Sprint C 2026-05-11)
# ═══════════════════════════════════════════════════════════════════════════════


class TestSilentSkipsLogWarning:
    """Vérifie que chaque branche return-silent émet désormais un log WARNING."""

    @pytest.mark.asyncio
    async def test_flag_disabled_logs_warning(self, caplog):
        from videos.visual_integration import (
            STATUS_DISABLED,
            maybe_enrich_with_visual,
        )

        db = AsyncMock()
        user = _make_user("pro")
        with caplog.at_level(logging.WARNING, logger="videos.visual_integration"):
            result = await maybe_enrich_with_visual(
                db, user, "https://www.youtube.com/watch?v=dQw4w9WgXcQ", flag_enabled=False
            )
        assert result["status"] == STATUS_DISABLED
        assert any(
            "reason=disabled" in rec.message
            for rec in caplog.records
            if rec.levelno == logging.WARNING
        )

    @pytest.mark.asyncio
    async def test_free_plan_logs_warning(self, caplog):
        from videos.visual_integration import (
            STATUS_PLAN_NOT_ALLOWED,
            maybe_enrich_with_visual,
        )

        db = AsyncMock()
        user = _make_user("free")
        with caplog.at_level(logging.WARNING, logger="videos.visual_integration"):
            result = await maybe_enrich_with_visual(
                db, user, "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
            )
        assert result["status"] == STATUS_PLAN_NOT_ALLOWED
        assert any(
            "plan_not_allowed" in rec.message
            for rec in caplog.records
            if rec.levelno == logging.WARNING
        )

    @pytest.mark.asyncio
    async def test_unsupported_platform_logs_warning(self, caplog):
        """Vimeo → STATUS_NOT_SUPPORTED + WARNING émis."""
        from videos.visual_integration import (
            STATUS_NOT_SUPPORTED,
            maybe_enrich_with_visual,
        )

        db = AsyncMock()
        user = _make_user("expert")
        with caplog.at_level(logging.WARNING, logger="videos.visual_integration"):
            result = await maybe_enrich_with_visual(
                db, user, "https://vimeo.com/123456789"
            )
        assert result["status"] == STATUS_NOT_SUPPORTED
        assert any(
            "reason=not_supported" in rec.message
            for rec in caplog.records
            if rec.levelno == logging.WARNING
        )

    @pytest.mark.asyncio
    async def test_extract_failed_logs_warning(self, caplog, monkeypatch):
        from videos import visual_integration as vi
        from videos.visual_integration import STATUS_EXTRACT_FAILED

        _patch_sources(monkeypatch, supadata=(None, "balance_unavailable", 0), thumbs=(None, "download_failed"))

        with caplog.at_level(logging.WARNING, logger="videos.visual_integration"):
            result = await vi.maybe_enrich_with_visual(
                AsyncMock(),
                _make_user("expert"),
                "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                duration_hint=60.0,
            )
        assert result["status"] == STATUS_EXTRACT_FAILED
        warnings = [rec.message for rec in caplog.records if rec.levelno == logging.WARNING]
        assert any(
            "reason=extract_failed" in m and "supadata=balance_unavailable" in m and "fallback=download_failed" in m
            for m in warnings
        )

    @pytest.mark.asyncio
    async def test_supadata_skip_logs_reason_before_fallback(self, caplog, monkeypatch):
        """Chaque repli vers les vignettes est tracé avec la raison Supadata."""
        from videos import visual_integration as vi
        from videos.visual_integration import STATUS_OK

        _patch_sources(monkeypatch, supadata=(None, "credit_reserve", 0), thumbs=(THUMBS_ANALYSIS, "ok"))

        with caplog.at_level(logging.WARNING, logger="videos.visual_integration"):
            result = await vi.maybe_enrich_with_visual(
                _make_db_with_no_quota_row(),
                _make_user("expert"),
                "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                duration_hint=60.0,
            )
        assert result["status"] == STATUS_OK
        assert any(
            "Supadata Extract skipped: reason=credit_reserve" in rec.message
            for rec in caplog.records
            if rec.levelno == logging.WARNING
        )
