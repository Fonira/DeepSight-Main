"""🔒 Verrou du mode privé : tout refuser par défaut.

Quand le mode privé est actif (``core.config.is_private_mode()``, actif par
défaut en production), chaque requête doit porter la session d'un compte
autorisé (admin / allowlist, cf. ``auth.dependencies.is_private_mode_allowed``).
Seules les routes listées ci-dessous passent sans session : connexion,
webhooks signés, santé, et les deux appels de la vitrine publique.

Pourquoi un verrou global : une centaine de routes de l'API ne demandent pas de
connexion (tendances, partages, pages SEO, statistiques, caches…). Les fermer
une à une laissait passer les suivantes ; ici, toute nouvelle route reste
fermée tant qu'elle n'est pas ajoutée explicitement à la liste.

Le jeton est lu dans ``Authorization: Bearer`` ou, pour les flux SSE qui ne
peuvent pas envoyer d'en-tête, dans le paramètre ``token``. Il est validé par
``get_current_user`` (signature, révocation, session, mode privé) : un jeton
expiré rend la même 401 qu'ailleurs, pour que les applis le rafraîchissent.

Middleware ASGI pur (pas BaseHTTPMiddleware) : les réponses en streaming
(SSE) traversent sans être mises en mémoire tampon.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Optional
from urllib.parse import parse_qs

from fastapi import HTTPException

import core.config as _core_config

logger = logging.getLogger(__name__)

# (méthode, chemin exact). HEAD suit les règles de GET.
PUBLIC_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        # Santé : healthcheck Docker, deploy.sh, supervision externe
        ("GET", "/"),
        ("GET", "/health"),
        ("GET", "/health/ready"),
        ("GET", "/api/health/ping"),
        ("GET", "/api/v1/health"),
        # Connexion (chaque route applique elle-même le mode privé et la 2FA)
        ("POST", "/api/auth/login"),
        ("POST", "/api/auth/refresh"),
        ("POST", "/api/auth/2fa/verify"),
        ("POST", "/api/auth/forgot-password"),
        ("POST", "/api/auth/reset-password"),
        ("GET", "/api/auth/access"),
        ("GET", "/api/auth/google/login"),
        ("GET", "/api/auth/google/callback"),
        ("POST", "/api/auth/google/callback"),
        ("POST", "/api/auth/google/token"),
        ("GET", "/api/auth/facebook/login"),
        ("GET", "/api/auth/facebook/callback"),
        ("POST", "/api/auth/apple/token"),
        ("POST", "/api/auth/apple/callback"),
        # App mobile : boutons proposés, puis échange du code de connexion
        # Google/Facebook (PKCE, usage unique) contre les jetons
        ("GET", "/api/auth/providers"),
        ("POST", "/api/auth/oauth/exchange"),
        # Webhooks signés (Stripe, ElevenLabs)
        ("POST", "/api/billing/webhook"),
        ("POST", "/api/stripe/webhook"),
        ("POST", "/api/voice/webhook"),
        # Vitrine publique : grille tarifaire et formulaire de contact
        ("GET", "/api/billing/plans"),
        ("POST", "/api/contact"),
    }
)

# (méthode, préfixe). Les routes sous ces préfixes n'acceptent qu'un segment
# final ou servent des fichiers : pas de traversée vers d'autres routes.
PUBLIC_PREFIXES: tuple[tuple[str, str], ...] = (
    # Outils de l'agent vocal appelés par ElevenLabs (jeton d'outil signé)
    ("POST", "/api/voice/tools/"),
    # Tâches planifiées (secret CRON vérifié par la route)
    ("POST", "/api/health/cron/"),
    # Fichiers chargés par <img> / <audio>, donc sans en-tête Authorization
    ("GET", "/api/thumbnails/"),
    ("GET", "/api/exports/audio/"),
)


def is_public(method: str, path: str) -> bool:
    """True si la route reste joignable sans session pendant le mode privé."""
    method = "GET" if method.upper() == "HEAD" else method.upper()
    exact = path.rstrip("/") or "/"
    if (method, exact) in PUBLIC_ROUTES:
        return True
    return any(method == m and path.startswith(prefix) for m, prefix in PUBLIC_PREFIXES)


def _private_mode_detail() -> dict:
    from auth.dependencies import enforce_private_mode

    try:
        enforce_private_mode(None)
    except HTTPException as exc:
        return exc.detail  # type: ignore[return-value]
    return {"code": "private_mode", "message": "Accès privé."}


def _token_from_scope(scope: dict) -> Optional[str]:
    for name, value in scope.get("headers") or []:
        if name == b"authorization":
            raw = value.decode("latin-1").strip()
            if raw[:7].lower() == "bearer ":
                return raw[7:].strip() or None
            return None
    query = parse_qs((scope.get("query_string") or b"").decode("latin-1"))
    values = query.get("token")
    if values and values[0]:
        return values[0]
    return None


async def _denial_for_token(token: str) -> Optional[tuple[int, Any, dict]]:
    """None si le jeton ouvre une session autorisée, sinon (statut, detail, en-têtes)."""
    from fastapi.security import HTTPAuthorizationCredentials

    from auth.dependencies import get_current_user
    from db.database import async_session_maker

    try:
        async with async_session_maker() as session:
            await get_current_user(
                credentials=HTTPAuthorizationCredentials(scheme="Bearer", credentials=token),
                token=None,
                session=session,
            )
    except HTTPException as exc:
        return exc.status_code, exc.detail, dict(exc.headers or {})
    except Exception as exc:  # noqa: BLE001 — on ferme en cas de doute
        logger.error("Private mode gate: session check failed: %s", type(exc).__name__)
        return 503, {"code": "service_unavailable", "message": "Service temporairement indisponible."}, {}
    return None


async def _send_json(send, status_code: int, detail: Any, headers: dict) -> None:
    body = json.dumps({"detail": detail}, ensure_ascii=False).encode("utf-8")
    raw_headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode("ascii")),
        (b"cache-control", b"no-store"),
    ]
    for key, value in headers.items():
        raw_headers.append((key.lower().encode("latin-1"), str(value).encode("latin-1")))
    await send({"type": "http.response.start", "status": status_code, "headers": raw_headers})
    await send({"type": "http.response.body", "body": body})


class PrivateModeGateMiddleware:
    """Refuse toute requête sans session autorisée pendant le mode privé."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        scope_type = scope.get("type")
        if scope_type not in ("http", "websocket") or not _core_config.is_private_mode():
            await self.app(scope, receive, send)
            return

        path = scope.get("path") or "/"
        if scope_type == "http":
            method = (scope.get("method") or "GET").upper()
            # Préflights CORS : répondus par CORSMiddleware, sans donnée.
            if method == "OPTIONS" or is_public(method, path):
                await self.app(scope, receive, send)
                return

        token = _token_from_scope(scope)
        denial = (403, _private_mode_detail(), {}) if token is None else await _denial_for_token(token)
        if denial is None:
            await self.app(scope, receive, send)
            return

        if scope_type == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        await _send_json(send, *denial)
