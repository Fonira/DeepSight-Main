"""
Verrou du mode privé (middleware/private_mode.py) et trous de jetons fermés.

Couvre :
- liste des routes publiques (connexion, webhooks, santé, vitrine) ;
- refus par défaut : sans session, avec la session d'un compte non autorisé,
  avec un jeton invalide (401 pour que les applis rafraîchissent) ;
- jeton dans `?token=` (SSE) ; préflights CORS ; mode privé inactif ;
- /refresh, /forgot-password, /reset-password et la règle « pas d'écriture
  avant refus » des connexions sociales.
"""

import os
import sys
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///test.db")
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-minimum-32-characters-long!")
os.environ.setdefault("MISTRAL_API_KEY", "test-key")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

# Importé avant toute utilisation de db.database (cycle auth.service ↔ billing existant).
from auth.router import router as auth_api_router  # noqa: E402

from auth import login_throttle  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from middleware.private_mode import is_public  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine  # noqa: E402


@pytest.mark.parametrize(
    "method, path",
    [
        ("GET", "/health"),
        ("HEAD", "/health"),
        ("POST", "/api/auth/login"),
        ("POST", "/api/auth/refresh"),
        ("POST", "/api/auth/2fa/verify"),
        ("GET", "/api/auth/google/callback"),
        ("POST", "/api/auth/google/token"),
        ("GET", "/api/auth/facebook/callback"),
        ("POST", "/api/billing/webhook"),
        ("GET", "/api/thumbnails/thumbnails/abc/card.webp"),
        ("GET", "/api/exports/audio/0b8f9a3c"),
        ("GET", "/api/billing/plans"),
        ("GET", "/api/billing/plans/"),
        ("POST", "/api/contact"),
    ],
)
def test_public_routes(method, path):
    assert is_public(method, path)


@pytest.mark.parametrize(
    "method, path",
    [
        ("GET", "/api/trending"),
        ("GET", "/api/public/landing-stats"),
        ("GET", "/api/health/db"),
        ("GET", "/api/health/status"),
        ("GET", "/api/billing/webhook-test"),
        ("GET", "/api/aggregate/channels"),
        ("GET", "/api/share/abc"),
        ("GET", "/api/v1/public/summaries/s1"),
        ("POST", "/api/auth/register"),
        ("POST", "/api/auth/verify-email"),
        ("POST", "/api/auth/resend-verification"),
        ("POST", "/api/videos/analyze/guest"),
        ("POST", "/api/demo/chat"),
        ("GET", "/api/auth/login"),  # bonne route, mauvaise méthode
        ("POST", "/api/billing/plans"),
        ("GET", "/api/voice/tools/search-transcript"),
        # ElevenLabs n'est plus un sous-traitant : ses rappels restent fermés
        ("POST", "/api/voice/tools/search-transcript"),
        ("POST", "/api/voice/webhook"),
        ("GET", "/api/healthz"),
    ],
)
def test_everything_else_is_closed(method, path):
    assert not is_public(method, path)


@pytest_asyncio.fixture
async def gate(tmp_path, monkeypatch):
    import db.database as dbm
    from db.database import Base, User, get_session, hash_password
    from middleware.private_mode import PrivateModeGateMiddleware

    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'gate.db').as_posix()}")
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    monkeypatch.setattr(dbm, "async_session_maker", maker)
    monkeypatch.setattr("auth.dependencies.SECURITY_AVAILABLE", False)
    monkeypatch.setattr(login_throttle, "_redis_client", lambda: None)
    monkeypatch.setattr(login_throttle, "_local", {})
    monkeypatch.setenv("PRIVATE_MODE", "true")
    monkeypatch.setenv("PRIVATE_MODE_ALLOWED_EMAILS", "founder@example.com")

    async with maker() as session:
        session.add_all(
            [
                User(
                    username="founder",
                    email="founder@example.com",
                    password_hash=hash_password("Founder-Password-1"),
                    email_verified=True,
                    is_admin=True,
                    session_token="founder-session",
                ),
                User(
                    username="rando",
                    email="rando@example.com",
                    password_hash=hash_password("Rando-Password-1"),
                    email_verified=True,
                    session_token="rando-session",
                ),
            ]
        )
        await session.commit()

    app = FastAPI()
    app.add_middleware(PrivateModeGateMiddleware)
    app.include_router(auth_api_router, prefix="/api/auth")

    @app.get("/api/trending")
    async def trending():
        return {"videos": ["private"]}

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    async def override_session():
        async with maker() as session:
            yield session

    app.dependency_overrides[get_session] = override_session

    client = AsyncClient(transport=ASGITransport(app=app), base_url="https://api.test")
    try:
        yield client, maker
    finally:
        await client.aclose()
        await engine.dispose()


def _token(user_id: int, session_token: str) -> str:
    from auth.service import create_access_token

    return create_access_token(user_id, False, session_token)


async def _user_id(maker, email):
    from db.database import User

    async with maker() as session:
        return (await session.execute(select(User.id).where(User.email == email))).scalar_one()


@pytest.mark.asyncio
async def test_anonymous_requests_are_refused(gate):
    client, _maker = gate
    response = await client.get("/api/trending")
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "private_mode"
    assert (await client.get("/health")).status_code == 200


