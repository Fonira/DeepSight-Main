"""
╔════════════════════════════════════════════════════════════════════════════════════╗
║  👁️ VISUAL SUPADATA — Couche visuelle via Supadata Extract (zéro scraping)        ║
╠════════════════════════════════════════════════════════════════════════════════════╣
║  Supadata « regarde » la vidéo (1 image/s jusqu'à 80 min, plus espacé au-delà)    ║
║  et remplit notre schéma JSON : texte affiché à l'écran relevé à intervalles      ║
║  réguliers, description de l'image, et les champs de l'onglet Visuel. DeepSight   ║
║  ne télécharge rien : compatible PUBLIC_DATA_ONLY (Supadata est un fournisseur    ║
║  autorisé par la règle « pas de scraping »).                                      ║
║                                                                                    ║
║  Coût : 5 crédits Supadata par minute entamée (5 minimum), pris sur le même       ║
║  solde que les transcripts, qui n'ont pas d'autre source en production.           ║
║  Garde-fous, relus à chaque appel (réglables par variable d'env) :                ║
║  • durée max par plan : VISUAL_SUPADATA_MAX_MINUTES_PRO (20) /                    ║
║    VISUAL_SUPADATA_MAX_MINUTES_EXPERT (60) ;                                      ║
║  • réserve pour les transcripts : VISUAL_SUPADATA_RESERVE_CREDITS (1500), lue     ║
║    via GET /v1/me avant chaque job — si le solde est illisible, on n'appelle pas  ║
║    Supadata (fail-closed) ;                                                       ║
║  • VISUAL_SUPADATA_ENABLED=false coupe Supadata (repli vignettes + OCR Mistral).  ║
║                                                                                    ║
║  Densité « Économe » (choix produit 2026-12-01) : 1 relevé toutes les 30 s,       ║
║  3 minimum (Shorts), plafond 40 (Pro) / 60 (Expert).                              ║
╚════════════════════════════════════════════════════════════════════════════════════╝
"""

import asyncio
import logging
import math
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

import httpx

from core.config import get_supadata_key

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════════════
# 📊 CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

SUPADATA_API_BASE = "https://api.supadata.ai/v1"

# Tarif Supadata Extract : 5 crédits par minute entamée, 5 minimum par job.
CREDITS_PER_MINUTE = 5
MIN_CREDITS_PER_JOB = 5
# Supadata refuse les vidéos de plus de 3 h.
SUPADATA_MAX_DURATION_S = 180 * 60

# Densité « Économe » : 1 relevé / 30 s, 3 minimum, plafond par plan.
SCREEN_TEXT_INTERVAL_S = 30
SCREEN_TEXT_MIN = 3
SCREEN_TEXT_CAP_BY_TIER: Dict[str, int] = {"pro": 40, "expert": 60}

# Garde-fous coût (valeurs par défaut, surchargées par l'env).
DEFAULT_MAX_MINUTES_BY_TIER: Dict[str, int] = {"pro": 20, "expert": 60}
DEFAULT_RESERVE_CREDITS = 1500

# Réseau
HTTP_TIMEOUT_S = 20.0
POLL_INTERVAL_S = 2.0

# Bornes du résultat normalisé
MAX_KEY_MOMENTS = 8
MAX_TEXT_PER_ENTRY = 600
MAX_VISUAL_PER_ENTRY = 300
MAX_VISIBLE_TEXT_CHARS = 4000

MODEL_LABEL = "supadata-extract"
SOURCE = "supadata_extract"

VISUAL_STRUCTURES = (
    "talking_head",
    "b_roll",
    "gameplay",
    "slides",
    "tutorial",
    "interview",
    "vlog",
    "mixed",
    "other",
)
MOMENT_TYPES = ("hook", "transition", "reveal", "cta", "peak", "demo")
LEVELS = ("low", "medium", "high")

_LANG_NAMES = {
    "fr": "français",
    "en": "anglais",
    "es": "espagnol",
    "de": "allemand",
    "it": "italien",
    "pt": "portugais",
}


def _client(timeout: float) -> httpx.AsyncClient:
    """Client HTTP Supadata (point d'injection pour les tests)."""
    return httpx.AsyncClient(timeout=timeout)


