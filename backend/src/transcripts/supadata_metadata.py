"""
Lecture des réponses Supadata GET https://api.supadata.ai/v1/metadata.

Le format unifié de Supadata range la durée et la miniature sous `media`
(`media.duration`, `media.thumbnailUrl`) ; l'ancien format les plaçait à la
racine (`duration`, `thumbnail`). Lire seulement la racine donnait une durée
de 0 : la vidéo passait pour « durée inconnue » (limite invité, routage par
durée, couche visuelle). Ces helpers lisent les deux formats.
"""

import math
from typing import Any, Optional


def supadata_media_duration(data: Any) -> Optional[float]:
    """Durée en secondes (`media.duration`, sinon `duration`). None si absente."""
    if not isinstance(data, dict):
        return None
    media = data.get("media")
    candidates = (media.get("duration") if isinstance(media, dict) else None, data.get("duration"))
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


def supadata_thumbnail_url(data: Any) -> str:
    """URL de la miniature (`media.thumbnailUrl`, sinon `thumbnail`). '' si absente."""
    if not isinstance(data, dict):
        return ""
    media = data.get("media")
    if isinstance(media, dict):
        url = media.get("thumbnailUrl")
        if isinstance(url, str) and url:
            return url
    url = data.get("thumbnail")
    return url if isinstance(url, str) else ""
