"""
Connexion Google / Facebook / Apple depuis l'app mobile (2026-12-01).

Couvre :
- PKCE (RFC 7636) et code de connexion à usage unique (auth/mobile_oauth.py) ;
- départ du flux en mode mobile (challenge obligatoire, cookie dédié) ;
- retour vers deepsight://oauth-callback (code ou erreur), jamais de jeton dans l'URL ;
- une connexion web lancée après une connexion mobile abandonnée reste web ;
- POST /api/auth/oauth/exchange et GET /api/auth/providers ;
- Sign in with Apple : l'adresse envoyée par l'app est ignorée, mode privé ;
- suppression de compte des comptes Google / Apple / Facebook (mot SUPPRIMER).
"""

import os
import sys
import time
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import HTTPException

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///test.db")
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-minimum-32-characters-long!")
os.environ.setdefault("MISTRAL_API_KEY", "test-key")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

# Importé avant toute utilisation de db.database (cycle auth.service ↔ billing existant).
import auth.router  # noqa: E402,F401
from auth import mobile_oauth  # noqa: E402

# RFC 7636, annexe B (même paire vérifiée côté app : mobile/__tests__/services/oauth.test.ts)
VERIFIER = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
CHALLENGE = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"

GOOGLE_CONFIG = {
    "ENABLED": True,
    "CLIENT_ID": "web-client.apps.googleusercontent.com",
    "CLIENT_SECRET": "google-secret",
    "REDIRECT_URI": "https://api.example.test/api/auth/google/callback",
}
FB_CONFIG = {
    "ENABLED": True,
    "APP_ID": "1234567890",
    "APP_SECRET": "fb-app-secret",
    "REDIRECT_URI": "https://api.example.test/api/auth/facebook/callback",
    "GRAPH_VERSION": "v27.0",
}


@pytest.fixture
def client():
    from auth.router import router
    from db.database import get_session

    app = FastAPI()
    app.include_router(router, prefix="/api/auth")

    async def _fake_session():
        yield MagicMock()

    app.dependency_overrides[get_session] = _fake_session
    return TestClient(app, follow_redirects=False)


@pytest.fixture(autouse=True)
def _no_redis():
    """Usage unique sur le repli en mémoire, vidé entre les tests."""
    mobile_oauth._LOCAL_CLAIMS.clear()
    with patch("core.security._get_redis_client", return_value=None):
        yield
    mobile_oauth._LOCAL_CLAIMS.clear()


