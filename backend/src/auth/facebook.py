"""Facebook Login — flow serveur (code OAuth), sans SDK JavaScript.

Parcours web :
    GET /api/auth/facebook/login?redirect=true
        → https://www.facebook.com/{version}/dialog/oauth  (scope public_profile,email)
        → GET /api/auth/facebook/callback?code=…&state=…
        → échange du code (secret d'app, côté serveur uniquement)
        → GET /me?fields=id,name,email (+ appsecret_proof)
        → compte DeepSight → {FRONTEND_URL}/auth/callback avec nos JWT

Règles de compte (plus strictes que Google, volontairement) :
- un compte se retrouve UNIQUEMENT par `facebook_id` ;
- aucune fusion automatique avec un compte existant qui a la même adresse :
  Facebook ne garantit pas que l'adresse renvoyée a été vérifiée, une fusion
  par e-mail permettrait de prendre le contrôle d'un compte DeepSight ;
- Facebook ne donne jamais les droits admin ;
- en mode privé, rien n'est créé pour une adresse qui ne pourra pas entrer ;
- adresses jetables refusées, comme à l'inscription classique.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import urllib.parse

import httpx
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

import core.config as _core_config
from billing.plan_config import get_limits
from core.config import FACEBOOK_OAUTH_CONFIG
from core.logging import logger
from db.database import User, hash_password

from .email_policy import find_accounts_sharing_inbox, is_disposable_email
from .service import create_user_session, get_user_by_username

FACEBOOK_SCOPES = "public_profile,email"
_HTTP_TIMEOUT = 10.0


def is_facebook_login_enabled() -> bool:
    return bool(FACEBOOK_OAUTH_CONFIG.get("ENABLED"))


def _graph_version() -> str:
    return FACEBOOK_OAUTH_CONFIG.get("GRAPH_VERSION") or "v27.0"


def facebook_auth_url(state: str) -> str:
    """URL de la boîte de dialogue Facebook Login."""
    params = {
        "client_id": FACEBOOK_OAUTH_CONFIG["APP_ID"],
        "redirect_uri": FACEBOOK_OAUTH_CONFIG["REDIRECT_URI"],
        "state": state,
        "response_type": "code",
        "scope": FACEBOOK_SCOPES,
    }
    return f"https://www.facebook.com/{_graph_version()}/dialog/oauth?{urllib.parse.urlencode(params)}"


def appsecret_proof(access_token: str) -> str:
    """HMAC-SHA256 du jeton avec le secret d'app : un jeton volé seul ne suffit pas."""
    return hmac.new(
        FACEBOOK_OAUTH_CONFIG["APP_SECRET"].encode(),
        access_token.encode(),
        hashlib.sha256,
    ).hexdigest()


async def exchange_facebook_code(code: str) -> str | None:
    """Échange le code contre un jeton d'accès utilisateur (None si échec)."""
    params = {
        "client_id": FACEBOOK_OAUTH_CONFIG["APP_ID"],
        "client_secret": FACEBOOK_OAUTH_CONFIG["APP_SECRET"],
        "redirect_uri": FACEBOOK_OAUTH_CONFIG["REDIRECT_URI"],
        "code": code,
    }
    url = f"https://graph.facebook.com/{_graph_version()}/oauth/access_token"
    try:
        async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
            response = await client.get(url, params=params)
    except httpx.HTTPError as exc:
        logger.warning(f"Facebook token exchange: network error ({type(exc).__name__})")
        return None
    if response.status_code != 200:
        logger.warning(f"Facebook token exchange refused: HTTP {response.status_code}")
        return None
    token = (response.json() or {}).get("access_token")
    return token if isinstance(token, str) and token else None


async def get_facebook_user(access_token: str) -> dict | None:
    """Profil minimal : id, nom, e-mail (None si échec)."""
    params = {
        "fields": "id,name,email",
        "access_token": access_token,
        "appsecret_proof": appsecret_proof(access_token),
    }
    url = f"https://graph.facebook.com/{_graph_version()}/me"
    try:
        async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
            response = await client.get(url, params=params)
    except httpx.HTTPError as exc:
        logger.warning(f"Facebook /me: network error ({type(exc).__name__})")
        return None
    if response.status_code != 200:
        logger.warning(f"Facebook /me refused: HTTP {response.status_code}")
        return None
    data = response.json() or {}
    return data if data.get("id") else None


async def _unique_username(session: AsyncSession, email: str) -> str:
    base = (email.split("@")[0] or "user").lower()[:40]
    username, counter = base, 1
    while await get_user_by_username(session, username):
        username = f"{base}{counter}"
        counter += 1
    return username


def _email_allowed_in_private_mode(email: str) -> bool:
    admin_email = (_core_config.ADMIN_CONFIG.get("ADMIN_EMAIL") or "").lower().strip()
    return email == admin_email or email in _core_config.private_mode_allowed_emails()


async def login_or_register_facebook_user(
    session: AsyncSession,
    facebook_user: dict,
) -> tuple[User | None, str, str | None]:
    """Connecte ou crée le compte lié à ce profil Facebook.

    Retourne (user, issue, session_token). Si `user` est None, `issue` est le
    code d'erreur affiché par la page de connexion : facebook_email_required,
    account_exists, private_mode, disposable_email, userinfo_failed, auth_failed.
    """
    from .dependencies import is_private_mode_allowed  # import local : évite un cycle

    facebook_id = str(facebook_user.get("id") or "").strip()
    email = str(facebook_user.get("email") or "").lower().strip()
    private_mode = _core_config.is_private_mode()

    if not facebook_id:
        return None, "userinfo_failed", None

    # 1. Compte déjà lié à ce profil Facebook
    result = await session.execute(select(User).where(User.facebook_id == facebook_id))
    user = result.scalar_one_or_none()
    if user is not None:
        if private_mode and not is_private_mode_allowed(user):
            return None, "private_mode", None
        session_token = await create_user_session(session, user.id)
        return user, "ok", session_token

    # 2. Sans e-mail (refusé à Facebook ou compte par téléphone) : pas de compte
    if not email or "@" not in email:
        return None, "facebook_email_required", None

    # 3. Adresse (ou même boîte) déjà utilisée : pas de fusion automatique
    result = await session.execute(select(User.id).where(User.email == email))
    if result.first() is not None or await find_accounts_sharing_inbox(session, email):
        return None, "account_exists", None

    # 4. Mode privé : on n'enregistre rien pour quelqu'un qui ne pourra pas entrer
    if private_mode and not _email_allowed_in_private_mode(email):
        return None, "private_mode", None

    # 5. Adresses jetables refusées, comme à l'inscription
    if is_disposable_email(email):
        return None, "disposable_email", None

    user = User(
        username=await _unique_username(session, email),
        email=email,
        password_hash=hash_password(secrets.token_urlsafe(24)),
        email_verified=True,
        facebook_id=facebook_id,
        plan="free",
        credits=get_limits("free")["monthly_credits"],
    )
    session.add(user)
    try:
        await session.commit()
    except IntegrityError:
        # Double clic / double callback : le même profil vient d'être créé.
        await session.rollback()
        logger.info("Facebook login: concurrent account creation, retry lookup")
        result = await session.execute(select(User).where(User.facebook_id == facebook_id))
        user = result.scalar_one_or_none()
        if user is None:
            return None, "auth_failed", None
    else:
        await session.refresh(user)

    session_token = await create_user_session(session, user.id)
    return user, "created", session_token