# ═══════════════════════════════════════════════════════════════════════════════
# 🎚️ RÉGLAGES (plan, env)
# ═══════════════════════════════════════════════════════════════════════════════


def plan_tier(plan: Optional[str]) -> str:
    """'expert' pour Expert ; 'pro' pour tout autre plan payant (pro, starter/plus legacy)."""
    return "expert" if str(plan or "").strip().lower() == "expert" else "pro"


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError:
        logger.warning("[VISUAL_SUPADATA] %s=%r invalide, valeur par défaut %d", name, raw, default)
        return default


def is_supadata_visual_enabled() -> bool:
    """Supadata Extract actif (défaut oui) ; VISUAL_SUPADATA_ENABLED=false le coupe."""
    raw = os.getenv("VISUAL_SUPADATA_ENABLED")
    if raw is None or not raw.strip():
        return True
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def max_minutes_for_plan(plan: Optional[str]) -> int:
    """Durée vidéo max (minutes) pour laquelle on paie Supadata Extract."""
    tier = plan_tier(plan)
    env_name = "VISUAL_SUPADATA_MAX_MINUTES_EXPERT" if tier == "expert" else "VISUAL_SUPADATA_MAX_MINUTES_PRO"
    return max(0, _env_int(env_name, DEFAULT_MAX_MINUTES_BY_TIER[tier]))


def reserve_credits() -> int:
    """Crédits Supadata toujours laissés aux transcripts."""
    return max(0, _env_int("VISUAL_SUPADATA_RESERVE_CREDITS", DEFAULT_RESERVE_CREDITS))


def screen_text_budget(duration_s: float, plan: Optional[str]) -> int:
    """Nombre de relevés demandés : 1 / 30 s, 3 minimum, plafond 40 (Pro) / 60 (Expert)."""
    cap = SCREEN_TEXT_CAP_BY_TIER[plan_tier(plan)]
    wanted = math.ceil(max(0.0, float(duration_s or 0.0)) / SCREEN_TEXT_INTERVAL_S)
    return max(SCREEN_TEXT_MIN, min(cap, wanted))


def estimate_extract_credits(duration_s: float) -> int:
    """Crédits facturés par Supadata pour un job : 5 par minute entamée, 5 minimum."""
    minutes = math.ceil(max(0.0, float(duration_s or 0.0)) / 60.0)
    return max(MIN_CREDITS_PER_JOB, CREDITS_PER_MINUTE * minutes)


def extract_timeout_s(duration_s: float) -> float:
    """Attente max du job : 60 s + 4 s par minute de vidéo, entre 90 s et 7 min.

    Un job abandonné est facturé quand même : on attend large plutôt que de
    payer pour rien.
    """
    minutes = max(0.0, float(duration_s or 0.0)) / 60.0
    return float(min(420.0, max(90.0, 60.0 + 4.0 * minutes)))


# ═══════════════════════════════════════════════════════════════════════════════
# 🌐 SUPADATA — durée, solde de crédits
# ═══════════════════════════════════════════════════════════════════════════════


def duration_from_metadata(data: Any) -> Optional[float]:
    """Durée (s) d'une réponse GET /v1/metadata : `media.duration`, sinon `duration`."""
    if not isinstance(data, dict):
        return None
    media = data.get("media")
    candidates = [media.get("duration") if isinstance(media, dict) else None, data.get("duration")]
    for value in candidates:
        if isinstance(value, bool):
            continue
        try:
            seconds = float(value)
        except (TypeError, ValueError):
            continue
        if seconds > 0 and math.isfinite(seconds):
            return seconds
    return None


async def fetch_duration_via_metadata(url: str, *, log_tag: str = "VISUAL_SUPADATA") -> Optional[float]:
    """Durée de la vidéo via Supadata GET /v1/metadata (1 crédit). None si inconnue.

    Sert quand la durée n'arrive pas de l'amont : le garde-fou coût ne paie
    jamais un Extract sans connaître la durée.
    """
    api_key = get_supadata_key()
    if not api_key:
        return None
    try:
        async with _client(HTTP_TIMEOUT_S) as client:
            resp = await client.get(
                f"{SUPADATA_API_BASE}/metadata",
                params={"url": url},
                headers={"x-api-key": api_key},
            )
    except httpx.HTTPError as e:
        logger.warning("[%s] Supadata metadata request failed: %s", log_tag, e)
        return None
    if resp.status_code != 200:
        logger.warning("[%s] Supadata metadata HTTP %d", log_tag, resp.status_code)
        return None
    try:
        return duration_from_metadata(resp.json())
    except ValueError:
        logger.warning("[%s] Supadata metadata: réponse non JSON", log_tag)
        return None