@pytest.mark.asyncio
async def test_founder_session_opens_everything(gate):
    client, maker = gate
    token = _token(await _user_id(maker, "founder@example.com"), "founder-session")
    response = await client.get("/api/trending", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    # Flux SSE : le jeton arrive en paramètre de requête
    assert (await client.get(f"/api/trending?token={token}")).status_code == 200


@pytest.mark.asyncio
async def test_other_accounts_are_refused_even_with_a_valid_session(gate):
    client, maker = gate
    token = _token(await _user_id(maker, "rando@example.com"), "rando-session")
    response = await client.get("/api/trending", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "private_mode"


@pytest.mark.asyncio
async def test_invalid_or_revoked_tokens_get_401(gate):
    client, maker = gate
    garbage = await client.get("/api/trending", headers={"Authorization": "Bearer not-a-jwt"})
    assert garbage.status_code == 401
    stale = _token(await _user_id(maker, "founder@example.com"), "old-session")
    revoked = await client.get("/api/trending", headers={"Authorization": f"Bearer {stale}"})
    assert revoked.status_code == 401
    assert revoked.json()["detail"]["code"] == "session_expired"


@pytest.mark.asyncio
async def test_cors_preflight_and_open_mode_pass_through(gate, monkeypatch):
    client, _maker = gate
    preflight = await client.options("/api/trending")
    assert preflight.status_code != 403  # pas de CORSMiddleware ici : 405 du routeur

    monkeypatch.setenv("PRIVATE_MODE", "false")
    assert (await client.get("/api/trending")).status_code == 200


@pytest.mark.asyncio
async def test_registration_routes_are_closed(gate):
    client, _maker = gate
    for path in ("/api/auth/register", "/api/auth/verify-email", "/api/auth/resend-verification"):
        response = await client.post(path, json={})
        assert response.status_code == 403, path
        assert response.json()["detail"]["code"] == "private_mode"


@pytest.mark.asyncio
async def test_refresh_refuses_other_accounts(gate):
    from auth.service import create_refresh_token

    client, maker = gate
    rando = create_refresh_token(await _user_id(maker, "rando@example.com"), "rando-session")
    refused = await client.post("/api/auth/refresh", json={"refresh_token": rando})
    assert refused.status_code == 403

    founder_id = await _user_id(maker, "founder@example.com")
    ok = await client.post(
        "/api/auth/refresh", json={"refresh_token": create_refresh_token(founder_id, "founder-session")}
    )
    assert ok.status_code == 200
    sessionless = await client.post("/api/auth/refresh", json={"refresh_token": create_refresh_token(founder_id, None)})
    assert sessionless.status_code == 401


@pytest.mark.asyncio
async def test_password_reset_is_reserved_to_allowed_accounts(gate):
    from db.database import User

    client, maker = gate
    with patch("auth.router.send_password_reset_email", new_callable=AsyncMock) as send:
        response = await client.post("/api/auth/forgot-password", json={"email": "rando@example.com"})
        assert response.status_code == 200
        send.assert_not_awaited()

        response = await client.post("/api/auth/forgot-password", json={"email": "founder@example.com"})
        assert response.status_code == 200
        send.assert_awaited_once()

    async with maker() as session:
        rando = (await session.execute(select(User).where(User.email == "rando@example.com"))).scalar_one()
        founder = (await session.execute(select(User).where(User.email == "founder@example.com"))).scalar_one()
        assert rando.reset_code is None
        code = founder.reset_code
        assert code

    refused = await client.post(
        "/api/auth/reset-password",
        json={"email": "rando@example.com", "code": "x" * 20, "new_password": "New-Password-123"},
    )
    assert refused.status_code == 400

    reset = await client.post(
        "/api/auth/reset-password",
        json={"email": "founder@example.com", "code": code, "new_password": "New-Password-123"},
    )
    assert reset.status_code == 200
    # Toutes les sessions d'avant la réinitialisation sont fermées
    old = _token(await _user_id(maker, "founder@example.com"), "founder-session")
    assert (await client.get("/api/trending", headers={"Authorization": f"Bearer {old}"})).status_code == 401


@pytest.mark.asyncio
async def test_social_sign_in_is_refused_before_any_write(gate):
    from auth.router import _private_mode_refuses_sign_in
    from db.database import User

    _client, maker = gate
    async with maker() as session:
        # Compte inexistant hors allowlist : refus (et donc aucune création)
        assert await _private_mode_refuses_sign_in(session, email="stranger@example.com")
        # Compte existant non autorisé : refus
        assert await _private_mode_refuses_sign_in(session, email="RANDO@example.com")
        # Compte existant autorisé, ou création pour l'allowlist : accepté
        assert not await _private_mode_refuses_sign_in(session, email="founder@example.com")
        # Sans e-mail ni compte connu : refus
        assert await _private_mode_refuses_sign_in(
            session, email=None, provider_column=User.google_id, provider_value="unknown"
        )


@pytest.mark.asyncio
async def test_social_sign_in_rules_are_off_outside_private_mode(gate, monkeypatch):
    from auth.router import _private_mode_refuses_sign_in

    _client, maker = gate
    monkeypatch.setenv("PRIVATE_MODE", "false")
    async with maker() as session:
        assert not await _private_mode_refuses_sign_in(session, email="stranger@example.com")


@pytest.mark.asyncio
async def test_access_endpoint_is_public(gate):
    client, _maker = gate
    response = await client.get("/api/auth/access")
    assert response.status_code == 200
    assert response.json() == {"private_mode": True, "registration_open": False}
