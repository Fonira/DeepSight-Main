"""
╔════════════════════════════════════════════════════════════════════════════════════╗
║  🎙️ VOXTRAL STT — vidéos YouTube / TikTok sans sous-titres                         ║
╚════════════════════════════════════════════════════════════════════════════════════╝

Exception encadrée à PUBLIC_DATA_ONLY, décidée le 01/12/2026 : quand Supadata ne
fournit pas de sous-titres, le serveur récupère la piste audio de la vidéo et la
fait transcrire par Voxtral (Mistral, ~0,0035 $/min). Dernier recours si Voxtral
échoue : la transcription IA de Supadata (2 crédits par minute de vidéo).

Garde-fous :
- audio seulement : yt-dlp prend un flux audio quand la plateforme en sert un
  (YouTube) ; TikTok n'en sert pas, on prend alors le plus petit fichier et ffmpeg
  n'en garde que le son. Tout vit dans un dossier temporaire supprimé à la fin :
  rien n'est conservé ni analysé image par image ;
- pas de contournement de blocage : ni proxy (``--proxy ""``), ni cookies, ni
  configuration yt-dlp externe (``--ignore-config``). Si la plateforme refuse, on
  passe au repli Supadata ;
- durée plafonnée par plan (``core.config.get_max_stt_duration`` : 20 / 40 / 60 min),
  directs refusés ;
- au plus 2 transcriptions audio à la fois par worker.

Réglages (lus à chaque appel) :
- ``VOXTRAL_STT_ENABLED=false`` coupe ce chemin (Supadata reprend la génération IA) ;
- ``VOXTRAL_STT_MODEL`` : modèle Mistral (défaut ``voxtral-mini-transcribe-3-0``) ;
- ``VOXTRAL_STT_CHUNK_SECONDS`` : durée des tranches envoyées à Mistral (défaut 900 s).
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Optional

import httpx

from core.config import get_max_stt_duration, get_mistral_key
from core.logging import logger
from transcripts.audio_utils import format_seconds_to_timestamp
from transcripts.supadata_transcript import fetch_supadata_transcript
from utils.tiktok_url import parse_tiktok_url

VOXTRAL_STT_URL = "https://api.mistral.ai/v1/audio/transcriptions"
# Voxtral Mini Transcribe 3 — https://docs.mistral.ai/models/voxtral-mini-transcribe-3-0
# (0,0035 $/min). voxtral-mini-2602 est déprécié depuis le 31/10/2026.
DEFAULT_VOXTRAL_STT_MODEL = "voxtral-mini-transcribe-3-0"
VOXTRAL_PRICE_PER_MINUTE_USD = 0.0035

# La doc Mistral ne donne pas de durée max par requête, seulement une fenêtre de
# contexte (32K selon la fiche du modèle, 65 536 tokens selon la page Limits) :
# des tranches de 15 min restent très en dessous dans les deux cas.
DEFAULT_CHUNK_SECONDS = 900
MIN_CHUNK_SECONDS = 60

DOWNLOAD_TIMEOUT_SECONDS = 240
FFMPEG_TIMEOUT_SECONDS = 300
REQUEST_TIMEOUT_SECONDS = 300.0
MAX_DOWNLOAD_SIZE = "300M"
PARALLEL_CHUNKS = 3
MIN_TRANSCRIPT_CHARS = 20

# Flux audio seul s'il existe (YouTube), sinon le plus petit fichier qui a du son
# (TikTok ne sert pas de flux audio séparé).
YTDLP_FORMAT = "bestaudio[abr<=?96]/bestaudio/worst"

VOXTRAL_METHOD = "Voxtral STT"
SUPADATA_AI_METHOD = "Supadata AI"

Platform = Literal["youtube", "tiktok"]
SttStatus = Literal["ok", "no_speech", "too_long", "unavailable", "error", "disabled"]

_YOUTUBE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_LANG_RE = re.compile(r"^([A-Za-z]{2,3})(?:[-_][A-Za-z0-9]+)*$")

# Téléchargement + ffmpeg + transcription : 2 à la fois par worker uvicorn.
_stt_slots = asyncio.Semaphore(2)
# Mistral documente `return_language` sans le typer : s'il est refusé une fois,
# on ne l'envoie plus (la langue retombe alors sur « fr »).
_send_return_language = True


# ═══════════════════════════════════════════════════════════════════════════════
# 🎚️ RÉGLAGES
# ═══════════════════════════════════════════════════════════════════════════════


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError:
        logger.warning(f"[VOXTRAL-STT] {name}={raw!r} invalide, valeur par défaut {default}")
        return default


def voxtral_stt_enabled() -> bool:
    """Chemin Voxtral actif : clé Mistral présente et VOXTRAL_STT_ENABLED pas à false."""
    raw = os.getenv("VOXTRAL_STT_ENABLED")
    if raw is not None and raw.strip() and raw.strip().lower() not in {"1", "true", "yes", "on"}:
        return False
    return bool(get_mistral_key())


def voxtral_model() -> str:
    return (os.getenv("VOXTRAL_STT_MODEL") or "").strip() or DEFAULT_VOXTRAL_STT_MODEL


def chunk_seconds() -> int:
    return max(MIN_CHUNK_SECONDS, _env_int("VOXTRAL_STT_CHUNK_SECONDS", DEFAULT_CHUNK_SECONDS))


def _client(timeout: float) -> httpx.AsyncClient:
    """Client HTTP Mistral (point d'injection pour les tests)."""
    return httpx.AsyncClient(timeout=timeout)


# ═══════════════════════════════════════════════════════════════════════════════
# 📦 RÉSULTATS
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass(frozen=True)
class SttOutcome:
    status: SttStatus
    simple: str = ""
    timestamped: str = ""
    lang: str = "fr"
    audio_seconds: float = 0.0


@dataclass(frozen=True)
class NoCaptionTranscript:
    simple: str
    timestamped: str
    lang: str
    method: str  # VOXTRAL_METHOD ou SUPADATA_AI_METHOD (clé de cache, logs)


@dataclass
class _ChunkTranscript:
    text: str
    segments: list[tuple[float, str]] = field(default_factory=list)
    language: Optional[str] = None
    audio_seconds: float = 0.0


class VoxtralError(Exception):
    """Réponse Voxtral inexploitable (HTTP en erreur, JSON inattendu)."""


# ═══════════════════════════════════════════════════════════════════════════════
# 📥 AUDIO
# ═══════════════════════════════════════════════════════════════════════════════


def source_url_for(platform: Platform, video_id: str, url: Optional[str] = None) -> Optional[str]:
    """URL passée à yt-dlp et à Supadata ; None si la source n'est pas sûre ou pas une vidéo.

    YouTube : reconstruite depuis l'ID (11 caractères). TikTok : hôte vérifié par
    utils.tiktok_url, sans query ; les carrousels photo n'ont pas de parole à transcrire.
    """
    if platform == "youtube":
        return f"https://www.youtube.com/watch?v={video_id}" if _YOUTUBE_ID_RE.match(video_id or "") else None
    ref = parse_tiktok_url(url)
    if ref is None or ref.is_photo:
        return None
    return ref.canonical_url


async def _run(cmd: list[str], timeout: float) -> tuple[int, str]:
    """Lance une commande ; renvoie (code retour, fin de la sortie). Code -1 si le délai est dépassé."""
    proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return -1, "timeout"
    code = proc.returncode if proc.returncode is not None else -1
    return code, (out or b"").decode("utf-8", "replace")[-2000:]


def _last_line(output: str) -> str:
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    return lines[-1][:300] if lines else ""


def ytdlp_command(source_url: str, workdir: Path, *, max_seconds: int) -> list[str]:
    """yt-dlp sans proxy, sans cookies, sans configuration externe ; directs et vidéos trop longues refusés."""
    return [
        sys.executable,
        "-m",
        "yt_dlp",
        "--ignore-config",
        "--proxy",
        "",
        "--no-playlist",
        "--no-warnings",
        "--no-progress",
        "--retries",
        "2",
        "--socket-timeout",
        "30",
        "--max-filesize",
        MAX_DOWNLOAD_SIZE,
        "--match-filter",
        f"!is_live & duration<=?{max_seconds}",
        "-f",
        YTDLP_FORMAT,
        "-o",
        str(workdir / "source.%(ext)s"),
        "--",
        source_url,
    ]


async def _download_audio(source_url: str, workdir: Path, *, max_seconds: int) -> tuple[SttStatus, Optional[Path]]:
    code, output = await _run(ytdlp_command(source_url, workdir, max_seconds=max_seconds), DOWNLOAD_TIMEOUT_SECONDS)
    if "does not pass filter" in output:
        return "too_long", None
    files = sorted(p for p in workdir.glob("source.*") if p.is_file() and p.suffix not in (".part", ".ytdl"))
    if code != 0 or not files:
        logger.warning(f"[VOXTRAL-STT] audio download failed (code={code}): {_last_line(output)}")
        return "unavailable", None
    return "ok", files[0]


async def _split_audio(source: Path, workdir: Path, *, max_seconds: int, chunk_len: int) -> list[Path]:
    """Son seul, MP3 mono 16 kHz 48 kb/s, coupé en tranches de `chunk_len` secondes."""
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(source),
        "-t",
        str(max_seconds),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "libmp3lame",
        "-b:a",
        "48k",
        "-f",
        "segment",
        "-segment_time",
        str(chunk_len),
        "-reset_timestamps",
        "1",
        str(workdir / "chunk_%03d.mp3"),
    ]
    code, output = await _run(cmd, FFMPEG_TIMEOUT_SECONDS)
    chunks = sorted(workdir.glob("chunk_*.mp3"))
    if code != 0 or not chunks:
        logger.warning(f"[VOXTRAL-STT] ffmpeg failed (code={code}): {_last_line(output)}")
        return []
    return chunks


