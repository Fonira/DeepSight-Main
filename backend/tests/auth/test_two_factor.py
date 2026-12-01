"""
Double authentification (TOTP) — auth/two_factor.py + auth/two_factor_router.py.

Couvre :
- TOTP conforme aux vecteurs de la RFC 6238, fenêtre ±1 pas, anti-rejeu ;
- secret chiffré lié à JWT_SECRET_KEY, jeton d'activation lié au compte ;
- codes de secours à usage unique, mfa_token qui ne vaut pas jeton d'accès ;
- parcours HTTP complet (SQLite sur disque) : activation, rotation de session,
  connexion en deux temps, code de secours, blocage après 5 codes faux,
  désactivation, secours ADMIN_2FA_RESET ;
- Sign in with Apple : l'e-mail envoyé par le client ne rattache plus de compte.
"""

import base64
import os
import sys
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///test.db")
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-minimum-32-characters-long!")
os.environ.setdefault("MISTRAL_API_KEY", "test-key")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

# Importé avant toute utilisation de db.database (cycle auth.service ↔ billing existant).
from auth.router import router as auth_api_router  # noqa: E402

import core.config as core_config  # noqa: E402
from auth import login_throttle, two_factor  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine  # noqa: E402

RFC_SECRET = base64.b32encode(b"12345678901234567890").decode("ascii")


# ═══════════════════════════════════════════════════════════════════════════════
# TOTP et primitives
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.parametrize(
    "unix_time, expected",
    [
        (59, "94287082"),
        (1111111109, "07081804"),
        (1111111111, "14050471"),
        (1234567890, "89005924"),
        (2000000000, "69279037"),
        (20000000000, "65353130"),
    ],
)
def test_hotp_matches_rfc6238_sha1_vectors(unix_time, expected):
    assert two_factor.hotp(RFC_SECRET, unix_time // 30, digits=8) == expected


def test_match_totp_accepts_one_step_of_drift_and_refuses_replay():
    now = 1_800_000_000.0
    step = two_factor.time_step(now)
    code = two_factor.hotp(RFC_SECRET, step)

    assert two_factor.match_totp(RFC_SECRET, code, now=now) == step
    assert two_factor.match_totp(RFC_SECRET, f"{code[:3]} {code[3:]}", now=now) == step
    assert two_factor.match_totp(RFC_SECRET, two_factor.hotp(RFC_SECRET, step - 1), now=now) == step - 1
    assert two_factor.match_totp(RFC_SECRET, two_factor.hotp(RFC_SECRET, step + 1), now=now) == step + 1
    assert two_factor.match_totp(RFC_SECRET, two_factor.hotp(RFC_SECRET, step - 2), now=now) is None
    # Rejeu : un pas déjà accepté (ou plus ancien) est refusé
    assert two_factor.match_totp(RFC_SECRET, code, now=now, last_step=step) is None
    assert two_factor.match_totp(RFC_SECRET, "12a456", now=now) is None
    assert two_factor.match_totp(RFC_SECRET, "", now=now) is None


def test_provisioning_uri_for_authenticator_apps():
    uri = two_factor.provisioning_uri("ABCDEF", "boss@example.com")
    assert uri.startswith("otpauth://totp/DeepSight%3Aboss%40example.com?")
    assert "secret=ABCDEF" in uri and "issuer=DeepSight" in uri and "digits=6" in uri


def test_secret_is_encrypted_and_bound_to_the_jwt_key(monkeypatch):
    encrypted = two_factor.encrypt_secret("JBSWY3DPEHPK3PXP")
    assert "JBSWY3DPEHPK3PXP" not in encrypted
    assert two_factor.decrypt_secret(encrypted) == "JBSWY3DPEHPK3PXP"

    monkeypatch.setitem(core_config.JWT_CONFIG, "SECRET_KEY", "another-jwt-secret-key-of-32-chars-min!!")
    assert two_factor.decrypt_secret(encrypted) is None


def test_setup_token_is_bound_to_the_account():
    token = two_factor.create_setup_token(7, "SECRETSECRET")
    assert two_factor.read_setup_token(token, 7) == "SECRETSECRET"
    assert two_factor.read_setup_token(token, 8) is None
    assert two_factor.read_setup_token(token[:-4] + "AAAA", 7) is None
    assert two_factor.read_setup_token("not-a-token", 7) is None


def test_recovery_codes_are_hashed_and_single_use():
    codes = two_factor.generate_recovery_codes()
    assert len(codes) == 8 and len(set(codes)) == 8

    stored = two_factor.hash_recovery_codes(codes)
    assert all(code not in stored for code in codes)
    assert two_factor.recovery_codes_remaining(stored) == 8

    remaining = two_factor.consume_recovery_code(stored, codes[0].upper().replace("-", " "))
    assert remaining is not None
    assert two_factor.recovery_codes_remaining(remaining) == 7
    assert two_factor.consume_recovery_code(remaining, codes[0]) is None
    assert two_factor.consume_recovery_code(stored, "aaaaa-aaaaa") is None


def test_mfa_token_is_not_an_access_token():
    from auth.service import create_access_token, verify_token

    mfa_token = two_factor.create_mfa_token(5)
    assert two_factor.read_mfa_token(mfa_token) == 5
    assert verify_token(mfa_token, token_type="access") is None
    assert two_factor.read_mfa_token(create_access_token(5, False, "session")) is None
    assert two_factor.read_mfa_token("garbage") is None


def test_is_enabled_requires_flag_and_secret():
    class Account:
        totp_enabled = True
        totp_secret_enc = "encrypted"

    assert two_factor.is_enabled(Account())
    Account.totp_secret_enc = None
    assert not two_factor.is_enabled(Account())


# ═══════════════════════════════════════════════════════════════════════════════
# Parcours HTTP complet
# ═══════════════════════════════════════════════════════════════════════════════


@pytest_asyncio.fixture
async def stack(tmp_path, monkeypatch):
    """App minimale : routes auth + 2FA + verrou du mode privé, SQLite sur disque."""
    import db.database as dbm
    from auth.two_factor_router import router as two_factor_router
    from db.database import Base, User, get_session, hash_password
    from middleware.private_mode import PrivateModeGateMiddleware

    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'auth.db').as_posix()}")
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
                    plan="expert",
                ),
                User(
                    username="rando",
                    email="rando@example.com",
                    password_hash=hash_password("Rando-Password-1"),
                    email_verified=True,
                ),
            ]
        )
        await session.commit()

    app = FastAPI()
    app.add_middleware(PrivateModeGateMiddleware)
    app.include_router(auth_api_router, prefix="/api/auth")
    app.include_router(two_factor_router, prefix="/api/auth/2fa")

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


