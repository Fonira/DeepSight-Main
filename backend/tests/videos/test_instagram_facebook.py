"""Instagram et Facebook : URL, détection, entrée de l'analyse (2026-12-02).

Couvre :
- la validation stricte des URL (liste blanche d'hôtes, pas de query de
  suivi, identifiants préfixés ig_/fb_ pour ne jamais croiser un id YouTube) ;
- la détection de plateforme et la validation de /analyze/hybrid ;
- l'entrée de POST /api/videos/analyze (URL canonique, interrupteur) ;
- le refus propre du chat rapide pour ces plateformes.
"""

import os
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import BackgroundTasks, HTTPException

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from utils.social_url import parse_social_url  # noqa: E402
from utils.video_id import is_supported_video_url  # noqa: E402


@pytest.mark.parametrize(
    "url, platform, video_id, canonical, is_share",
    [
        (
            "https://www.instagram.com/reel/C9xYz123AbC/?igsh=MWx0c2Zz&utm_source=ig_web",
            "instagram",
            "ig_C9xYz123AbC",
            "https://www.instagram.com/reel/C9xYz123AbC/",
            False,
        ),
        (
            "https://instagram.com/reels/C9xYz123AbC",
            "instagram",
            "ig_C9xYz123AbC",
            "https://www.instagram.com/reel/C9xYz123AbC/",
            False,
        ),
        (
            "instagram.com/p/DAbc_d-12Xy/",
            "instagram",
            "ig_DAbc_d-12Xy",
            "https://www.instagram.com/p/DAbc_d-12Xy/",
            False,
        ),
        (
            "https://www.instagram.com/jean.dupont/reel/C9xYz123AbC/",
            "instagram",
            "ig_C9xYz123AbC",
            "https://www.instagram.com/reel/C9xYz123AbC/",
            False,
        ),
        (
            "https://m.instagram.com/tv/B7aBcDeFgHi/",
            "instagram",
            "ig_B7aBcDeFgHi",
            "https://www.instagram.com/tv/B7aBcDeFgHi/",
            False,
        ),
        (
            "https://www.instagram.com/share/reel/BAxYz12/?igsh=abc",
            "instagram",
            "igs_BAxYz12",
            "https://www.instagram.com/share/reel/BAxYz12/",
            True,
        ),
        (
            "https://www.facebook.com/watch/?v=1234567890123&ref=sharing",
            "facebook",
            "fb_1234567890123",
            "https://www.facebook.com/watch/?v=1234567890123",
            False,
        ),
        (
            "https://m.facebook.com/watch?v=1234567890123",
            "facebook",
            "fb_1234567890123",
            "https://www.facebook.com/watch/?v=1234567890123",
            False,
        ),
        (
            "https://www.facebook.com/video.php?v=987654321098",
            "facebook",
            "fb_987654321098",
            "https://www.facebook.com/watch/?v=987654321098",
            False,
        ),
        (
            "https://www.facebook.com/reel/1122334455667788?mibextid=abc",
            "facebook",
            "fb_1122334455667788",
            "https://www.facebook.com/reel/1122334455667788",
            False,
        ),
        (
            "https://www.facebook.com/LeMonde/videos/un-titre-de-video/556677889900/",
            "facebook",
            "fb_556677889900",
            "https://www.facebook.com/LeMonde/videos/556677889900",
            False,
        ),
        (
            "https://www.facebook.com/share/r/1AbCdEfGh/?mibextid=wwXIfr",
            "facebook",
            "fbs_1AbCdEfGh",
            "https://www.facebook.com/share/r/1AbCdEfGh/",
            True,
        ),
        (
            "https://fb.watch/qWeRtY12/?mibextid=x",
            "facebook",
            "fbs_qWeRtY12",
            "https://fb.watch/qWeRtY12/",
            True,
        ),
    ],
)
def test_parse_social_url_accepts_video_links_and_drops_tracking(url, platform, video_id, canonical, is_share):
    ref = parse_social_url(url)
    assert ref is not None
    assert ref.platform == platform
    assert ref.video_id == video_id
    assert ref.canonical_url == canonical
    assert ref.is_share_link is is_share
    for tracker in ("igsh", "utm_", "mibextid", "ref=", "#"):
        assert tracker not in ref.canonical_url


