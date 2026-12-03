"""
Tests Facebook Login (flow serveur) + state OAuth lié au navigateur (Google et Facebook).

Couvre :
- règles de compte de `login_or_register_facebook_user` (SQLite en mémoire) :
  création, reconnexion par facebook_id, pas de fusion par e-mail, alias Gmail,
  e-mail absent, mode privé, adresses jetables, jamais admin ;
- endpoints /api/auth/facebook/login et /callback (cookie de state, erreurs) ;
- /api/auth/google/login et /callback : le state doit venir du même navigateur.
"""

import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import parse_qs, urlparse

import pytest
import pytest_asyncio

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///test.db")
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-minimum-32-characters-long!")
os.environ.setdefault("MISTRAL_API_KEY", "test-key")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# Importé avant toute utilisation de db.database (cycle auth.service ↔ billing existant).
import auth.router

FB_CONFIG = {
    "ENABLED": True,
    "APP_ID": "1234567890",
    "APP_SECRET": "fb-app-secret",
    "REDIRECT_URI": "https://api.example.test/api/auth/facebook/callback",
    "GRAPH_VERSION": "v27.0",
}


# ═══════════════════════════════════════════════════════════════════════════════
# Fixtures
# ═══════════════════════════════════════════════════════════════════════════════


@pytest_asyncio.fixture
async def db_session():
    from db.database import Base

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with maker() as session:
        yield session
    await engine.dispose()


@pytest.fixture
def private_mode_off(monkeypatch):
    monkeypatch.setenv("PRIVATE_MODE", "false")


@pytest.fixture
def private_mode_on(monkeypatch):
    monkeypatch.setenv("PRIVATE_MODE", "true")
    monkeypatch.setenv("PRIVATE_MODE_ALLOWED_EMAILS", "founder@example.com")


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


def _fb_profile(fb_id: str = "fb_123", email: str = "new.person@example.com", name: str = "New Person") -> dict:
    return {"id": fb_id, "email": email, "name": name}


# ═══════════════════════════════════════════════════════════════════════════════
# Règles de compte
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.unit
@pytest.mark.asyncio
async def test_creates_account_with_facebook_id(db_session, private_mode_off):
    from auth.facebook import login_or_register_facebook_user

    user, issue, session_token = await login_or_register_facebook_user(db_session, _fb_profile())

    assert issue == "created"
    assert session_token
    assert user.facebook_id == "fb_123"
    assert user.email == "new.person@example.com"
    assert user.email_verified is True
    assert user.plan == "free"
    assert user.is_admin is False