async def _login(client, email="founder@example.com", password="Founder-Password-1"):
    return await client.post("/api/auth/login", json={"email": email, "password": password})


async def _account(maker, email="founder@example.com"):
    from db.database import User

    async with maker() as session:
        return (await session.execute(select(User).where(User.email == email))).scalar_one()


async def _enable_two_factor(client, access_token):
    headers = {"Authorization": f"Bearer {access_token}"}
    setup = await client.post("/api/auth/2fa/setup", headers=headers)
    assert setup.status_code == 200, setup.text
    secret = setup.json()["secret"]
    code = two_factor.hotp(secret, two_factor.time_step())
    enable = await client.post(
        "/api/auth/2fa/enable",
        headers=headers,
        json={"setup_token": setup.json()["setup_token"], "code": code},
    )
    assert enable.status_code == 200, enable.text
    return secret, enable.json()


@pytest.mark.asyncio
async def test_full_two_factor_lifecycle(stack):
    client, maker = stack

    first = await _login(client)
    assert first.status_code == 200, first.text
    old_access = first.json()["access_token"]
    old_refresh = first.json()["refresh_token"]

    secret, enabled = await _enable_two_factor(client, old_access)
    assert enabled["enabled"] is True and len(enabled["recovery_codes"]) == 8
    account = await _account(maker)
    assert account.totp_enabled is True
    assert secret not in (account.totp_secret_enc or "")

    # Les jetons émis avant l'activation sont fermés, les nouveaux marchent
    stale = await client.get("/api/auth/2fa/status", headers={"Authorization": f"Bearer {old_access}"})
    assert stale.status_code == 401
    refreshed = await client.post("/api/auth/refresh", json={"refresh_token": old_refresh})
    assert refreshed.status_code == 401
    fresh = await client.get("/api/auth/2fa/status", headers={"Authorization": f"Bearer {enabled['access_token']}"})
    assert fresh.json() == {"enabled": True, "recovery_codes_remaining": 8}

    # Mot de passe seul : plus de jetons, un défi 2FA
    challenge = await _login(client)
    assert challenge.status_code == 403
    detail = challenge.json()["detail"]
    assert detail["code"] == "mfa_required" and "access_token" not in challenge.json()
    mfa_token = detail["mfa_token"]

    wrong = await client.post("/api/auth/2fa/verify", json={"mfa_token": mfa_token, "code": "000000"})
    assert wrong.status_code == 400 and wrong.json()["detail"]["code"] == "2fa_invalid_code"

    # Le code de l'activation ne peut pas resservir (anti-rejeu) : pas suivant
    next_code = two_factor.hotp(secret, two_factor.time_step() + 1)
    verified = await client.post("/api/auth/2fa/verify", json={"mfa_token": mfa_token, "code": next_code})
    assert verified.status_code == 200, verified.text
    tokens = verified.json()
    me = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert me.status_code == 200 and me.json()["email"] == "founder@example.com"
    replay = await client.post("/api/auth/2fa/verify", json={"mfa_token": mfa_token, "code": next_code})
    assert replay.status_code == 400

    # Code de secours : une seule fois
    recovery = enabled["recovery_codes"][0]
    mfa_token = (await _login(client)).json()["detail"]["mfa_token"]
    by_recovery = await client.post("/api/auth/2fa/verify", json={"mfa_token": mfa_token, "code": recovery})
    assert by_recovery.status_code == 200
    again = await client.post("/api/auth/2fa/verify", json={"mfa_token": mfa_token, "code": recovery})
    assert again.status_code == 400

    # Désactivation avec un code de secours, puis connexion directe
    headers = {"Authorization": f"Bearer {by_recovery.json()['access_token']}"}
    disabled = await client.post("/api/auth/2fa/disable", headers=headers, json={"code": enabled["recovery_codes"][1]})
    assert disabled.status_code == 200 and disabled.json()["enabled"] is False
    assert (await _login(client)).status_code == 200


