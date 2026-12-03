"""Plafond journalier global des analyses sans compte (invité, démo).

Les limites par IP (3 analyses / 24 h) n'arrêtent pas une attaque répartie
sur des milliers d'IP (proxys résidentiels) : chaque analyse anonyme coûte
une transcription (Supadata) et un appel Mistral. Au-delà du plafond du jour
(UTC), les visiteurs sont invités à créer un compte gratuit.

Plafonds réglables sans redéploiement de code :
    ANON_DAILY_CAP_GUEST_ANALYSIS (défaut 500)  — /api/videos/analyze/guest
    ANON_DAILY_CAP_DEMO_ANALYSIS  (défaut 500)  — /api/demo/analyze
Une valeur de 0 désactive le plafond. Le chat de démo n'a pas de plafond
propre : il est borné à 3 questions par session de démo, donc par analyse.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

GUEST_ANALYSIS = "guest_analysis"
DEMO_ANALYSIS = "demo_analysis"

_DEFAULT_CAPS = {
    GUEST_ANALYSIS: 500,
    DEMO_ANALYSIS: 500,
}

CAP_REACHED_MESSAGE = (
    "L'essai sans compte est très demandé aujourd'hui. Créez un compte gratuit pour lancer votre analyse."
)

# Repli quand Redis est indisponible : compteur du process (1 worker en prod).
_local_counts: dict[str, int] = {}


def daily_cap(kind: str) -> int:
    raw = os.environ.get(f"ANON_DAILY_CAP_{kind.upper()}")
    if raw is not None:
        try:
            return max(int(raw), 0)
        except ValueError:
            logger.warning("Invalid ANON_DAILY_CAP_%s=%r, using default", kind.upper(), raw)
    return _DEFAULT_CAPS.get(kind, 0)


def _redis_client():
    try:
        from core.cache import cache_service

        if cache_service._redis_available and cache_service.backend is not None:
            return cache_service.backend.redis
    except Exception:  # noqa: BLE001
        pass
    return None


async def consume_anonymous_budget(kind: str, *, now: datetime | None = None) -> bool:
    """Compte une analyse anonyme du jour ; False si le plafond est déjà atteint."""
    cap = daily_cap(kind)
    if cap <= 0:
        return True
    day = (now or datetime.now(timezone.utc)).strftime("%Y%m%d")
    key = f"deepsight:anon_budget:{kind}:{day}"

    redis = _redis_client()
    if redis is not None:
        try:
            count = await redis.incr(key)
            if count == 1:
                await redis.expire(key, 2 * 86400)
            if count == cap + 1:
                logger.warning("Anonymous daily cap reached", extra={"kind": kind, "cap": cap})
            return count <= cap
        except Exception as exc:  # noqa: BLE001
            logger.warning("Anonymous budget Redis error, using local counter: %s", exc)

    for stale in [k for k in _local_counts if not k.endswith(f":{day}")]:
        del _local_counts[stale]
    _local_counts[key] = _local_counts.get(key, 0) + 1
    return _local_counts[key] <= cap