@pytest.mark.unit
@pytest.mark.asyncio
async def test_returning_user_found_by_facebook_id(db_session, private_mode_off):
    from auth.facebook import login_or_register_facebook_user
    from db.database import User

    first, _, _ = await login_or_register_facebook_user(db_session, _fb_profile())
    # L'adresse a changé côté Facebook : le compte se retrouve quand même par l'id.
    again, issue, session_token = await login_or_register_facebook_user(
        db_session, _fb_profile(email="changed@example.com")
    )

    assert issue == "ok"
    assert session_token
    assert again.id == first.id
    count = len((await db_session.execute(select(User))).scalars().all())
    assert count == 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_never_merges_into_existing_account_by_email(db_session, private_mode_off):
    from auth.facebook import login_or_register_facebook_user
    from db.database import User

    existing = User(username="victim", email="victim@example.com", password_hash="x", email_verified=True)
    db_session.add(existing)
    await db_session.commit()

    user, issue, session_token = await login_or_register_facebook_user(
        db_session, _fb_profile(fb_id="attacker_fb", email="victim@example.com")
    )

    assert user is None and session_token is None
    assert issue == "account_exists"
    await db_session.refresh(existing)
    assert existing.facebook_id is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_gmail_alias_of_existing_inbox_is_refused(db_session, private_mode_off):
    from auth.facebook import login_or_register_facebook_user
    from db.database import User

    db_session.add(User(username="jdoe", email="john.doe@gmail.com", password_hash="x"))
    await db_session.commit()

    user, issue, _ = await login_or_register_facebook_user(
        db_session, _fb_profile(fb_id="fb_alias", email="johndoe+promo@gmail.com")
    )

    assert user is None
    assert issue == "account_exists"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_missing_email_is_refused(db_session, private_mode_off):
    from auth.facebook import login_or_register_facebook_user

    user, issue, _ = await login_or_register_facebook_user(db_session, {"id": "fb_no_mail", "name": "No Mail"})

    assert user is None
    assert issue == "facebook_email_required"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_missing_facebook_id_is_refused(db_session, private_mode_off):
    from auth.facebook import login_or_register_facebook_user

    user, issue, _ = await login_or_register_facebook_user(db_session, {"email": "x@example.com"})

    assert user is None
    assert issue == "userinfo_failed"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_private_mode_creates_nothing_for_unknown_email(db_session, private_mode_on):
    from auth.facebook import login_or_register_facebook_user
    from db.database import User

    user, issue, _ = await login_or_register_facebook_user(db_session, _fb_profile(email="stranger@example.com"))

    assert user is None
    assert issue == "private_mode"
    assert (await db_session.execute(select(User))).scalars().all() == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_private_mode_never_creates_even_for_allowlisted_email(db_session, private_mode_on):
    """L'e-mail renvoyé par Facebook ne doit pas suffire à ouvrir l'accès réservé."""
    from auth.facebook import login_or_register_facebook_user
    from db.database import User

    user, issue, _ = await login_or_register_facebook_user(db_session, _fb_profile(email="founder@example.com"))

    assert user is None
    assert issue == "private_mode"
    assert (await db_session.execute(select(User))).scalars().all() == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_private_mode_lets_linked_allowed_user_in(db_session, private_mode_off, monkeypatch):
    from auth.facebook import login_or_register_facebook_user

    created, _, _ = await login_or_register_facebook_user(db_session, _fb_profile(email="founder@example.com"))
    monkeypatch.setenv("PRIVATE_MODE", "true")
    monkeypatch.setenv("PRIVATE_MODE_ALLOWED_EMAILS", "founder@example.com")

    user, issue, session_token = await login_or_register_facebook_user(
        db_session, _fb_profile(email="founder@example.com")
    )

    assert issue == "ok"
    assert session_token
    assert user.id == created.id


@pytest.mark.unit
@pytest.mark.asyncio
async def test_private_mode_blocks_linked_but_not_allowed_user(db_session, private_mode_off, monkeypatch):
    from auth.facebook import login_or_register_facebook_user

    await login_or_register_facebook_user(db_session, _fb_profile(email="regular@example.com"))
    monkeypatch.setenv("PRIVATE_MODE", "true")

    user, issue, _ = await login_or_register_facebook_user(db_session, _fb_profile(email="regular@example.com"))

    assert user is None
    assert issue == "private_mode"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_disposable_email_is_refused(db_session, private_mode_off):
    from auth.facebook import login_or_register_facebook_user

    with patch("auth.facebook.is_disposable_email", return_value=True):
        user, issue, _ = await login_or_register_facebook_user(db_session, _fb_profile(email="temp@mailinator.com"))

    assert user is None
    assert issue == "disposable_email"


# ═══════════════════════════════════════════════════════════════════════════════
# Appels Graph API
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.unit
def test_auth_url_and_appsecret_proof():
    import hashlib
    import hmac

    from auth.facebook import appsecret_proof, facebook_auth_url
    from core.config import FACEBOOK_OAUTH_CONFIG

    with patch.dict(FACEBOOK_OAUTH_CONFIG, FB_CONFIG):
        url = urlparse(facebook_auth_url("state-xyz"))
        query = parse_qs(url.query)
        proof = appsecret_proof("user-token")

    assert url.netloc == "www.facebook.com"
    assert url.path == "/v27.0/dialog/oauth"
    assert query["client_id"] == ["1234567890"]
    assert query["redirect_uri"] == [FB_CONFIG["REDIRECT_URI"]]
    assert query["state"] == ["state-xyz"]
    assert query["response_type"] == ["code"]
    assert query["scope"] == ["public_profile,email"]
    assert proof == hmac.new(b"fb-app-secret", b"user-token", hashlib.sha256).hexdigest()