@pytest.mark.asyncio
async def test_mobile_oauth_exchange_asks_for_the_second_factor(stack):
    """Google/Facebook dans l'app : le code de connexion ne donne pas de jetons
    à un compte avec 2FA, mais le défi mfa_required."""
    from auth.mobile_oauth import create_login_code, pkce_challenge_from_verifier

    client, maker = stack
    access = (await _login(client)).json()["access_token"]
    secret, _enabled = await _enable_two_factor(client, access)
    account = await _account(maker)

    verifier = "v" * 64
    login_code = create_login_code(
        user_id=account.id,
        session_token=account.session_token,
        code_challenge=pkce_challenge_from_verifier(verifier),
        provider="google",
    )
    response = await client.post("/api/auth/oauth/exchange", json={"login_code": login_code, "code_verifier": verifier})
    assert response.status_code == 403
    detail = response.json()["detail"]
    assert detail["code"] == "mfa_required"

    verified = await client.post(
        "/api/auth/2fa/verify",
        json={"mfa_token": detail["mfa_token"], "code": two_factor.hotp(secret, two_factor.time_step() + 1)},
    )
    assert verified.status_code == 200


@pytest.mark.asyncio
async def test_web_oauth_return_goes_to_the_code_step(stack):
    """Retour Google/Facebook sur le site d'un compte avec 2FA : /login?mfa_token=…, sans jeton."""
    from auth.router import _oauth_success

    client, maker = stack
    access = (await _login(client)).json()["access_token"]
    await _enable_two_factor(client, access)
    account = await _account(maker)

    response = _oauth_success(account, account.session_token, "google", None)
    location = response.headers["location"]
    assert "/login?mfa_token=" in location
    assert "access_token" not in location and "refresh_token" not in location