async def get_remaining_credits(*, log_tag: str = "VISUAL_SUPADATA") -> Optional[int]:
    """Crédits restants sur la période Supadata (GET /v1/me). None si illisible."""
    api_key = get_supadata_key()
    if not api_key:
        return None
    try:
        async with _client(HTTP_TIMEOUT_S) as client:
            resp = await client.get(f"{SUPADATA_API_BASE}/me", headers={"x-api-key": api_key})
    except httpx.HTTPError as e:
        logger.warning("[%s] Supadata /me request failed: %s", log_tag, e)
        return None
    if resp.status_code != 200:
        logger.warning("[%s] Supadata /me HTTP %d", log_tag, resp.status_code)
        return None
    try:
        data = resp.json()
        remaining = float(data["maxCredits"]) - float(data["usedCredits"])
    except (ValueError, KeyError, TypeError):
        logger.warning("[%s] Supadata /me: réponse inattendue", log_tag)
        return None
    return int(remaining)


# ═══════════════════════════════════════════════════════════════════════════════
# 🧾 REQUÊTE — schéma JSON + consigne
# ═══════════════════════════════════════════════════════════════════════════════


def build_extract_schema() -> Dict[str, Any]:
    """Schéma JSON (draft-07) envoyé à Supadata.

    Reprend les champs de l'onglet Visuel (web, mobile, extension) et ajoute
    `screen_text`, le relevé horodaté de ce qui est montré à l'écran. Pas de
    minItems / maxItems / maxLength : Supadata les déconseille ; le nombre de
    relevés est demandé dans la consigne.
    """
    return {
        "type": "object",
        "properties": {
            "visual_hook": {
                "type": "string",
                "description": "1-2 phrases sur ce qu'on voit dans les 5 premières secondes (plan, sujet, texte affiché).",
            },
            "visual_structure": {
                "type": "string",
                "enum": list(VISUAL_STRUCTURES),
                "description": "Format visuel dominant de la vidéo.",
            },
            "summary_visual": {
                "type": "string",
                "description": "2-3 phrases sur ce que les images apportent en plus de la parole (supports, démonstrations, style).",
            },
            "screen_text": {
                "type": "array",
                "description": "Relevés réguliers de ce qui est affiché à l'écran, dans l'ordre chronologique.",
                "items": {
                    "type": "object",
                    "properties": {
                        "timestamp_s": {
                            "type": "number",
                            "description": "Moment du relevé, en secondes depuis le début de la vidéo.",
                        },
                        "text": {
                            "type": "string",
                            "description": "Texte lisible à l'écran recopié mot pour mot, dans sa langue d'origine. Chaîne vide si aucun texte.",
                        },
                        "visual": {
                            "type": "string",
                            "description": "Une phrase sur ce que montre l'image.",
                        },
                    },
                    "required": ["timestamp_s", "text", "visual"],
                },
            },
            "key_moments": {
                "type": "array",
                "description": "Au plus 8 moments visuellement marquants.",
                "items": {
                    "type": "object",
                    "properties": {
                        "timestamp_s": {"type": "number"},
                        "description": {"type": "string"},
                        "type": {"type": "string", "enum": list(MOMENT_TYPES)},
                    },
                    "required": ["timestamp_s", "description", "type"],
                },
            },
            "visual_seo_indicators": {
                "type": "object",
                "properties": {
                    "hook_brightness": {"type": "string", "enum": list(LEVELS)},
                    "face_visible_in_hook": {"type": "boolean"},
                    "burned_in_subtitles": {"type": "boolean"},
                    "high_motion_intro": {"type": "boolean"},
                },
            },
        },
        "required": ["visual_hook", "visual_structure", "summary_visual", "screen_text", "key_moments"],
    }


