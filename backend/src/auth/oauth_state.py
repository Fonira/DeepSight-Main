"""État OAuth lié au navigateur : protection contre la connexion forcée (login CSRF).

Sans ce contrôle, quelqu'un peut lancer une connexion Google ou Facebook avec
SON compte, garder le lien de retour (code + state) et le faire ouvrir à une
victime : la victime se retrouve connectée au compte de l'attaquant, qui voit
ensuite tout ce qu'elle y enregistre.

Le flux web passe entièrement par l'API (navigation de premier niveau) :

    /api/auth/{provider}/login → fournisseur → /api/auth/{provider}/callback

`/login` tire un `state` aléatoire, l'envoie au fournisseur ET le dépose dans
un cookie HttpOnly réservé à `/api/auth` (10 minutes). Le callback n'accepte
que le `state` identique au cookie de CE navigateur, puis efface le cookie.
SameSite=Lax : le cookie est bien renvoyé lors du retour du fournisseur (GET
de premier niveau), jamais par une requête provenant d'un autre site.
"""

from __future__ import annotations

import hmac
import secrets

from fastapi import Request, Response

from core.config import APP_URL

STATE_TTL_SECONDS = 600
_COOKIE_PATH = "/api/auth"


def _cookie_name(provider: str) -> str:
    return f"ds_oauth_state_{provider}"


def _secure_cookie() -> bool:
    # HTTPS en production ; http://localhost en développement.
    return APP_URL.startswith("https://")


def new_state() -> str:
    return secrets.token_urlsafe(32)


def attach_state_cookie(response: Response, provider: str, state: str) -> None:
    response.set_cookie(
        key=_cookie_name(provider),
        value=state,
        max_age=STATE_TTL_SECONDS,
        path=_COOKIE_PATH,
        secure=_secure_cookie(),
        httponly=True,
        samesite="lax",
    )


def clear_state_cookie(response: Response, provider: str) -> None:
    response.delete_cookie(
        key=_cookie_name(provider),
        path=_COOKIE_PATH,
        secure=_secure_cookie(),
        httponly=True,
        samesite="lax",
    )


def state_matches(request: Request, provider: str, state: str | None) -> bool:
    """Vrai si `state` est celui que CE navigateur a reçu au départ du flux."""
    expected = request.cookies.get(_cookie_name(provider))
    if not state or not expected:
        return False
    return hmac.compare_digest(state.encode(), expected.encode())