# ═══════════════════════════════════════════════════════════════════════════════
# Endpoints Facebook
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.unit
def test_facebook_login_disabled_redirects_to_login(client):
    from core.config import FACEBOOK_OAUTH_CONFIG

    with patch.dict(FACEBOOK_OAUTH_CONFIG, {**FB_CONFIG, "ENABLED": False}):
        response = client.get("/api/auth/facebook/login?redirect=true")

    assert response.status_code in (302, 307)
    assert response.headers["location"].endswith("/login?error=oauth_disabled")


@pytest.mark.unit
def test_facebook_login_sets_state_cookie_matching_url(client):
    from core.config import FACEBOOK_OAUTH_CONFIG

    with patch.dict(FACEBOOK_OAUTH_CONFIG, FB_CONFIG):
        response = client.get("/api/auth/facebook/login?redirect=true")

    assert response.status_code == 302
    state_in_url = parse_qs(urlparse(response.headers["location"]).query)["state"][0]
    set_cookie = response.headers["set-cookie"]
    assert f"ds_oauth_state_facebook={state_in_url}" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "Path=/api/auth" in set_cookie
    assert "samesite=lax" in set_cookie.lower()


@pytest.mark.unit
def test_facebook_callback_rejects_missing_state_cookie(client):
    from core.config import FACEBOOK_OAUTH_CONFIG

    with (
        patch.dict(FACEBOOK_OAUTH_CONFIG, FB_CONFIG),
        patch("auth.router.exchange_facebook_code", new_callable=AsyncMock) as exchange,
    ):
        response = client.get("/api/auth/facebook/callback?code=abc&state=forged")

    assert response.headers["location"].endswith("/login?error=invalid_state")
    exchange.assert_not_awaited()


@pytest.mark.unit
def test_facebook_callback_user_cancelled(client):
    from core.config import FACEBOOK_OAUTH_CONFIG

    with patch.dict(FACEBOOK_OAUTH_CONFIG, FB_CONFIG):
        response = client.get("/api/auth/facebook/callback?error=access_denied&error_reason=user_denied&state=s")

    assert response.headers["location"].endswith("/login?error=access_denied")


@pytest.mark.unit
def test_facebook_callback_success_sets_tokens_and_clears_cookie(client):
    from core.config import FACEBOOK_OAUTH_CONFIG

    user = MagicMock(id=7, is_admin=False)
    with patch.dict(FACEBOOK_OAUTH_CONFIG, FB_CONFIG):
        start = client.get("/api/auth/facebook/login?redirect=true")
        state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
        with (
            patch("auth.router.exchange_facebook_code", new_callable=AsyncMock, return_value="fb-token"),
            patch("auth.router.get_facebook_user", new_callable=AsyncMock, return_value=_fb_profile()),
            patch(
                "auth.router.login_or_register_facebook_user",
                new_callable=AsyncMock,
                return_value=(user, "created", "sess_1"),
            ),
            patch("auth.router.create_access_token", return_value="acc"),
            patch("auth.router.create_refresh_token", return_value="ref"),
        ):
            response = client.get(f"/api/auth/facebook/callback?code=abc&state={state}")

    assert response.status_code == 302
    assert response.headers["location"].endswith("/auth/callback?access_token=acc&refresh_token=ref")
    assert 'ds_oauth_state_facebook=""' in response.headers["set-cookie"]


@pytest.mark.unit
def test_facebook_callback_account_exists_is_reported(client):
    from core.config import FACEBOOK_OAUTH_CONFIG

    with patch.dict(FACEBOOK_OAUTH_CONFIG, FB_CONFIG):
        start = client.get("/api/auth/facebook/login?redirect=true")
        state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
        with (
            patch("auth.router.exchange_facebook_code", new_callable=AsyncMock, return_value="fb-token"),
            patch("auth.router.get_facebook_user", new_callable=AsyncMock, return_value=_fb_profile()),
            patch(
                "auth.router.login_or_register_facebook_user",
                new_callable=AsyncMock,
                return_value=(None, "account_exists", None),
            ),
        ):
            response = client.get(f"/api/auth/facebook/callback?code=abc&state={state}")

    assert response.headers["location"].endswith("/login?error=account_exists")


