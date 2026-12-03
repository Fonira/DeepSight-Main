"""Titres des vidéos analysées (2026-12-03).

YouTube fournit un vrai titre : on le garde. TikTok, Instagram et Facebook
ne donnent qu'une légende (hashtags, mentions, parfois rien) : DeepSight
invente un titre court et factuel d'après l'analyse.

- `generate_video_title` : appelé par la chaîne d'analyse avant l'enregistrement.
- `backfill_generated_titles` : tâche planifiée qui renomme les analyses d'avant.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Optional

from core.llm_provider import llm_complete

logger = logging.getLogger(__name__)

TITLE_MODEL = "mistral-small-2603"
TITLE_MAX_CHARS = 120
CONTEXT_MAX_CHARS = 3000
BACKFILL_BATCH = 25

# Plateformes dont le « titre » est une légende.
CAPTION_PLATFORMS = ("tiktok", "instagram", "facebook")

# Titres de repli posés quand la plateforme n'en donne pas.
GENERIC_TITLES = (
    "",
    "video",
    "vidéo",
    "video sans titre",
    "vidéo sans titre",
    "tiktok",
    "tiktok video",
    "vidéo tiktok",
    "vidéo instagram",
    "vidéo facebook",
    "unknown",
)

_URL = re.compile(r"https?://\S+")
_TAG = re.compile(r"(?<!\w)[#@][\w.\-]+", re.UNICODE)
_SPACES = re.compile(r"\s+")
_LABEL = re.compile(r"^(titre|title)\s*[:\-–]\s*", re.IGNORECASE)


def is_generic_title(title: Any) -> bool:
    if not isinstance(title, str):
        return True
    return title.strip().lower() in GENERIC_TITLES


def needs_generated_title(platform: Optional[str], title: Any) -> bool:
    """YouTube garde son titre ; légendes et titres vides → titre généré."""
    if (platform or "youtube").lower() in CAPTION_PLATFORMS:
        return True
    return is_generic_title(title)


def clean_caption(caption: Any) -> str:
    """Légende sans liens, hashtags ni mentions (contexte du titre)."""
    if not isinstance(caption, str):
        return ""
    text = _URL.sub(" ", caption)
    text = _TAG.sub(" ", text)
    return _SPACES.sub(" ", text).strip()[:500]


def clean_generated_title(raw: Any) -> Optional[str]:
    """Première ligne de la réponse, sans guillemets ni étiquette, 120 car. max."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    line = raw.strip().splitlines()[0]
    line = _LABEL.sub("", line.strip())
    line = line.strip().strip("\"'«»“”*#`").strip()
    line = _SPACES.sub(" ", line)
    if line.endswith("."):
        line = line[:-1].rstrip()
    if len(line) < 3:
        return None
    if len(line) > TITLE_MAX_CHARS:
        cut = line[: TITLE_MAX_CHARS - 1]
        if " " in cut:
            cut = cut[: cut.rfind(" ")]
        line = cut.rstrip(" ,;:-") + "…"
    return line


async def generate_video_title(
    *,
    platform: Optional[str],
    caption: Any,
    channel: Optional[str],
    analysis: Optional[str],
    lang: str = "fr",
) -> Optional[str]:
    """Titre inventé d'après l'analyse (et la légende) ; None si impossible."""
    context = (analysis or "").strip()[:CONTEXT_MAX_CHARS]
    caption_text = clean_caption(caption)
    if not context and not caption_text:
        return None

    language = "anglais" if (lang or "").lower().startswith("en") else "français"
    system = (
        "Tu donnes un titre à une vidéo à partir de son analyse. Réponds uniquement par le titre, "
        f"en {language}, en 4 à 12 mots : le sujet et l'idée principale, factuel et précis. "
        "Pas de guillemets, de hashtags, d'emoji ni de point final, pas d'accroche racoleuse."
    )
    parts = [f"Plateforme : {platform or 'inconnue'}"]
    if channel:
        parts.append(f"Créateur : {channel}")
    if caption_text:
        parts.append(f"Légende de la vidéo : {caption_text}")
    if context:
        parts.append("Analyse :\n" + context)

    try:
        result = await llm_complete(
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": "\n\n".join(parts)},
            ],
            model=TITLE_MODEL,
            max_tokens=40,
            temperature=0.3,
            timeout=30,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("[TITLE] generation failed: %s", exc)
        return None
    content = getattr(result, "content", None) if result is not None else None
    return clean_generated_title(content)


async def backfill_generated_titles(session_maker, limit: int = BACKFILL_BATCH) -> int:
    """Renomme les analyses d'avant (légende ou titre vide), une fois chacune.

    Chaque analyse est réservée par une mise à jour conditionnelle
    (title_source NULL → "pending") : les workers ne la traitent jamais deux
    fois. Sans contenu ni légende : "platform" (titre gardé). Échec du modèle :
    "failed" (titre gardé) et fin du passage. Retourne le nombre d'analyses renommées.
    """
    from sqlalchemy import func, or_, select, update

    from db.database import Summary

    async with session_maker() as session:
        result = await session.execute(
            select(Summary.id)
            .where(
                Summary.title_source.is_(None),
                or_(
                    Summary.platform.in_(CAPTION_PLATFORMS),
                    Summary.video_title.is_(None),
                    func.lower(func.trim(Summary.video_title)).in_(GENERIC_TITLES),
                ),
            )
            .order_by(Summary.id.desc())
            .limit(limit)
        )
        candidate_ids = list(result.scalars().all())

    renamed = 0
    for summary_id in candidate_ids:
        # Réservation atomique : un seul worker traite chaque analyse.
        async with session_maker() as session:
            claim = await session.execute(
                update(Summary)
                .where(Summary.id == summary_id, Summary.title_source.is_(None))
                .values(title_source="pending")
            )
            await session.commit()
            if claim.rowcount != 1:
                continue

            summary = await session.get(Summary, summary_id)
            if summary is None:
                continue
            caption = summary.video_title or summary.video_description
            if not (summary.summary_content or "").strip() and not clean_caption(caption):
                # Rien d'où tirer un titre : on garde celui de la plateforme.
                summary.title_source = "platform"
                await session.commit()
                continue
            title = await generate_video_title(
                platform=summary.platform,
                caption=caption,
                channel=summary.video_channel,
                analysis=summary.summary_content,
                lang=summary.lang or "fr",
            )
            if title:
                summary.original_title = (summary.video_title or "")[:500] or None
                summary.video_title = title
                summary.title_source = "generated"
                renamed += 1
                await session.commit()
                continue
            # Échec (modèle indisponible ou réponse vide) : l'analyse garde son
            # titre et n'est plus reprise ; on s'arrête là pour ce passage plutôt
            # que d'enchaîner les appels pendant une panne.
            summary.title_source = "failed"
            await session.commit()
            break
    return renamed