@pytest.mark.parametrize(
    "url",
    [
        # Hôtes sosies, SSRF, identifiants, ports
        "https://instagram.com.evil.io/reel/C9xYz123AbC/",
        "https://evil.example/?instagram.com/reel/C9xYz123AbC/",
        "http://169.254.169.254/?fb.watch/abcd",
        "https://user@www.instagram.com/reel/C9xYz123AbC/",
        "https://www.facebook.com:8443/reel/1122334455667788",
        "javascript:alert('instagram.com/reel/x')",
        # Pages qui ne sont pas des vidéos
        "https://www.instagram.com/jean.dupont/",
        "https://www.instagram.com/explore/tags/cuisine/",
        "https://www.facebook.com/LeMonde",
        "https://www.facebook.com/LeMonde/posts/123456789",
        "https://www.facebook.com/watch/?v=pasunid",
        "https://www.facebook.com/groups/12345",
        "",
        None,
    ],
)
def test_parse_social_url_rejects_other_hosts_and_pages(url):
    assert parse_social_url(url) is None


def test_social_links_are_supported_video_urls():
    assert is_supported_video_url("https://www.instagram.com/reel/C9xYz123AbC/")
    assert is_supported_video_url("https://fb.watch/qWeRtY12/")
    assert not is_supported_video_url("https://instagram.com.evil.io/reel/C9xYz123AbC/")
    # YouTube et TikTok inchangés
    assert is_supported_video_url("https://youtu.be/dQw4w9WgXcQ")
    assert is_supported_video_url("https://vt.tiktok.com/ZSxyz9k/")


def test_detect_platform_recognises_instagram_and_facebook():
    from transcripts.tiktok import detect_platform

    assert detect_platform("https://www.instagram.com/reel/C9xYz123AbC/") == "instagram"
    assert detect_platform("https://www.facebook.com/reel/1122334455667788") == "facebook"
    assert detect_platform("https://vt.tiktok.com/ZSxyz9k/") == "tiktok"
    assert detect_platform("https://youtu.be/dQw4w9WgXcQ") == "youtube"


def test_hybrid_accepts_instagram_and_facebook_urls():
    from videos.schemas import HybridAnalyzeRequest, InputType

    assert HybridAnalyzeRequest(url="https://www.instagram.com/reel/C9xYz123AbC/").detect_input_type() == InputType.URL
    assert HybridAnalyzeRequest(url="https://fb.watch/qWeRtY12/").detect_input_type() == InputType.URL
    with pytest.raises(ValueError):
        HybridAnalyzeRequest(url="https://www.instagram.com/jean.dupont/").detect_input_type()


def _router_module():
    """videos.router (le module) : « from videos import router » donne l'APIRouter."""
    import importlib

    return importlib.import_module("videos.router")


def _fake_user():
    return SimpleNamespace(id=42, email="user@example.com", plan="pro", is_admin=False, credits=10)


@pytest.mark.asyncio
async def test_analyze_canonicalises_instagram_url_before_anything_else(monkeypatch):
    videos_router = _router_module()
    from videos.schemas import AnalyzeVideoRequest

    monkeypatch.delenv("SOCIAL_ANALYSIS_ENABLED", raising=False)
    # Arrêt juste après l'entrée : crédits insuffisants → 403.
    denied = AsyncMock(return_value=(False, "insufficient_credits", {"credits": 0}))
    monkeypatch.setattr(videos_router, "secure_check_can_analyze", denied, raising=False)
    monkeypatch.setattr(videos_router, "check_can_analyze", AsyncMock(return_value=(False, "x", 0, 1)), raising=False)

    request = AnalyzeVideoRequest(url="https://www.instagram.com/reel/C9xYz123AbC/?igsh=tracker")
    with pytest.raises(HTTPException) as exc:
        await videos_router.analyze_video(
            request=request,
            background_tasks=BackgroundTasks(),
            current_user=_fake_user(),
            session=None,
        )
    assert exc.value.status_code == 403
    assert request.url == "https://www.instagram.com/reel/C9xYz123AbC/"


@pytest.mark.asyncio
async def test_analyze_refuses_social_links_when_switched_off(monkeypatch):
    videos_router = _router_module()
    from videos.schemas import AnalyzeVideoRequest

    monkeypatch.setenv("SOCIAL_ANALYSIS_ENABLED", "false")
    with pytest.raises(HTTPException) as exc:
        await videos_router.analyze_video(
            request=AnalyzeVideoRequest(url="https://www.facebook.com/reel/1122334455667788"),
            background_tasks=BackgroundTasks(),
            current_user=_fake_user(),
            session=None,
        )
    assert exc.value.status_code == 400
    assert exc.value.detail["code"] == "platform_disabled"


@pytest.mark.asyncio
async def test_quick_chat_is_refused_for_instagram_and_facebook():
    videos_router = _router_module()
    from videos.schemas import QuickChatRequest

    with pytest.raises(HTTPException) as exc:
        await videos_router.quick_chat_prepare(
            request=QuickChatRequest(url="https://www.instagram.com/reel/C9xYz123AbC/"),
            current_user=_fake_user(),
            session=None,
        )
    assert exc.value.status_code == 400
    assert exc.value.detail["code"] == "unsupported_platform"