# ═══════════════════════════════════════════════════════════════════════════════
# 🎙️ TRANSCRIPTION
# ═══════════════════════════════════════════════════════════════════════════════


def _normalize_lang(raw: Any) -> Optional[str]:
    if not isinstance(raw, str):
        return None
    match = _LANG_RE.match(raw.strip())
    return match.group(1).lower() if match else None


def _parse_chunk(payload: Any) -> _ChunkTranscript:
    if not isinstance(payload, dict):
        raise VoxtralError("unexpected response body")
    segments: list[tuple[float, str]] = []
    for seg in payload.get("segments") or []:
        if not isinstance(seg, dict):
            continue
        text = str(seg.get("text") or "").strip()
        if not text:
            continue
        try:
            start = float(seg.get("start") or 0.0)
        except (TypeError, ValueError):
            start = 0.0
        segments.append((start, text))
    text = str(payload.get("text") or "").strip() or " ".join(t for _, t in segments)
    usage = payload.get("usage")
    try:
        audio_seconds = float(usage.get("prompt_audio_seconds") or 0) if isinstance(usage, dict) else 0.0
    except (TypeError, ValueError):
        audio_seconds = 0.0
    return _ChunkTranscript(text=text, segments=segments, language=payload.get("language"), audio_seconds=audio_seconds)


