"""
Voxtral pour les vidéos sans sous-titres (transcripts.voxtral_stt).

Exception encadrée à PUBLIC_DATA_ONLY (01/12/2026) : audio seul, sans proxy ni
cookies, plafond de durée par plan, découpe en tranches avec horodatage recollé,
repli sur l'IA Supadata seulement quand l'audio n'a pas pu être transcrit.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest

from transcripts import voxtral_stt as vs

YT_ID = "dQw4w9WgXcQ"
TIKTOK_URL = "https://www.tiktok.com/@someone/video/7300000000000000000?_t=tracking&_r=1"


# ═══════════════════════════════════════════════════════════════════════════════
# Réglages et sources
# ═══════════════════════════════════════════════════════════════════════════════


def test_enabled_needs_a_mistral_key(monkeypatch):
    monkeypatch.delenv("VOXTRAL_STT_ENABLED", raising=False)
    monkeypatch.setattr(vs, "get_mistral_key", lambda: "")
    assert vs.voxtral_stt_enabled() is False
    monkeypatch.setattr(vs, "get_mistral_key", lambda: "mistral-key")
    assert vs.voxtral_stt_enabled() is True


@pytest.mark.parametrize("raw,expected", [("false", False), ("0", False), ("off", False), ("true", True), ("", True)])
def test_kill_switch(monkeypatch, raw, expected):
    monkeypatch.setattr(vs, "get_mistral_key", lambda: "mistral-key")
    monkeypatch.setenv("VOXTRAL_STT_ENABLED", raw)
    assert vs.voxtral_stt_enabled() is expected


def test_default_model_is_voxtral_mini_transcribe_3(monkeypatch):
    monkeypatch.delenv("VOXTRAL_STT_MODEL", raising=False)
    assert vs.voxtral_model() == "voxtral-mini-transcribe-3-0"
    monkeypatch.setenv("VOXTRAL_STT_MODEL", "voxtral-small-transcribe-3-0")
    assert vs.voxtral_model() == "voxtral-small-transcribe-3-0"


def test_chunk_seconds_has_a_floor(monkeypatch):
    monkeypatch.setenv("VOXTRAL_STT_CHUNK_SECONDS", "5")
    assert vs.chunk_seconds() == vs.MIN_CHUNK_SECONDS
    monkeypatch.setenv("VOXTRAL_STT_CHUNK_SECONDS", "abc")
    assert vs.chunk_seconds() == vs.DEFAULT_CHUNK_SECONDS


def test_youtube_source_is_rebuilt_from_a_valid_id():
    assert vs.source_url_for("youtube", YT_ID) == f"https://www.youtube.com/watch?v={YT_ID}"
    assert vs.source_url_for("youtube", "not-an-id") is None
    assert vs.source_url_for("youtube", "abc&list=x12") is None


def test_tiktok_source_is_host_checked_and_stripped():
    assert vs.source_url_for("tiktok", "7300000000000000000", TIKTOK_URL) == (
        "https://www.tiktok.com/@someone/video/7300000000000000000"
    )
    assert vs.source_url_for("tiktok", "1", "https://evil.example/@a/video/7300000000000000000") is None
    # Carrousel photo : pas de parole à transcrire.
    assert vs.source_url_for("tiktok", "1", "https://www.tiktok.com/@a/photo/7300000000000000000") is None


def test_ytdlp_never_uses_proxy_cookies_or_external_config(tmp_path):
    cmd = vs.ytdlp_command("https://www.youtube.com/watch?v=" + YT_ID, tmp_path, max_seconds=1200)

    assert cmd[cmd.index("--proxy") + 1] == ""
    assert "--ignore-config" in cmd
    assert "--cookies" not in cmd and "--cookies-from-browser" not in cmd
    assert cmd[cmd.index("--match-filter") + 1] == "!is_live & duration<=?1200"
    assert cmd[cmd.index("-f") + 1] == vs.YTDLP_FORMAT
    assert cmd[-2:] == ["--", "https://www.youtube.com/watch?v=" + YT_ID]


# ═══════════════════════════════════════════════════════════════════════════════
# Recollage des tranches
# ═══════════════════════════════════════════════════════════════════════════════


def test_merge_offsets_each_chunk_and_reads_language():
    chunks = [
        vs._ChunkTranscript(
            text="Bonjour à tous. On commence.",
            segments=[(0.0, "Bonjour à tous."), (12.0, "On commence.")],
            language="fr-FR",
            audio_seconds=900,
        ),
        vs._ChunkTranscript(
            text="Deuxième partie.", segments=[(3.0, "Deuxième partie.")], language=None, audio_seconds=120
        ),
    ]

    outcome = vs.merge_chunks(chunks, 900)

    assert outcome.status == "ok"
    assert outcome.simple == "Bonjour à tous. On commence. Deuxième partie."
    assert outcome.timestamped == "[00:00] Bonjour à tous. On commence.\n[15:03] Deuxième partie."
    assert outcome.lang == "fr"
    assert outcome.audio_seconds == 1020


def test_merge_without_segments_anchors_the_chunk_start():
    chunks = [
        vs._ChunkTranscript(text="Premier bloc de parole sans segments."),
        vs._ChunkTranscript(text="Second bloc de parole sans segments."),
    ]

    outcome = vs.merge_chunks(chunks, 900)

    assert outcome.timestamped.splitlines() == [
        "[00:00] Premier bloc de parole sans segments.",
        "[15:00] Second bloc de parole sans segments.",
    ]
    assert outcome.lang == "fr"  # langue inconnue → défaut DeepSight


def test_merge_with_almost_no_text_is_no_speech():
    assert vs.merge_chunks([vs._ChunkTranscript(text="♪")], 900).status == "no_speech"


# ═══════════════════════════════════════════════════════════════════════════════
# Bout en bout (yt-dlp, ffmpeg et Mistral simulés)
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.fixture
def fake_tools(monkeypatch):
    """Simule yt-dlp (fichier source) et ffmpeg (2 tranches) ; note les commandes lancées."""
    commands: list[list[str]] = []
    state = {"ytdlp": (0, ""), "chunks": 2}

    async def fake_run(cmd, timeout):
        commands.append(cmd)
        if "yt_dlp" in cmd:
            code, output = state["ytdlp"]
            if code == 0 and "does not pass filter" not in output:
                workdir = Path(cmd[cmd.index("-o") + 1]).parent
                (workdir / "source.webm").write_bytes(b"source")
            return code, output
        workdir = Path(cmd[-1]).parent
        for i in range(state["chunks"]):
            (workdir / f"chunk_{i:03d}.mp3").write_bytes(f"chunk{i}".encode())
        return 0, ""

    monkeypatch.setattr(vs, "_run", fake_run)
    monkeypatch.setattr(vs, "get_mistral_key", lambda: "mistral-key")
    monkeypatch.delenv("VOXTRAL_STT_ENABLED", raising=False)
    monkeypatch.delenv("VOXTRAL_STT_MODEL", raising=False)
    monkeypatch.delenv("VOXTRAL_STT_CHUNK_SECONDS", raising=False)
    monkeypatch.setattr(vs, "_send_return_language", True)
    return commands, state


@pytest.fixture
def fake_mistral(monkeypatch):
    requests: list[httpx.Request] = []
    state: dict = {"handler": None}

    def transport_handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return state["handler"](request)

    def _client(timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(transport_handler), timeout=timeout)

    monkeypatch.setattr(vs, "_client", _client)

    def install(handler):
        state["handler"] = handler
        return requests

    return install


def _voxtral_ok(request: httpx.Request) -> httpx.Response:
    body = request.read()
    part = "un" if b"chunk0" in body else "deux"
    return httpx.Response(
        200,
        json={
            "model": "voxtral-mini-transcribe-3-0",
            "text": f"Bloc {part} de la transcription.",
            "language": "fr",
            "segments": [{"text": f"Bloc {part} de la transcription.", "start": 1.5, "end": 4.0}],
            "usage": {"prompt_audio_seconds": 600},
        },
    )


@pytest.mark.asyncio
async def test_end_to_end_transcription(fake_tools, fake_mistral):
    commands, _ = fake_tools
    requests = fake_mistral(_voxtral_ok)

    outcome = await vs.transcribe_with_voxtral(f"https://www.youtube.com/watch?v={YT_ID}", max_seconds=2400)

    assert outcome.status == "ok"
    assert outcome.simple == "Bloc un de la transcription. Bloc deux de la transcription."
    assert outcome.timestamped == "[00:01] Bloc un de la transcription.\n[15:01] Bloc deux de la transcription."
    assert outcome.lang == "fr"
    assert outcome.audio_seconds == 1200
    # ffmpeg : son seul, mono 16 kHz, plafonné, coupé en tranches de 15 min.
    ffmpeg = commands[1]
    assert ffmpeg[0] == "ffmpeg" and "-vn" in ffmpeg
    assert ffmpeg[ffmpeg.index("-t") + 1] == "2400"
    assert ffmpeg[ffmpeg.index("-segment_time") + 1] == "900"
    # Mistral : bon modèle, horodatage par segment, langue détectée demandée.
    assert len(requests) == 2
    body = requests[0].read().decode("latin-1")
    assert requests[0].headers["authorization"] == "Bearer mistral-key"
    assert 'name="model"\r\n\r\nvoxtral-mini-transcribe-3-0' in body
    assert 'name="timestamp_granularities"\r\n\r\nsegment' in body
    assert 'name="return_language"\r\n\r\ntrue' in body


@pytest.mark.asyncio
async def test_return_language_refusal_is_retried_without_it(fake_tools, fake_mistral):
    def handler(request: httpx.Request) -> httpx.Response:
        if b'name="return_language"' in request.read():
            return httpx.Response(422, json={"detail": "Extra inputs are not permitted: return_language"})
        return _voxtral_ok(request)

    fake_tools[1]["chunks"] = 1
    requests = fake_mistral(handler)

    outcome = await vs.transcribe_with_voxtral(f"https://www.youtube.com/watch?v={YT_ID}", max_seconds=1200)

    assert outcome.status == "ok"
    assert len(requests) == 2
    assert vs._send_return_language is False


@pytest.mark.asyncio
async def test_mistral_error_is_reported_as_error(fake_tools, fake_mistral):
    fake_mistral(lambda r: httpx.Response(401, json={"message": "Unauthorized"}))

    outcome = await vs.transcribe_with_voxtral(f"https://www.youtube.com/watch?v={YT_ID}", max_seconds=1200)

    assert outcome.status == "error"


@pytest.mark.asyncio
async def test_transient_mistral_errors_are_retried(fake_tools, fake_mistral, monkeypatch):
    monkeypatch.setattr(vs.asyncio, "sleep", AsyncMock())
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(503) if calls["n"] == 1 else _voxtral_ok(request)

    fake_tools[1]["chunks"] = 1
    fake_mistral(handler)

    outcome = await vs.transcribe_with_voxtral(f"https://www.youtube.com/watch?v={YT_ID}", max_seconds=1200)

    assert outcome.status == "ok" and calls["n"] == 2


@pytest.mark.asyncio
async def test_duration_filter_rejection_is_too_long(fake_tools, fake_mistral):
    fake_tools[1]["ytdlp"] = (0, "[download] Long video does not pass filter (duration<=?1200), skipping ..")
    requests = fake_mistral(_voxtral_ok)

    outcome = await vs.transcribe_with_voxtral(f"https://www.youtube.com/watch?v={YT_ID}", max_seconds=1200)

    assert outcome.status == "too_long"
    assert requests == []


@pytest.mark.asyncio
async def test_blocked_download_is_unavailable(fake_tools, fake_mistral):
    fake_tools[1]["ytdlp"] = (1, "ERROR: [youtube] Sign in to confirm you're not a bot")
    requests = fake_mistral(_voxtral_ok)

    outcome = await vs.transcribe_with_voxtral(f"https://www.youtube.com/watch?v={YT_ID}", max_seconds=1200)

    assert outcome.status == "unavailable"
    assert requests == []


# ═══════════════════════════════════════════════════════════════════════════════
# Point d'entrée : plafond par plan, repli Supadata
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.fixture
def entry(monkeypatch):
    voxtral = AsyncMock(return_value=vs.SttOutcome("ok", simple="texte", timestamped="[00:00] texte", lang="en"))
    supadata = AsyncMock(return_value=("texte supadata", None, "fr"))
    monkeypatch.setattr(vs, "transcribe_with_voxtral", voxtral)
    monkeypatch.setattr(vs, "fetch_supadata_transcript", supadata)
    return voxtral, supadata


@pytest.mark.asyncio
async def test_voxtral_success(entry):
    voxtral, supadata = entry

    result = await vs.transcribe_without_captions(platform="youtube", video_id=YT_ID, duration=600, user_plan="pro")

    assert result == vs.NoCaptionTranscript("texte", "[00:00] texte", "en", vs.VOXTRAL_METHOD)
    voxtral.assert_awaited_once_with(f"https://www.youtube.com/watch?v={YT_ID}", max_seconds=2400)
    supadata.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("plan,cap", [(None, 1200), ("free", 1200), ("pro", 2400), ("expert", 3600)])
async def test_plan_caps_are_passed_to_the_download(entry, plan, cap):
    voxtral, _ = entry

    await vs.transcribe_without_captions(platform="youtube", video_id=YT_ID, user_plan=plan)

    assert voxtral.await_args.kwargs["max_seconds"] == cap


@pytest.mark.asyncio
async def test_video_over_the_plan_cap_is_skipped(entry):
    voxtral, supadata = entry

    assert await vs.transcribe_without_captions(platform="youtube", video_id=YT_ID, duration=1300) is None
    voxtral.assert_not_awaited()
    supadata.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["unavailable", "error", "disabled"])
async def test_falls_back_to_supadata_ai_when_audio_fails(entry, status):
    voxtral, supadata = entry
    voxtral.return_value = vs.SttOutcome(status)

    result = await vs.transcribe_without_captions(platform="tiktok", video_id="7300000000000000000", url=TIKTOK_URL)

    assert result == vs.NoCaptionTranscript("texte supadata", "texte supadata", "fr", vs.SUPADATA_AI_METHOD)
    supadata.assert_awaited_once_with("https://www.tiktok.com/@someone/video/7300000000000000000", mode="generate")


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["no_speech", "too_long"])
async def test_no_paid_fallback_without_speech_or_over_cap(entry, status):
    voxtral, supadata = entry
    voxtral.return_value = vs.SttOutcome(status)

    assert await vs.transcribe_without_captions(platform="youtube", video_id=YT_ID) is None
    supadata.assert_not_awaited()


@pytest.mark.asyncio
async def test_unsupported_source_is_skipped(entry):
    voxtral, supadata = entry

    assert await vs.transcribe_without_captions(platform="tiktok", video_id="1", url="https://example.com/v/1") is None
    voxtral.assert_not_awaited()
    supadata.assert_not_awaited()