# ═══════════════════════════════════════════════════════════════════════════════
# Google : state lié au navigateur
# ═══════════════════════════════════════════════════════════════════════════════

GOOGLE_CONFIG = {
    "ENABLED": True,
    "CLIENT_ID": "web-client.apps.googleusercontent.com",
    "CLIENT_SECRET": "google-secret",
    "REDIRECT_URI": "https://api.example.test/api/auth/google/callback",
}


@pytest.mark.unit
def test_google_login_state_cookie_matches_url(client):
    from core.config import GOOGLE_OAUTH_CONFIG

    with patch.dict(GOOGLE_OAUTH_CONFIG, GOOGLE_CONFIG):
        response = client.get("/api/auth/google/login?redirect=true")

    assert response.status_code == 302
    state_in_url = parse_qs(urlparse(response.headers["location"]).query)["state"][0]
    assert f"ds_oauth_state_google={state_in_url}" in response.headers["set-cookie"]


@pytest.mark.unit
def test_google_login_json_mode_still_answers_200(client):
    """L'extension et l'app mobile testent la disponibilité de Google avec ce GET."""
    from core.config import GOOGLE_OAUTH_CONFIG

    with patch.dict(GOOGLE_OAUTH_CONFIG, GOOGLE_CONFIG):
        response = client.get("/api/auth/google/login")

    assert response.status_code == 200
    assert response.json()["auth_url"].startswith("https://accounts.google.com/")


@pytest.mark.unit
def test_google_callback_rejects_foreign_state(client):
    from core.config import GOOGLE_OAUTH_CONFIG

    with (
        patch.dict(GOOGLE_OAUTH_CONFIG, GOOGLE_CONFIG),
        patch("auth.router.exchange_google_code", new_callable=AsyncMock) as exchange,
    ):
        client.get("/api/auth/google/login?redirect=true")  # cookie d'un autre state
        response = client.get("/api/auth/google/callback?code=attacker-code&state=attacker-state")

    assert response.headers["location"].endswith("/login?error=invalid_state")
    exchange.assert_not_awaited()


@pytest.mark.unit
def test_google_callback_accepts_own_state(client):
    from core.config import GOOGLE_OAUTH_CONFIG

    user = MagicMock(id=3, is_admin=True)
    with patch.dict(GOOGLE_OAUTH_CONFIG, GOOGLE_CONFIG):
        start = client.get("/api/auth/google/login?redirect=true")
        state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
        with (
            patch("auth.router.exchange_google_code", new_callable=AsyncMock, return_value={"access_token": "g"}),
            patch(
                "auth.router.get_google_user_info",
                new_callable=AsyncMock,
                return_value={"id": "g1", "email": "founder@example.com"},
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
            response = client.get(f"/api/auth/google/callback?code=good&state={state}")

    assert response.headers["location"].endswith("/auth/callback?access_token=acc&refresh_token=ref")


@pytest.mark.unit
def test_google_callback_does_not_echo_provider_error(client):
    from core.config import GOOGLE_OAUTH_CONFIG

    with patch.dict(GOOGLE_OAUTH_CONFIG, GOOGLE_CONFIG):
        response = client.get("/api/auth/google/callback?error=x%26access_token%3Devil")

    assert response.headers["location"].endswith("/login?error=auth_failed")


@pytest.mark.unit
def test_google_post_callback_requires_state_cookie(client):
    from core.config import GOOGLE_OAUTH_CONFIG

    with (
        patch.dict(GOOGLE_OAUTH_CONFIG, GOOGLE_CONFIG),
        patch("auth.router.exchange_google_code", new_callable=AsyncMock) as exchange,
    ):
        response = client.post("/api/auth/google/callback", json={"code": "attacker-code", "state": "x"})

    assert response.status_code == 400
    exchange.assert_not_awaited()