@pytest.mark.asyncio
async def test_two_factor_verification_locks_after_five_wrong_codes(stack):
    client, _maker = stack
    access = (await _login(client)).json()["access_token"]
    secret, _enabled = await _enable_two_factor(client, access)
    mfa_token = (await _login(client)).json()["detail"]["mfa_token"]

    for _ in range(two_factor.MAX_VERIFY_FAILURES):
        response = await client.post("/api/auth/2fa/verify", json={"mfa_token": mfa_token, "code": "000000"})
        assert response.status_code == 400

    good_code = two_factor.hotp(secret, two_factor.time_step() + 1)
    locked = await client.post("/api/auth/2fa/verify", json={"mfa_token": mfa_token, "code": good_code})
    assert locked.status_code == 429
    assert locked.json()["detail"]["code"] == "2fa_locked"


@pytest.mark.asyncio
async def test_expired_or_forged_mfa_token_is_refused(stack):
    client, _maker = stack
    response = await client.post("/api/auth/2fa/verify", json={"mfa_token": "x" * 40, "code": "123456"})
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "mfa_expired"


@pytest.mark.asyncio
async def test_enable_rejects_wrong_first_code_and_foreign_setup_token(stack):
    client, _maker = stack
    access = (await _login(client)).json()["access_token"]
    headers = {"Authorization": f"Bearer {access}"}
    setup = (await client.post("/api/auth/2fa/setup", headers=headers)).json()

    wrong = await client.post(
        "/api/auth/2fa/enable", headers=headers, json={"setup_token": setup["setup_token"], "code": "000000"}
    )
    assert wrong.status_code == 400

    foreign = two_factor.create_setup_token(999, setup["secret"])
    code = two_factor.hotp(setup["secret"], two_factor.time_step())
    refused = await client.post("/api/auth/2fa/enable", headers=headers, json={"setup_token": foreign, "code": code})
    assert refused.status_code == 400
    assert refused.json()["detail"]["code"] == "2fa_setup_expired"


@pytest.mark.asyncio
async def test_admin_2fa_reset_break_glass(stack, monkeypatch):
    client, maker = stack
    access = (await _login(client)).json()["access_token"]
    await _enable_two_factor(client, access)

    monkeypatch.setenv("ADMIN_2FA_RESET", "true")
    assert await two_factor.reset_admin_two_factor_if_requested() == 1

    account = await _account(maker)
    assert account.totp_enabled is False and account.totp_secret_enc is None
    assert account.session_token is None
    assert (await _login(client)).status_code == 200


@pytest.mark.asyncio
async def test_admin_2fa_reset_does_nothing_without_the_variable(stack, monkeypatch):
    monkeypatch.delenv("ADMIN_2FA_RESET", raising=False)
    assert await two_factor.reset_admin_two_factor_if_requested() == 0


# ═══════════════════════════════════════════════════════════════════════════════
# Sign in with Apple : jamais l'e-mail fourni par le client
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_apple_ignores_client_supplied_email(monkeypatch):
    """Un id_token sans claim email + l'adresse de l'admin dans le corps ne doit
    pas retrouver (ni rattacher) le compte de l'admin."""
    from auth.router import apple_token_login
    from auth.schemas import AppleMobileTokenRequest

    monkeypatch.setenv("PRIVATE_MODE", "false")
    claims = {"iss": "https://appleid.apple.com", "sub": "attacker.sub.0001", "aud": "x"}
    login = AsyncMock(return_value=(False, None, "NOT_REGISTERED", None))

    with (
        patch("auth.router.APPLE_OAUTH_CONFIG", {"ENABLED": True}),
        patch("auth.router.verify_apple_id_token", new_callable=AsyncMock, return_value=claims),
        patch("auth.router.login_or_register_apple_user", login),
    ):
        request = AppleMobileTokenRequest(
            id_token="fake.apple.idtoken",
            client_platform="web",
            email="founder@example.com",
            auto_create=False,
        )
        with pytest.raises(Exception):
            await apple_token_login(request, AsyncMock())

    assert login.await_args.kwargs["email"] is None