async def _transcribe_chunk(client: httpx.AsyncClient, path: Path, *, api_key: str, model: str) -> _ChunkTranscript:
    global _send_return_language
    audio = await asyncio.to_thread(path.read_bytes)
    for attempt in range(3):
        data = {"model": model, "timestamp_granularities": "segment"}
        if _send_return_language:
            data["return_language"] = "true"
        response = await client.post(
            VOXTRAL_STT_URL,
            headers={"Authorization": f"Bearer {api_key}"},
            data=data,
            files={"file": (path.name, audio, "audio/mpeg")},
        )
        if response.status_code == 200:
            return _parse_chunk(response.json())
        body = response.text[:300]
        if response.status_code in (400, 422) and _send_return_language and "return_language" in body:
            _send_return_language = False
            logger.warning("[VOXTRAL-STT] API refused return_language, retrying without it")
            continue
        if response.status_code in (429, 500, 502, 503, 504) and attempt < 2:
            await asyncio.sleep(2 * (attempt + 1))
            continue
        raise VoxtralError(f"HTTP {response.status_code}: {body}")
    raise VoxtralError("retries exhausted")


CLIP_FFMPEG_TIMEOUT_SECONDS = 30


async def _clip_to_mp3(audio: bytes, filename: str) -> Optional[bytes]:
    """Enregistrement du téléphone (m4a, aac, 3gp, webm…) → MP3 mono 16 kHz.

    Même format que les tranches de la chaîne vidéo, accepté par Voxtral. Un
    MP4 se lit depuis un fichier (son index peut être à la fin), pas d'un pipe.
    None si ffmpeg est absent ou échoue : l'appelant envoie alors l'original.
    """
    suffix = Path(filename).suffix or ".m4a"
    try:
        with tempfile.TemporaryDirectory(prefix="deepsight-clip-") as tmp:
            source = Path(tmp) / f"answer{suffix}"
            target = Path(tmp) / "answer.mp3"
            source.write_bytes(audio)
            cmd = [
                "ffmpeg",
                "-nostdin",
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-i",
                str(source),
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-c:a",
                "libmp3lame",
                "-b:a",
                "48k",
                str(target),
            ]
            code, output = await _run(cmd, CLIP_FFMPEG_TIMEOUT_SECONDS)
            if code != 0 or not target.exists() or target.stat().st_size == 0:
                logger.warning(f"[VOXTRAL-STT] clip conversion failed (code={code}): {_last_line(output)}")
                return None
            return target.read_bytes()
    except (OSError, ValueError) as exc:
        logger.warning(f"[VOXTRAL-STT] clip conversion unavailable: {exc}")
        return None