def build_extract_prompt(*, samples: int, interval_s: int, lang: str = "fr") -> str:
    """Consigne envoyée avec le schéma (texte brut : Supadata refuse un schéma dans le prompt)."""
    language = _LANG_NAMES.get(str(lang or "fr").strip().lower()[:2], "français")
    return (
        "Tu analyses la partie VISUELLE de cette vidéo pour compléter sa transcription : "
        "ce qui est dit est déjà connu, on veut ce qui est MONTRÉ.\n"
        f"- screen_text : environ {samples} relevés, à peu près un toutes les {interval_s} secondes, "
        "répartis du début à la fin, en privilégiant les moments où l'écran change. "
        "timestamp_s = secondes depuis le début de la vidéo. "
        "text = tout le texte lisible à l'écran, recopié mot pour mot dans sa langue d'origine "
        "(titres, slides, légendes, chiffres, graphiques, code, sous-titres incrustés) ; "
        "chaîne vide s'il n'y en a pas. "
        "visual = une phrase sur ce que montre l'image (schéma, graphique, démonstration, "
        "personne face caméra…).\n"
        "- key_moments : au plus 8 moments visuellement marquants.\n"
        "- N'invente rien : un texte illisible ne doit pas être recopié.\n"
        f"- Rédige visual_hook, summary_visual et les champs visual et description en {language}."
    )


# ═══════════════════════════════════════════════════════════════════════════════
# 🧹 NORMALISATION — réponse Supadata → dict compatible onglet Visuel
# ═══════════════════════════════════════════════════════════════════════════════

_CLOCK_RE = re.compile(r"^\s*(?:(\d+):)?(\d{1,2}):(\d{2})(?:\.\d+)?\s*$")


