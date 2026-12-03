"""Réponse orale au Tuteur (2026-12-03) : l'enregistrement du téléphone (m4a)
est converti en MP3 mono 16 kHz, comme les tranches de la chaîne vidéo, puis
transcrit en une requête Voxtral.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from transcripts import voxtral_stt  # noqa: E402
from transcripts.voxtral_stt import VoxtralError, transcribe_clip  # noqa: E402

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg absent")


def _fake_client(status: int = 200, payload: dict | None = None):
    response = MagicMock()
    response.status_code = status
    response.json.return_value = payload if payload is not None else {"text": "La lumière"}
    response.text = "error"
    client = AsyncMock()
    client.post.return_value = response
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    return client


def _m4a_clip(tmp_path: Path) -> bytes:
    """Une seconde de son en AAC dans un conteneur MP4, comme l'iPhone."""
    target = tmp_path / "phone.m4a"
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1",
            "-c:a",
            "aac",
            "-b:a",
            "64k",
            str(target),
        ],
        check=True,
    )
    return target.read_bytes()


@needs_ffmpeg
@pytest.mark.asyncio
async def test_phone_recording_is_converted_to_mp3(tmp_path):
    mp3 = await voxtral_stt._clip_to_mp3(_m4a_clip(tmp_path), "answer.m4a")

    assert mp3
    # En-tête ID3 du muxer mp3 de ffmpeg, ou synchro de trame MP3.
    assert mp3[:3] == b"ID3" or (mp3[0] == 0xFF and mp3[1] & 0xE0 == 0xE0)


@needs_ffmpeg
@pytest.mark.asyncio
async def test_unreadable_audio_is_not_converted():
    assert await voxtral_stt._clip_to_mp3(b"not audio at all", "answer.m4a") is None


@pytest.mark.asyncio
async def test_transcribe_clip_sends_the_mp3():
    client = _fake_client(payload={"text": "  La lumière du soleil  "})
    with (
        patch.object(voxtral_stt, "get_mistral_key", return_value="key"),
        patch.object(voxtral_stt, "_clip_to_mp3", new=AsyncMock(return_value=b"mp3-bytes")),
        patch.object(voxtral_stt, "_client", return_value=client),
    ):
        text = await transcribe_clip(b"m4a-bytes", filename="answer.m4a", mime="audio/mp4")

    assert text == "La lumière du soleil"
    files = client.post.await_args.kwargs["files"]
    assert files["file"] == ("answer.mp3", b"mp3-bytes", "audio/mpeg")


@pytest.mark.asyncio
async def test_transcribe_clip_sends_the_original_when_conversion_fails():
    client = _fake_client()
    with (
        patch.object(voxtral_stt, "get_mistral_key", return_value="key"),
        patch.object(voxtral_stt, "_clip_to_mp3", new=AsyncMock(return_value=None)),
        patch.object(voxtral_stt, "_client", return_value=client),
    ):
        await transcribe_clip(b"m4a-bytes", filename="answer.m4a", mime="audio/mp4")

    assert client.post.await_args.kwargs["files"]["file"] == ("answer.m4a", b"m4a-bytes", "audio/mp4")


@pytest.mark.asyncio
async def test_transcribe_clip_raises_when_the_api_keeps_failing():
    client = _fake_client(status=503)
    with (
        patch.object(voxtral_stt, "get_mistral_key", return_value="key"),
        patch.object(voxtral_stt, "_clip_to_mp3", new=AsyncMock(return_value=b"mp3")),
        patch.object(voxtral_stt, "_client", return_value=client),
        patch.object(voxtral_stt.asyncio, "sleep", new=AsyncMock()),
    ):
        with pytest.raises(VoxtralError):
            await transcribe_clip(b"m4a", filename="answer.m4a")
    assert client.post.await_count == 2


@pytest.mark.asyncio
async def test_transcribe_clip_needs_the_mistral_key():
    with patch.object(voxtral_stt, "get_mistral_key", return_value=""):
        with pytest.raises(VoxtralError):
            await transcribe_clip(b"m4a", filename="answer.m4a")
