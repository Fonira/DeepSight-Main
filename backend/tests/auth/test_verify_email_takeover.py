"""
/api/auth/verify-email ne doit délivrer des jetons qu'avec le bon code.

Régression : pour un compte déjà vérifié, `verify_email` répondait « succès »
sans regarder le code, et l'endpoint renvoyait alors des jetons valides pour
ce compte. Connaître une adresse suffisait pour se connecter à sa place,
compte admin compris.
"""

import importlib
import os
import sys
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///test.db")
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-minimum-32-characters-long!")
os.environ.setdefault("MISTRAL_API_KEY", "test-key")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

# Importé avant toute utilisation de db.database (cycle auth.service ↔ billing existant).
auth_router = importlib.import_module("auth.router")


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


async def _add_user(session: AsyncSession, **fields):
    from db.database import User

    user = User(username=fields.pop("username", "someone"), password_hash="x", **fields)
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


def _request(email: str, code: str):
    from auth.schemas import VerifyEmailRequest

    return VerifyEmailRequest(email=email, code=code)


@pytest.fixture(autouse=True)
def _no_side_effects():
    with (
        patch.object(auth_router, "send_welcome_email", new_callable=AsyncMock),
        patch.object(auth_router, "track_event"),
        patch.object(auth_router, "create_access_token", return_value="access-jwt"),
        patch.object(auth_router, "create_refresh_token", return_value="refresh-jwt"),
    ):
        yield


@pytest.mark.unit
@pytest.mark.asyncio
async def test_verified_account_gets_no_tokens_with_any_code(db_session):
    await _add_user(db_session, username="admin", email="admin@example.com", email_verified=True, is_admin=True)

    with pytest.raises(HTTPException) as exc:
        await auth_router.verify_email_endpoint(_request("admin@example.com", "000000"), db_session)

    assert exc.value.status_code == 400


@pytest.mark.unit
@pytest.mark.asyncio
async def test_unverified_account_with_wrong_code_is_refused(db_session):
    await _add_user(
        db_session,
        email="new@example.com",
        email_verified=False,
        verification_code="123456",
        verification_expires=datetime.now() + timedelta(hours=1),
    )

    with pytest.raises(HTTPException) as exc:
        await auth_router.verify_email_endpoint(_request("new@example.com", "654321"), db_session)

    assert exc.value.status_code == 400


@pytest.mark.unit
@pytest.mark.asyncio
async def test_unverified_account_with_right_code_gets_tokens(db_session):
    from auth.service import verify_email

    await _add_user(
        db_session,
        email="new@example.com",
        email_verified=False,
        verification_code="123456",
        verification_expires=datetime.now() + timedelta(hours=1),
    )

    response = await auth_router.verify_email_endpoint(_request("new@example.com", "123456"), db_session)

    assert response.access_token
    assert response.refresh_token
    # Le code est consommé : le rejouer ne redonne pas de jetons.
    success, _ = await verify_email(db_session, "new@example.com", "123456")
    assert success is False


@pytest.mark.unit
@pytest.mark.asyncio
async def test_account_without_pending_code_is_refused(db_session):
    from auth.service import verify_email

    await _add_user(db_session, email="nocode@example.com", email_verified=False, verification_code=None)

    success, _ = await verify_email(db_session, "nocode@example.com", "")

    assert success is False
