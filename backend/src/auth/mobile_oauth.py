"""Connexion Google / Facebook depuis l'app mobile : flux serveur + PKCE.

L'app ouvre le flux web existant dans le navigateur d'authentification du
téléphone (ASWebAuthenticationSession sur iOS, Custom Tabs sur Android) :

    GET /api/auth/{provider}/login?redirect=true&client=mobile&code_challenge=…
        → fournisseur → GET /api/auth/{provider}/callback

`/login` dépose, en plus du cookie de state (auth/oauth_state.py), un cookie
qui marque le flux comme mobile et garde le challenge PKCE. Le callback ne met
alors aucun jeton dans l'URL : il redirige vers
deepsight://oauth-callback?login_code=… (JWT de 2 minutes, à usage unique, lié
au challenge). L'app l'échange contre ses jetons (POST /api/auth/oauth/exchange)
avec le `code_verifier` qu'elle seule connaît (RFC 7636, S256) : une autre app
qui intercepterait le lien deepsight:// ne pourrait rien en faire.

L'adresse de retour est fixe : aucun paramètre envoyé par le client ne choisit
où l'API redirige.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import urlencode

import jwt
from fastapi import Request, Response
from jwt.exceptions import PyJWTError

import core.config as _core_config
from core.logging import logger

MOBILE_REDIRECT_URI = "deepsight://oauth-callback"
HANDOFF_TTL_SECONDS = 600
LOGIN_CODE_TTL_SECONDS = 120

_COOKIE_PATH = "/api/auth"
_LOGIN_CODE_TYPE = "oauth_login_code"
_LOGIN_CODE_AUDIENCE = "deepsight:oauth_login_code"

# PKCE S256 : challenge = base64url(sha256(verifier)) sans padding → 43 caractères.
_CODE_CHALLENGE_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")
_CODE_VERIFIER_RE = re.compile(r"^[A-Za-z0-9._~-]{43,128}$")

# Repli en mémoire pour l'usage unique quand Redis est absent (dev, tests).
_LOCAL_CLAIMS: dict[str, float] = {}


# ═══════════════════════════════════════════════════════════════════════════════
# PKCE
# ═══════════════════════════════════════════════════════════════════════════════


def is_valid_code_challenge(value: Optional[str]) -> bool:
    return bool(value and _CODE_CHALLENGE_RE.match(value))


def pkce_challenge_from_verifier(code_verifier: str) -> str:
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


# ═══════════════════════════════════════════════════════════════════════════════
# Cookie « flux mobile » (même portée et même durée que le cookie de state)
# ═══════════════════════════════════════════════════════════════════════════════


def _cookie_name(provider: str) -> str:
    return f"ds_oauth_mobile_{provider}"


def _secure_cookie() -> bool:
    return _core_config.APP_URL.startswith("https://")


def attach_mobile_cookie(response: Response, provider: str, code_challenge: str) -> None:
    response.set_cookie(
        key=_cookie_name(provider),
        value=code_challenge,
        max_age=HANDOFF_TTL_SECONDS,
        path=_COOKIE_PATH,
        secure=_secure_cookie(),
        httponly=True,
        samesite="lax",
    )


def clear_mobile_cookie(response: Response, provider: str) -> None:
    response.delete_cookie(
        key=_cookie_name(provider),
        path=_COOKIE_PATH,
        secure=_secure_cookie(),
        httponly=True,
        samesite="lax",
    )


def mobile_code_challenge(request: Request, provider: str) -> Optional[str]:
    """Challenge PKCE si CE navigateur a lancé la connexion depuis l'app, sinon None."""
    value = request.cookies.get(_cookie_name(provider))
    return value if is_valid_code_challenge(value) else None


def mobile_redirect_url(**params: Optional[str]) -> str:
    query = urlencode({key: value for key, value in params.items() if value is not None})
    return f"{MOBILE_REDIRECT_URI}?{query}"


# ═══════════════════════════════════════════════════════════════════════════════
# Login code (retour vers l'app)
# ═══════════════════════════════════════════════════════════════════════════════


def _jwt_secret() -> str:
    return _core_config.JWT_CONFIG["SECRET_KEY"]


def _jwt_algorithm() -> str:
    return _core_config.JWT_CONFIG.get("ALGORITHM", "HS256")


def create_login_code(
    *,
    user_id: int,
    session_token: Optional[str],
    code_challenge: str,
    provider: str,
) -> str:
    """Code de connexion signé, lié au challenge PKCE. Son `aud` dédié l'empêche
    d'être accepté comme access ou refresh token."""
    now = datetime.now(timezone.utc)
    payload = {
        "type": _LOGIN_CODE_TYPE,
        "aud": _LOGIN_CODE_AUDIENCE,
        "sub": str(user_id),
        "ses": session_token,
        "cc": code_challenge,
        "prv": provider,
        "jti": secrets.token_urlsafe(16),
        "iat": now,
        "exp": now + timedelta(seconds=LOGIN_CODE_TTL_SECONDS),
    }
    return jwt.encode(payload, _jwt_secret(), algorithm=_jwt_algorithm())


async def consume_login_code(login_code: str, code_verifier: str) -> Optional[dict]:
    """Valide le code (signature, expiration, PKCE) et le consomme.

    Retourne le contenu du code, ou None s'il est invalide ou déjà utilisé.
    """
    if not login_code or not code_verifier or not _CODE_VERIFIER_RE.match(code_verifier):
        return None
    try:
        payload = jwt.decode(
            login_code,
            _jwt_secret(),
            algorithms=[_jwt_algorithm()],
            audience=_LOGIN_CODE_AUDIENCE,
        )
    except PyJWTError as exc:
        logger.warning(f"Mobile OAuth: login code refusé: {type(exc).__name__}")
        return None
    if payload.get("type") != _LOGIN_CODE_TYPE or not payload.get("jti") or not payload.get("sub"):
        return None
    expected = payload.get("cc") or ""
    if not hmac.compare_digest(pkce_challenge_from_verifier(code_verifier), expected):
        logger.warning("Mobile OAuth: code_verifier différent du challenge")
        return None
    remaining = max(1, int(payload.get("exp", 0) - time.time()))
    if not await _claim_once(f"oauth_login_code:{payload['jti']}", remaining):
        logger.warning(f"Mobile OAuth: login code déjà utilisé (user {payload.get('sub')})")
        return None
    return payload


async def _claim_once(key: str, ttl_seconds: int) -> bool:
    """True au premier appel pour `key` pendant `ttl_seconds`, False ensuite (SET NX)."""
    try:
        from core.security import _get_redis_client

        redis = _get_redis_client()
    except Exception:  # noqa: BLE001 — Redis absent : repli local
        redis = None

    if redis is not None:
        try:
            return bool(await redis.set(f"auth:once:{key}", "1", ex=ttl_seconds, nx=True))
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Mobile OAuth: Redis indisponible pour l'usage unique, repli local: {exc}")

    now = time.time()
    for claimed_key, expires_at in list(_LOCAL_CLAIMS.items()):
        if expires_at < now:
            del _LOCAL_CLAIMS[claimed_key]
    if key in _LOCAL_CLAIMS:
        return False
    _LOCAL_CLAIMS[key] = now + ttl_seconds
    return True