def _to_seconds(value: Any) -> Optional[float]:
    """12.5 → 12.5 ; '1:05' → 65 ; '01:02:03' → 3723 ; '42s' → 42. None si illisible."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        seconds = float(value)
    elif isinstance(value, str):
        match = _CLOCK_RE.match(value)
        if match:
            hours = int(match.group(1) or 0)
            return float(hours * 3600 + int(match.group(2)) * 60 + int(match.group(3)))
        try:
            seconds = float(value.strip().rstrip("sS"))
        except ValueError:
            return None
    else:
        return None
    if not math.isfinite(seconds) or seconds < 0:
        return None
    return seconds


def _clean_text(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    text = re.sub(r"\s+", " ", value).strip()
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text


def _downsample(items: List[Any], target: int) -> List[Any]:
    """Garde `target` éléments répartis uniformément (premier et dernier inclus)."""
    if target <= 0 or len(items) <= target:
        return items
    if target == 1:
        return [items[0]]
    step = (len(items) - 1) / (target - 1)
    return [items[round(i * step)] for i in range(target)]


def _normalize_screen_text(raw: Any, duration_s: float, cap: int) -> Tuple[List[Dict[str, Any]], bool]:
    entries: List[Dict[str, Any]] = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        ts = _to_seconds(item.get("timestamp_s"))
        if ts is None:
            continue
        if duration_s > 0:
            ts = min(ts, duration_s)
        text = _clean_text(item.get("text"), MAX_TEXT_PER_ENTRY)
        visual = _clean_text(item.get("visual"), MAX_VISUAL_PER_ENTRY)
        if not text and not visual:
            continue
        entries.append({"timestamp_s": round(ts, 1), "text": text, "visual": visual})

    entries.sort(key=lambda e: e["timestamp_s"])

    # Un écran qui ne change pas (slide affichée 2 min) → un seul relevé.
    deduped: List[Dict[str, Any]] = []
    for entry in entries:
        if deduped and (deduped[-1]["text"].lower(), deduped[-1]["visual"].lower()) == (
            entry["text"].lower(),
            entry["visual"].lower(),
        ):
            continue
        deduped.append(entry)

    downsampled = len(deduped) > cap
    return _downsample(deduped, cap), downsampled


def _normalize_key_moments(raw: Any, duration_s: float) -> List[Dict[str, Any]]:
    moments: List[Dict[str, Any]] = []
    seen: set = set()
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        ts = _to_seconds(item.get("timestamp_s"))
        description = _clean_text(item.get("description"), MAX_VISUAL_PER_ENTRY)
        if ts is None or not description:
            continue
        if duration_s > 0:
            ts = min(ts, duration_s)
        key = round(ts)
        if key in seen:
            continue
        seen.add(key)
        moment_type = str(item.get("type") or "").strip().lower()
        moments.append(
            {
                "timestamp_s": round(ts, 1),
                "description": description,
                "type": moment_type if moment_type in MOMENT_TYPES else "peak",
            }
        )
    moments.sort(key=lambda m: m["timestamp_s"])
    return moments[:MAX_KEY_MOMENTS]


def _normalize_seo(raw: Any) -> Dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    seo: Dict[str, Any] = {}
    brightness = str(raw.get("hook_brightness") or "").strip().lower()
    if brightness in LEVELS:
        seo["hook_brightness"] = brightness
    for key in ("face_visible_in_hook", "burned_in_subtitles", "high_motion_intro"):
        if isinstance(raw.get(key), bool):
            seo[key] = raw[key]
    return seo


def _join_unique(texts: List[str], limit: int) -> str:
    seen: set = set()
    parts: List[str] = []
    for text in texts:
        key = text.lower()
        if text and key not in seen:
            seen.add(key)
            parts.append(text)
    joined = " | ".join(parts)
    if len(joined) > limit:
        joined = joined[: limit - 1].rstrip() + "…"
    return joined


def normalize_extract_data(
    data: Any,
    *,
    duration_s: float,
    plan: Optional[str],
) -> Optional[Dict[str, Any]]:
    """Réponse Supadata → dict au format de l'onglet Visuel + `screen_text`.

    Renvoie None si la réponse n'apporte rien (ni relevé, ni accroche, ni résumé).
    """
    if not isinstance(data, dict):
        return None
    cap = SCREEN_TEXT_CAP_BY_TIER[plan_tier(plan)]
    screen_text, downsampled = _normalize_screen_text(data.get("screen_text"), duration_s, cap)
    visual_hook = _clean_text(data.get("visual_hook"), 500)
    summary_visual = _clean_text(data.get("summary_visual"), 1200)
    if not screen_text and not visual_hook and not summary_visual:
        return None

    structure = str(data.get("visual_structure") or "").strip().lower()
    if structure and structure not in VISUAL_STRUCTURES:
        structure = "other"

    return {
        "visual_hook": visual_hook,
        "visual_structure": structure,
        "key_moments": _normalize_key_moments(data.get("key_moments"), duration_s),
        "visible_text": _join_unique([e["text"] for e in screen_text], MAX_VISIBLE_TEXT_CHARS),
        "visual_seo_indicators": _normalize_seo(data.get("visual_seo_indicators")),
        "summary_visual": summary_visual,
        "model_used": MODEL_LABEL,
        "frames_analyzed": len(screen_text),
        "frames_downsampled": downsampled,
        "screen_text": screen_text,
        "source": SOURCE,
    }


# ═══════════════════════════════════════════════════════════════════════════════
# 🚀 API PUBLIQUE
# ═══════════════════════════════════════════════════════════════════════════════


async def _poll_extract_job(
    client: httpx.AsyncClient,
    api_key: str,
    job_id: str,
    *,
    timeout_s: float,
    log_tag: str,
) -> Tuple[Optional[Dict[str, Any]], str]:
    """Attend la fin du job. Renvoie (data, "ok") ou (None, raison)."""
    deadline = time.monotonic() + timeout_s
    while True:
        await asyncio.sleep(POLL_INTERVAL_S)
        try:
            resp = await client.get(
                f"{SUPADATA_API_BASE}/extract/{job_id}",
                headers={"x-api-key": api_key},
            )
        except httpx.HTTPError as e:
            # Coupure passagère : on continue jusqu'à l'échéance.
            logger.warning("[%s] Supadata extract poll error: %s", log_tag, e)
            resp = None

        if resp is not None:
            if resp.status_code == 404:
                return None, "job_not_found"
            if resp.status_code == 200:
                try:
                    body = resp.json()
                except ValueError:
                    body = {}
                status = body.get("status") if isinstance(body, dict) else None
                if status == "completed":
                    data = body.get("data")
                    return (data, "ok") if isinstance(data, dict) else (None, "empty_result")
                if status == "failed":
                    error = body.get("error")
                    code = error.get("error") if isinstance(error, dict) else None
                    return None, f"job_failed:{code or 'unknown'}"

        if time.monotonic() >= deadline:
            return None, "timeout"


async def run_supadata_extract(
    url: str,
    *,
    duration_s: Optional[float],
    plan: Optional[str],
    lang: str = "fr",
    log_tag: str = "VISUAL_SUPADATA",
) -> Tuple[Optional[Dict[str, Any]], str, int]:
    """Lance un job Supadata Extract et attend son résultat.

    Renvoie `(analysis | None, raison, crédits_estimés)`. Les crédits valent 0
    quand aucun job n'a été lancé. Raisons : ok, disabled, no_key,
    unknown_duration, too_long, balance_unavailable, credit_reserve,
    limit_exceeded, http_<code>, no_job_id, job_failed:<code>, job_not_found,
    timeout, empty_result, error. Ne lève jamais.
    """
    if not is_supadata_visual_enabled():
        return None, "disabled", 0
    api_key = get_supadata_key()
    if not api_key:
        return None, "no_key", 0
    if not duration_s or duration_s <= 0:
        return None, "unknown_duration", 0

    max_s = min(max_minutes_for_plan(plan) * 60, SUPADATA_MAX_DURATION_S)
    if duration_s > max_s:
        return None, "too_long", 0

    credits = estimate_extract_credits(duration_s)
    remaining = await get_remaining_credits(log_tag=log_tag)
    if remaining is None:
        return None, "balance_unavailable", 0
    reserve = reserve_credits()
    if remaining - credits < reserve:
        logger.warning(
            "[%s] Supadata reserve reached: remaining=%d cost=%d reserve=%d",
            log_tag,
            remaining,
            credits,
            reserve,
        )
        return None, "credit_reserve", 0

    samples = screen_text_budget(duration_s, plan)
    payload = {
        "url": url,
        "prompt": build_extract_prompt(samples=samples, interval_s=SCREEN_TEXT_INTERVAL_S, lang=lang),
        "schema": build_extract_schema(),
    }
    t0 = time.time()
    try:
        async with _client(HTTP_TIMEOUT_S) as client:
            resp = await client.post(
                f"{SUPADATA_API_BASE}/extract",
                json=payload,
                headers={"x-api-key": api_key},
            )
            if resp.status_code == 429:
                logger.warning("[%s] Supadata extract refused: limit-exceeded", log_tag)
                return None, "limit_exceeded", 0
            if resp.status_code not in (200, 202):
                logger.warning("[%s] Supadata extract HTTP %d: %s", log_tag, resp.status_code, resp.text[:200])
                return None, f"http_{resp.status_code}", 0
            try:
                job_id = (resp.json() or {}).get("jobId")
            except (ValueError, AttributeError):
                job_id = None
            if not job_id:
                return None, "no_job_id", 0

            logger.info(
                "[%s] Supadata extract job %s started (duration=%.0fs samples=%d credits≈%d)",
                log_tag,
                job_id,
                duration_s,
                samples,
                credits,
            )
            data, reason = await _poll_extract_job(
                client,
                api_key,
                job_id,
                timeout_s=extract_timeout_s(duration_s),
                log_tag=log_tag,
            )
    except httpx.HTTPError as e:
        logger.warning("[%s] Supadata extract request failed: %s", log_tag, e)
        return None, "error", 0

    if data is None:
        logger.warning("[%s] Supadata extract job ended without data: %s", log_tag, reason)
        return None, reason, credits

    analysis = normalize_extract_data(data, duration_s=duration_s, plan=plan)
    if analysis is None:
        return None, "empty_result", credits

    logger.info(
        "[%s] Supadata extract OK in %.1fs (screen_text=%d, credits≈%d)",
        log_tag,
        time.time() - t0,
        len(analysis["screen_text"]),
        credits,
    )
    return analysis, "ok", credits
