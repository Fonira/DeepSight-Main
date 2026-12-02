"""Transcription et infos des vidéos Instagram / Facebook (Supadata seul)."""

import os
import sys
from unittest.mock import AsyncMock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

import transcripts.social as social  # noqa: E402
import videos.visual_supadata as visual_supadata  # noqa: E402

URL = "https://www.instagram.com/reel/C9xYz123AbC/"


def _patch_transcripts(monkeypatch, *, native, generated=None):
    calls = []

    async def fake_fetch(url, *, mode, api_key=None, poll_timeout=None):
        calls.append(mode)
        return native if mode == "native" else generated

    monkeypatch.setattr(social, "fetch_supadata_transcript", fake_fetch)
    return calls


def _patch_balance(monkeypatch, remaining, reserve=1500):
    monkeypatch.setattr(visual_supadata, "get_remaining_credits", AsyncMock(return_value=remaining))
    monkeypatch.setattr(visual_supadata, "reserve_credits", lambda: reserve)


@pytest.mark.asyncio
async def test_native_captions_are_used_first(monkeypatch):
    calls = _patch_transcripts(monkeypatch, native=("Bonjour à tous", None, "fr"))
    _patch_balance(monkeypatch, remaining=3000)

    result = await social.get_social_transcript(URL, "instagram", duration=45)

    assert result == ("Bonjour à tous", None, "fr")
    assert calls == ["native"]


@pytest.mark.asyncio
async def test_ai_transcription_when_no_captions_and_budget_ok(monkeypatch):
    calls = _patch_transcripts(monkeypatch, native=None, generated=("Texte généré", "[00:00] Texte", "fr"))
    _patch_balance(monkeypatch, remaining=3000)

    result = await social.get_social_transcript(URL, "instagram", duration=90)

    assert result[0] == "Texte généré"
    assert calls == ["native", "generate"]


@pytest.mark.asyncio
async def test_long_video_without_captions_is_not_paid_for(monkeypatch):
    monkeypatch.setenv("SOCIAL_GENERATE_MAX_MINUTES", "20")
    calls = _patch_transcripts(monkeypatch, native=None, generated=("x" * 50, None, "fr"))
    _patch_balance(monkeypatch, remaining=3000)

    with pytest.raises(social.SocialTranscriptError) as exc:
        await social.get_social_transcript(URL, "facebook", duration=25 * 60)

    assert "20 min" in str(exc.value)
    assert calls == ["native"]


@pytest.mark.asyncio
async def test_reserve_protects_the_supadata_balance(monkeypatch):
    calls = _patch_transcripts(monkeypatch, native=None, generated=("x" * 50, None, "fr"))
    # 1 501 crédits restants, 2 minutes = 4 crédits → passerait sous la réserve de 1 500.
    _patch_balance(monkeypatch, remaining=1501)

    with pytest.raises(social.SocialTranscriptError):
        await social.get_social_transcript(URL, "instagram", duration=120)
    assert calls == ["native"]


@pytest.mark.asyncio
async def test_unreadable_balance_refuses_ai_transcription(monkeypatch):
    calls = _patch_transcripts(monkeypatch, native=None, generated=("x" * 50, None, "fr"))
    _patch_balance(monkeypatch, remaining=None)

    with pytest.raises(social.SocialTranscriptError):
        await social.get_social_transcript(URL, "instagram", duration=30)
    assert calls == ["native"]


@pytest.mark.asyncio
async def test_no_speech_gives_a_readable_error(monkeypatch):
    _patch_transcripts(monkeypatch, native=None, generated=None)
    _patch_balance(monkeypatch, remaining=3000)

    with pytest.raises(social.SocialTranscriptError) as exc:
        await social.get_social_transcript(URL, "instagram", duration=30)
    assert "parole" in str(exc.value)


def test_generate_estimate_is_two_credits_per_started_minute():
    assert social.estimate_generate_credits(0) == 2
    assert social.estimate_generate_credits(59) == 2
    assert social.estimate_generate_credits(61) == 4


@pytest.mark.asyncio
async def test_video_info_without_metadata_is_minimal(monkeypatch):
    monkeypatch.setattr(social, "_fetch_metadata", AsyncMock(return_value=None))

    info = await social.get_social_video_info(URL, "instagram", "ig_C9xYz123AbC")

    assert info["title"] == "Vidéo Instagram"
    assert info["duration"] == 0
    assert info["video_id"] == "ig_C9xYz123AbC"
    assert info["platform"] == "instagram"


@pytest.mark.asyncio
async def test_video_info_uses_caption_when_reel_has_no_title(monkeypatch):
    monkeypatch.setattr(
        social,
        "_fetch_metadata",
        AsyncMock(
            return_value={
                "type": "video",
                "title": "",
                "description": "Ma recette de quenelles\n#cuisine #lyon",
                "author": {"displayName": "Chef Lyon", "id": "123"},
                "media": {"duration": 58.4, "thumbnailUrl": "https://cdn.example/t.jpg"},
                "stats": {"likes": 10, "views": 200},
            }
        ),
    )

    info = await social.get_social_video_info(URL, "instagram", "ig_C9xYz123AbC")

    assert info["title"] == "Ma recette de quenelles"
    assert info["channel"] == "Chef Lyon"
    assert info["duration"] == 58
    assert info["thumbnail_url"] == "https://cdn.example/t.jpg"
    assert info["view_count"] == 200


@pytest.mark.asyncio
async def test_photo_post_is_refused_with_a_clear_message(monkeypatch):
    monkeypatch.setattr(social, "_fetch_metadata", AsyncMock(return_value={"type": "image", "title": "Photo"}))

    with pytest.raises(social.SocialTranscriptError) as exc:
        await social.get_social_video_info(URL, "instagram", "ig_C9xYz123AbC")
    assert "vidéo" in str(exc.value)


def test_switch_defaults_to_enabled(monkeypatch):
    monkeypatch.delenv("SOCIAL_ANALYSIS_ENABLED", raising=False)
    assert social.social_analysis_enabled() is True
    monkeypatch.setenv("SOCIAL_ANALYSIS_ENABLED", "false")
    assert social.social_analysis_enabled() is False