async def transcribe_clip(audio: bytes, *, filename: str, mime: str = "audio/mp4") -> str:
    """Transcribe a short recording (a spoken answer to the oral Tutor).

    The clip is converted to MP3 first (ffmpeg), like the video chunks, then
    sent in one Mistral request; the model detects the language. Raises
    VoxtralError when the key is missing or the API keeps failing; returns ""
    on silence.
    """
    api_key = get_mistral_key()
    if not api_key:
        raise VoxtralError("MISTRAL_API_KEY missing")
    if mime != "audio/mpeg":
        converted = await _clip_to_mp3(audio, filename)
        if converted:
            audio, filename, mime = converted, "answer.mp3", "audio/mpeg"
    async with _client(60.0) as client:
        for attempt in range(2):
            response = await client.post(
                VOXTRAL_STT_URL,
                headers={"Authorization": f"Bearer {api_key}"},
                data={"model": voxtral_model()},
                files={"file": (filename, audio, mime)},
            )
            if response.status_code == 200:
                payload = response.json() or {}
                return str(payload.get("text") or "").strip()
            if response.status_code in (429, 500, 502, 503, 504) and attempt == 0:
                await asyncio.sleep(1)
                continue
            raise VoxtralError(f"HTTP {response.status_code}: {response.text[:300]}")
    raise VoxtralError("retries exhausted")


async def _transcribe_chunks(chunks: list[Path], *, api_key: str, model: str) -> list[_ChunkTranscript]:
    limit = asyncio.Semaphore(PARALLEL_CHUNKS)
    async with _client(REQUEST_TIMEOUT_SECONDS) as client:

        async def _one(path: Path) -> _ChunkTranscript:
            async with limit:
                return await _transcribe_chunk(client, path, api_key=api_key, model=model)

        results = await asyncio.gather(*(_one(path) for path in chunks), return_exceptions=True)
    for result in results:
        if isinstance(result, BaseException):
            raise result
    return list(results)  # type: ignore[arg-type]


def _format_timestamped(segments: list[tuple[float, str]]) -> str:
    """Même format que les autres sources : une ancre [MM:SS] au plus toutes les 30 s."""
    parts: list[str] = []
    last_anchor = -30.0
    for start, text in segments:
        if start - last_anchor >= 30:
            parts.append(f"\n[{format_seconds_to_timestamp(start)}] {text}")
            last_anchor = start
        else:
            parts.append(f" {text}")
    return "".join(parts).strip()


def merge_chunks(chunks: list[_ChunkTranscript], chunk_len: int) -> SttOutcome:
    """Recolle les tranches : horodatage décalé de `index × chunk_len` secondes."""
    texts: list[str] = []
    segments: list[tuple[float, str]] = []
    language: Optional[str] = None
    audio_seconds = 0.0
    for index, chunk in enumerate(chunks):
        offset = float(index * chunk_len)
        if chunk.text:
            texts.append(chunk.text)
        if chunk.segments:
            segments.extend((offset + start, text) for start, text in chunk.segments)
        elif chunk.text:
            segments.append((offset, chunk.text))
        language = language or _normalize_lang(chunk.language)
        audio_seconds += chunk.audio_seconds
    simple = " ".join(texts).strip()
    if len(simple) < MIN_TRANSCRIPT_CHARS:
        return SttOutcome("no_speech", audio_seconds=audio_seconds)
    return SttOutcome(
        "ok",
        simple=simple,
        timestamped=_format_timestamped(segments) or simple,
        lang=language or "fr",
        audio_seconds=audio_seconds,
    )


