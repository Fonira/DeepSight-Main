"""Frein au bruteforce réparti sur un même compte (POST /api/auth/login).

Le rate limiter compte les tentatives par IP (5/min, 30/h). Un attaquant qui
dispose de beaucoup d'IP pouvait donc enchaîner des milliers d'essais de mot
de passe sur un même compte (mot de passe de 6 caractères minimum).

Ici, les échecs sont comptés par adresse e-mail, toutes IP confondues :
après ``MAX_FAILURES`` échecs dans la fenêtre, les tentatives sur ce compte
sont refusées jusqu'à la fin de la fenêtre. Une connexion réussie remet le
compteur à zéro. « Mot de passe oublié » reste utilisable pendant le blocage.
"""

from __future__ import annotations

import hashlib
import logging
import time

logger = logging.getLogger(__name__)

MAX_FAILURES = 10
WINDOW_SECONDS = 15 * 60

LOCKED_MESSAGE = (
    "Trop de tentatives de connexion sur ce compte. Réessayez dans quelques minutes "
    "ou réinitialisez votre mot de passe."
)

# Repli sans Redis : clé → (nombre d'échecs, expiration)
_local: dict[str, tuple[int, float]] = {}


def _key(email: str) -> str:
    digest = hashlib.sha256((email or "").strip().lower().encode("utf-8")).hexdigest()[:32]
    return f"auth:login_fail:{digest}"


def _redis_client():
    try:
        from core.cache import cache_service

        if cache_service._redis_available and cache_service.backend is not None:
            return cache_service.backend.redis
    except Exception:  # noqa: BLE001
        pass
    return None


def _local_get(key: str) -> tuple[int, int]:
    count, expires_at = _local.get(key, (0, 0.0))
    remaining = int(expires_at - time.time())
    if remaining <= 0:
        _local.pop(key, None)
        return 0, 0
    return count, remaining


async def seconds_locked(email: str, max_failures: int = MAX_FAILURES) -> int:
    """Secondes de blocage restantes pour ce compte (0 si les essais sont permis).

    ``max_failures`` : seuil propre à un usage (5 pour les codes 2FA, cf. auth/two_factor.py).
    """
    key = _key(email)
    redis = _redis_client()
    if redis is not None:
        try:
            raw = await redis.get(key)
            if raw is not None and int(raw) >= max_failures:
                ttl = await redis.ttl(key)
                return int(ttl) if isinstance(ttl, int) and ttl > 0 else WINDOW_SECONDS
            return 0
        except Exception as exc:  # noqa: BLE001
            logger.warning("Login throttle Redis read failed: %s", exc)
    count, remaining = _local_get(key)
    return remaining if count >= max_failures else 0


async def record_failure(email: str, max_failures: int = MAX_FAILURES) -> None:
    key = _key(email)
    redis = _redis_client()
    if redis is not None:
        try:
            count = await redis.incr(key)
            if count == 1:
                await redis.expire(key, WINDOW_SECONDS)
            if count == max_failures:
                logger.warning("Login locked after repeated failures", extra={"account_key": key})
            return
        except Exception as exc:  # noqa: BLE001
            logger.warning("Login throttle Redis write failed: %s", exc)
    count, remaining = _local_get(key)
    expires_at = time.time() + (remaining if count else WINDOW_SECONDS)
    _local[key] = (count + 1, expires_at)


async def reset(email: str) -> None:
    key = _key(email)
    _local.pop(key, None)
    redis = _redis_client()
    if redis is not None:
        try:
            await redis.delete(key)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Login throttle Redis reset failed: %s", exc)