def _user(user_id: int = 7, **overrides) -> SimpleNamespace:
    values = dict(
        id=user_id,
        username="mobileuser",
        email="mobile.user@example.com",
        email_verified=True,
        plan="free",
        credits=5,
        credits_monthly=5,
        is_admin=False,
        avatar_url=None,
        default_lang="fr",
        default_mode="standard",
        default_model="mistral-small-2603",
        total_videos=0,
        total_words=0,
        total_playlists=0,
        created_at=datetime(2026, 1, 1),
        preferences={},
        auth_providers=["google"],
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def _location(response) -> str:
    assert response.status_code in (302, 307), response.text
    return response.headers["location"]


def _query(url: str) -> dict:
    return {key: values[0] for key, values in parse_qs(urlparse(url).query).items()}


# ═══════════════════════════════════════════════════════════════════════════════
# PKCE et code de connexion
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.unit
def test_pkce_challenge_matches_rfc_7636_example():
    assert mobile_oauth.pkce_challenge_from_verifier(VERIFIER) == CHALLENGE
    assert mobile_oauth.is_valid_code_challenge(CHALLENGE)
    assert not mobile_oauth.is_valid_code_challenge("trop-court")
    assert not mobile_oauth.is_valid_code_challenge(None)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_login_code_is_single_use_and_bound_to_verifier():
    code = mobile_oauth.create_login_code(user_id=7, session_token="sess", code_challenge=CHALLENGE, provider="google")

    assert await mobile_oauth.consume_login_code(code, "x" * 43) is None  # autre verifier
    payload = await mobile_oauth.consume_login_code(code, VERIFIER)
    assert payload["sub"] == "7" and payload["ses"] == "sess"
    assert await mobile_oauth.consume_login_code(code, VERIFIER) is None  # déjà utilisé


@pytest.mark.unit
@pytest.mark.asyncio
async def test_expired_or_tampered_login_code_is_refused():
    import core.config as config
    import jwt

    expired = jwt.encode(
        {
            "type": "oauth_login_code",
            "aud": "deepsight:oauth_login_code",
            "sub": "7",
            "cc": CHALLENGE,
            "jti": "j1",
            "exp": int(time.time()) - 10,
        },
        config.JWT_CONFIG["SECRET_KEY"],
        algorithm=config.JWT_CONFIG.get("ALGORITHM", "HS256"),
    )
    assert await mobile_oauth.consume_login_code(expired, VERIFIER) is None
    assert await mobile_oauth.consume_login_code("pas.un.jwt", VERIFIER) is None


@pytest.mark.unit
def test_login_code_is_never_an_access_or_refresh_token():
    from auth.service import verify_token

    code = mobile_oauth.create_login_code(user_id=7, session_token="sess", code_challenge=CHALLENGE, provider="google")
    assert verify_token(code, "access") is None
    assert verify_token(code, "refresh") is None


# ═══════════════════════════════════════════════════════════════════════════════
# Départ du flux
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.unit
def test_mobile_start_requires_a_pkce_challenge(client):
    from core.config import GOOGLE_OAUTH_CONFIG

    with patch.dict(GOOGLE_OAUTH_CONFIG, GOOGLE_CONFIG):
        response = client.get("/api/auth/google/login?redirect=true&client=mobile")

    assert _location(response) == "deepsight://oauth-callback?error=invalid_request"


@pytest.mark.unit
def test_mobile_start_disabled_provider_returns_to_the_app(client):
    from core.config import FACEBOOK_OAUTH_CONFIG

    with patch.dict(FACEBOOK_OAUTH_CONFIG, {**FB_CONFIG, "ENABLED": False}):
        response = client.get(f"/api/auth/facebook/login?redirect=true&client=mobile&code_challenge={CHALLENGE}")

    assert _location(response) == "deepsight://oauth-callback?error=oauth_disabled"


@pytest.mark.unit
def test_mobile_start_sets_state_and_mobile_cookies(client):
    from core.config import GOOGLE_OAUTH_CONFIG

    with patch.dict(GOOGLE_OAUTH_CONFIG, GOOGLE_CONFIG):
        response = client.get(f"/api/auth/google/login?redirect=true&client=mobile&code_challenge={CHALLENGE}")

    assert _location(response).startswith("https://accounts.google.com/")
    cookies = response.headers.get_list("set-cookie")
    assert any(c.startswith("ds_oauth_state_google=") for c in cookies)
    mobile_cookie = next(c for c in cookies if c.startswith("ds_oauth_mobile_google="))
    assert f"ds_oauth_mobile_google={CHALLENGE}" in mobile_cookie
    assert "HttpOnly" in mobile_cookie and "Path=/api/auth" in mobile_cookie


# ═══════════════════════════════════════════════════════════════════════════════
# Retour vers l'app et échange
# ═══════════════════════════════════════════════════════════════════════════════


def _google_callback(client, state: str, user=None):
    user = user or _user()
    with (
        patch("auth.router.exchange_google_code", new_callable=AsyncMock, return_value={"access_token": "g"}),
        patch(
            "auth.router.get_google_user_info",
            new_callable=AsyncMock,
            return_value={"id": "g1", "email": user.email},
        ),
        patch(
            "auth.router.login_or_register_google_user",
            new_callable=AsyncMock,
            return_value=(True, user, "ok", "sess_g"),
        ),
        patch("auth.router.create_access_token", return_value="acc"),
        patch("auth.router.create_refresh_token", return_value="ref"),
        patch("auth.router.is_private_mode_allowed", return_value=True),
    ):
        return client.get(f"/api/auth/google/callback?code=good&state={state}")


@pytest.mark.unit
def test_mobile_google_flow_returns_a_login_code_then_tokens(client):
    from core.config import GOOGLE_OAUTH_CONFIG

    user = _user()
    with patch.dict(GOOGLE_OAUTH_CONFIG, GOOGLE_CONFIG):
        start = client.get(f"/api/auth/google/login?redirect=true&client=mobile&code_challenge={CHALLENGE}")
        state = _query(_location(start))["state"]
        callback = _google_callback(client, state, user)

    location = _location(callback)
    assert location.startswith("deepsight://oauth-callback?login_code=")
    assert "access_token" not in location and "refresh_token" not in location
    assert 'ds_oauth_mobile_google=""' in callback.headers["set-cookie"]
    login_code = _query(location)["login_code"]

    with (
        patch("auth.router.get_user_by_id", new_callable=AsyncMock, return_value=user),
        patch("auth.router.create_access_token", return_value="acc") as make_access,
        patch("auth.router.create_refresh_token", return_value="ref"),
    ):
        exchanged = client.post("/api/auth/oauth/exchange", json={"login_code": login_code, "code_verifier": VERIFIER})
        replayed = client.post("/api/auth/oauth/exchange", json={"login_code": login_code, "code_verifier": VERIFIER})

    assert exchanged.status_code == 200, exchanged.text
    body = exchanged.json()
    assert body["access_token"] == "acc" and body["refresh_token"] == "ref"
    assert body["user"]["auth_providers"] == ["google"]
    make_access.assert_called_once_with(7, False, "sess_g")
    assert replayed.status_code == 400
    assert replayed.json()["detail"]["code"] == "invalid_login_code"


@pytest.mark.unit
def test_exchange_refuses_a_wrong_verifier(client):
    code = mobile_oauth.create_login_code(
        user_id=7, session_token="sess", code_challenge=CHALLENGE, provider="facebook"
    )
    response = client.post("/api/auth/oauth/exchange", json={"login_code": code, "code_verifier": "a" * 43})
    assert response.status_code == 400


@pytest.mark.unit
def test_mobile_cancellation_returns_to_the_app(client):
    from core.config import GOOGLE_OAUTH_CONFIG

    with patch.dict(GOOGLE_OAUTH_CONFIG, GOOGLE_CONFIG):
        client.get(f"/api/auth/google/login?redirect=true&client=mobile&code_challenge={CHALLENGE}")
        response = client.get("/api/auth/google/callback?error=access_denied&state=s")

    assert _location(response) == "deepsight://oauth-callback?error=access_denied"


@pytest.mark.unit
def test_web_start_after_abandoned_mobile_start_stays_web(client):
    """Safari partage ses cookies avec l'app : une connexion web ultérieure ne doit
    pas finir dans l'app."""
    from core.config import GOOGLE_OAUTH_CONFIG

    with patch.dict(GOOGLE_OAUTH_CONFIG, GOOGLE_CONFIG):
        client.get(f"/api/auth/google/login?redirect=true&client=mobile&code_challenge={CHALLENGE}")
        web_start = client.get("/api/auth/google/login?redirect=true")
        state = _query(_location(web_start))["state"]
        callback = _google_callback(client, state)

    assert _location(callback).endswith("/auth/callback?access_token=acc&refresh_token=ref")


@pytest.mark.unit
def test_mobile_facebook_flow_returns_a_login_code(client):
    from core.config import FACEBOOK_OAUTH_CONFIG

    user = _user(auth_providers=["facebook"])
    with patch.dict(FACEBOOK_OAUTH_CONFIG, FB_CONFIG):
        start = client.get(f"/api/auth/facebook/login?redirect=true&client=mobile&code_challenge={CHALLENGE}")
        state = _query(_location(start))["state"]
        with (
            patch("auth.router.exchange_facebook_code", new_callable=AsyncMock, return_value="fb-token"),
            patch(
                "auth.router.get_facebook_user",
                new_callable=AsyncMock,
                return_value={"id": "fb1", "email": user.email},
            ),
            patch(
                "auth.router.login_or_register_facebook_user",
                new_callable=AsyncMock,
                return_value=(user, "created", "sess_fb"),
            ),
        ):
            callback = client.get(f"/api/auth/facebook/callback?code=abc&state={state}")

    assert _location(callback).startswith("deepsight://oauth-callback?login_code=")


@pytest.mark.unit
def test_mobile_facebook_account_exists_is_reported_to_the_app(client):
    from core.config import FACEBOOK_OAUTH_CONFIG

    with patch.dict(FACEBOOK_OAUTH_CONFIG, FB_CONFIG):
        start = client.get(f"/api/auth/facebook/login?redirect=true&client=mobile&code_challenge={CHALLENGE}")
        state = _query(_location(start))["state"]
        with (
            patch("auth.router.exchange_facebook_code", new_callable=AsyncMock, return_value="fb-token"),
            patch("auth.router.get_facebook_user", new_callable=AsyncMock, return_value={"id": "fb1"}),
            patch(
                "auth.router.login_or_register_facebook_user",
                new_callable=AsyncMock,
                return_value=(None, "account_exists", None),
            ),
        ):
            callback = client.get(f"/api/auth/facebook/callback?code=abc&state={state}")

    assert _location(callback) == "deepsight://oauth-callback?error=account_exists"


@pytest.mark.unit
def test_providers_reflect_the_server_configuration(client):
    from core.config import APPLE_OAUTH_CONFIG, FACEBOOK_OAUTH_CONFIG, GOOGLE_OAUTH_CONFIG

    with (
        patch.dict(GOOGLE_OAUTH_CONFIG, GOOGLE_CONFIG),
        patch.dict(FACEBOOK_OAUTH_CONFIG, {**FB_CONFIG, "ENABLED": False}),
        patch.dict(APPLE_OAUTH_CONFIG, {"ENABLED": True, "BUNDLE_ID": "com.deepsight.app"}),
    ):
        response = client.get("/api/auth/providers")

    assert response.json() == {"google": True, "facebook": False, "apple": True}


# ═══════════════════════════════════════════════════════════════════════════════
# Sign in with Apple
# ═══════════════════════════════════════════════════════════════════════════════


def _apple_request(email=None):
    from auth.schemas import AppleMobileTokenRequest

    return AppleMobileTokenRequest(id_token="header.payload.signature", email=email, client_platform="ios")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_apple_ignores_the_email_sent_by_the_app(monkeypatch):
    """Sans e-mail dans l'id_token, une adresse choisie par l'app ne doit jamais
    servir à retrouver un compte (sinon : connexion au compte d'un autre)."""
    from auth.router import apple_token_login
    from core.config import APPLE_OAUTH_CONFIG

    monkeypatch.setenv("PRIVATE_MODE", "false")
    claims = {"sub": "001234.attacker.0001", "iss": "https://appleid.apple.com"}
    with (
        patch.dict(APPLE_OAUTH_CONFIG, {"ENABLED": True, "BUNDLE_ID": "com.deepsight.app"}),
        patch("auth.router.verify_apple_id_token", new_callable=AsyncMock, return_value=claims),
        patch(
            "auth.router.login_or_register_apple_user",
            new_callable=AsyncMock,
            return_value=(True, _user(auth_providers=["apple"]), "ok", "sess_a"),
        ) as login,
        patch("auth.router.create_access_token", return_value="acc"),
        patch("auth.router.create_refresh_token", return_value="ref"),
    ):
        await apple_token_login(_apple_request(email="victim@example.com"), MagicMock())

    assert login.await_args.kwargs["email"] is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_apple_private_mode_creates_no_account(monkeypatch):
    from auth.router import apple_token_login
    from core.config import APPLE_OAUTH_CONFIG

    monkeypatch.setenv("PRIVATE_MODE", "true")
    monkeypatch.setenv("PRIVATE_MODE_ALLOWED_EMAILS", "founder@example.com")
    claims = {"sub": "001234.new.0001", "email": "someone@privaterelay.appleid.com"}
    # Aucun compte existant pour ce sub / cet e-mail
    session = AsyncMock()
    lookup = MagicMock()
    lookup.scalars.return_value.first.return_value = None
    session.execute.return_value = lookup
    with (
        patch.dict(APPLE_OAUTH_CONFIG, {"ENABLED": True, "BUNDLE_ID": "com.deepsight.app"}),
        patch("auth.router.verify_apple_id_token", new_callable=AsyncMock, return_value=claims),
        patch(
            "auth.router.login_or_register_apple_user",
            new_callable=AsyncMock,
            return_value=(False, None, "NOT_REGISTERED", None),
        ) as login,
        pytest.raises(HTTPException) as refused,
    ):
        await apple_token_login(_apple_request(), session)

    # Refus avant toute écriture : la création n'est même pas tentée
    login.assert_not_awaited()
    assert refused.value.status_code == 403


# ═══════════════════════════════════════════════════════════════════════════════
# Suppression de compte
# ═══════════════════════════════════════════════════════════════════════════════


def _account(**links) -> MagicMock:
    user = MagicMock()
    user.id = 9
    user.plan = "free"
    user.password_hash = "hash-of-a-random-password"
    user.google_id = links.get("google_id")
    user.apple_sub = links.get("apple_sub")
    user.facebook_id = links.get("facebook_id")
    return user


async def _delete(user, **body):
    from auth.router import delete_account
    from auth.schemas import DeleteAccountRequest

    session = MagicMock()
    session.scalars = AsyncMock(return_value=MagicMock(all=lambda: []))
    session.execute = AsyncMock()
    session.delete = AsyncMock()
    session.commit = AsyncMock()
    with (
        patch("auth.account_deletion.invalidate_user_session", new_callable=AsyncMock),
        patch("auth.account_deletion.log_audit", new_callable=AsyncMock) as audit,
    ):
        result = await delete_account(DeleteAccountRequest(**body), current_user=user, session=session)
    return result, session, audit


@pytest.mark.unit
@pytest.mark.asyncio
async def test_social_account_is_deleted_with_the_confirmation_word():
    user = _account(facebook_id="fb_1")
    result, session, audit = await _delete(user, confirmation=" supprimer ")

    assert result.success is True
    session.delete.assert_awaited_once_with(user)
    assert audit.await_args.kwargs["details"]["auth_method"] == "facebook"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_social_account_needs_the_confirmation_word():
    with pytest.raises(HTTPException) as refused:
        await _delete(_account(apple_sub="001234.abc"), confirmation="oui")
    assert refused.value.status_code == 400
    assert refused.value.detail["code"] == "confirmation_required"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_email_account_still_needs_its_password():
    with pytest.raises(HTTPException) as refused:
        await _delete(_account(), confirmation="SUPPRIMER")
    assert refused.value.status_code == 400
    assert refused.value.detail == "Mot de passe requis"