async def transcribe_with_voxtral(source_url: str, *, max_seconds: int) -> SttOutcome:
    """Audio de `source_url` → Voxtral. Ne lève pas : le statut dit ce qui a échoué."""
    api_key = get_mistral_key()
    if not api_key or not voxtral_stt_enabled():
        return SttOutcome("disabled")
    model = voxtral_model()
    chunk_len = chunk_seconds()

    async with _stt_slots:
        with tempfile.TemporaryDirectory(prefix="deepsight-stt-") as tmp:
            workdir = Path(tmp)
            try:
                status, source = await _download_audio(source_url, workdir, max_seconds=max_seconds)
                if source is None:
                    return SttOutcome(status)
                chunks = await _split_audio(source, workdir, max_seconds=max_seconds, chunk_len=chunk_len)
                # La source (pour TikTok, un fichier vidéo) disparaît dès que le son est extrait.
                source.unlink(missing_ok=True)
                if not chunks:
                    return SttOutcome("error")
                results = await _transcribe_chunks(chunks, api_key=api_key, model=model)
            except OSError as exc:  # binaire absent, disque plein…
                logger.warning(f"[VOXTRAL-STT] audio processing failed: {type(exc).__name__}: {str(exc)[:300]}")
                return SttOutcome("error")
            except (VoxtralError, httpx.HTTPError, ValueError) as exc:
                logger.warning(f"[VOXTRAL-STT] transcription failed ({model}): {type(exc).__name__}: {str(exc)[:300]}")
                return SttOutcome("error")
    return merge_chunks(results, chunk_len)


# ═══════════════════════════════════════════════════════════════════════════════
# 🎯 POINT D'ENTRÉE — vidéo sans sous-titres
# ═══════════════════════════════════════════════════════════════════════════════


async def transcribe_without_captions(
    *,
    platform: Platform,
    video_id: str,
    url: Optional[str] = None,
    duration: int = 0,
    user_plan: Optional[str] = None,
) -> Optional[NoCaptionTranscript]:
    """Transcrit une vidéo pour laquelle Supadata n'a pas fourni de sous-titres.

    Voxtral d'abord ; si l'audio n'a pas pu être récupéré ou transcrit, génération
    IA Supadata. None si la vidéo dépasse le plafond STT du plan, n'a pas de parole,
    n'est pas une source acceptée, ou si tout a échoué.
    """
    label = f"{platform}:{video_id}"
    source_url = source_url_for(platform, video_id, url)
    if source_url is None:
        logger.info(f"[VOXTRAL-STT] {label}: unsupported source, skipped")
        return None
    plan = user_plan or "free"
    max_seconds = get_max_stt_duration(plan)
    if duration and duration > max_seconds:
        logger.info(f"[VOXTRAL-STT] {label}: {duration}s > STT cap {max_seconds}s for plan={plan}, skipped")
        return None

    started = time.monotonic()
    outcome = await transcribe_with_voxtral(source_url, max_seconds=max_seconds)
    elapsed = time.monotonic() - started
    if outcome.status == "ok":
        minutes = outcome.audio_seconds / 60
        logger.info(
            f"[VOXTRAL-STT] {label}: OK {len(outcome.simple)} chars, lang={outcome.lang}, "
            f"{minutes:.1f} min audio (~${minutes * VOXTRAL_PRICE_PER_MINUTE_USD:.4f}), {elapsed:.1f}s"
        )
        return NoCaptionTranscript(outcome.simple, outcome.timestamped, outcome.lang, VOXTRAL_METHOD)
    if outcome.status in ("no_speech", "too_long"):
        logger.info(f"[VOXTRAL-STT] {label}: {outcome.status} after {elapsed:.1f}s, no Supadata fallback")
        return None

    logger.info(f"[VOXTRAL-STT] {label}: {outcome.status} after {elapsed:.1f}s, trying Supadata AI transcript")
    generated = await fetch_supadata_transcript(source_url, mode="generate")
    if generated is None:
        return None
    simple, timestamped, lang = generated
    logger.info(f"[VOXTRAL-STT] {label}: Supadata AI transcript OK, {len(simple)} chars")
    return NoCaptionTranscript(simple, timestamped or simple, lang, SUPADATA_AI_METHOD)
