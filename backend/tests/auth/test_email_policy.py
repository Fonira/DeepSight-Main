"""Anti-abus e-mail : adresses jetables, alias d'une même boîte, essais.

Avant : une boîte Gmail suffisait pour créer des comptes à l'infini
(nom+1@gmail.com, n.om@gmail.com…), chacun avec 5 analyses, un essai vocal
de 3 min et un essai Pro/Expert de 7 jours sans carte.
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from auth.email_policy import (
    INBOX_ALREADY_USED_MESSAGE,
    DISPOSABLE_EMAIL_MESSAGE,
    canonical_email,
    find_accounts_sharing_inbox,
    is_disposable_email,
)
from db.database import Base, CreditTransaction, User, VoiceQuotaStreaming


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    Session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with Session() as session:
        yield session
    await engine.dispose()


async def _user(db, email: str, **fields) -> User:
    user = User(
        username=email.split("@")[0].replace(".", "_").replace("+", "_")[:40] + str(len(email)),
        email=email,
        password_hash="x",
        plan=fields.pop("plan", "free"),
        email_verified=True,
        **fields,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


# ─── Règles pures ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("email", "canonical"),
    [
        ("John.Doe@Gmail.com", "johndoe@gmail.com"),
        ("j.o.h.n.doe+promo@gmail.com", "johndoe@gmail.com"),
        ("johndoe@googlemail.com", "johndoe@gmail.com"),
        ("jane+news@outlook.fr", "jane@outlook.fr"),
        ("jane.doe@outlook.fr", "jane.doe@outlook.fr"),  # points significatifs hors Gmail
        (" Jane@Free.FR ", "jane@free.fr"),
    ],
)
def test_canonical_email(email, canonical):
    assert canonical_email(email) == canonical


@pytest.mark.parametrize(
    "email",
    ["x@mailinator.com", "x@sub.mailinator.com", "x@yopmail.com", "x@10minutemail.com", "x@guerrillamail.com"],
)
def test_disposable_domains_are_detected(email):
    assert is_disposable_email(email)


@pytest.mark.parametrize(
    "email",
    ["x@gmail.com", "x@outlook.fr", "x@orange.fr", "x@free.fr", "x@icloud.com", "x@proton.me", "x@univ-lyon1.fr"],
)
def test_common_providers_are_not_disposable(email):
    assert not is_disposable_email(email)


# ─── Recherche des alias en base ───────────────────────────────────────────────


async def test_gmail_aliases_share_an_inbox(db):
    original = await _user(db, "johndoe@gmail.com")
    await _user(db, "johnny@gmail.com")  # autre boîte, même début
    assert await find_accounts_sharing_inbox(db, "john.doe+2@gmail.com") == [original.id]
    assert await find_accounts_sharing_inbox(db, "j.ohndoe@googlemail.com") == [original.id]


async def test_dotted_original_is_found_from_plain_alias(db):
    original = await _user(db, "j.o.h.n.doe@gmail.com")
    assert await find_accounts_sharing_inbox(db, "johndoe@gmail.com") == [original.id]


async def test_plus_alias_on_other_providers(db):
    original = await _user(db, "jane@outlook.fr")
    await _user(db, "jane.doe@outlook.fr")
    assert await find_accounts_sharing_inbox(db, "jane+x@outlook.fr") == [original.id]
    assert await find_accounts_sharing_inbox(db, "janet@outlook.fr") == []


async def test_like_wildcards_in_address_are_escaped(db):
    await _user(db, "a_b@corp.fr")
    assert await find_accounts_sharing_inbox(db, "axb@corp.fr") == []


async def test_exclude_self(db):
    me = await _user(db, "me@gmail.com")
    assert await find_accounts_sharing_inbox(db, "me@gmail.com", exclude_user_id=me.id) == []


# ─── Inscription ───────────────────────────────────────────────────────────────


_NO_EMAIL = {"ENABLED": False, "RESEND_API_KEY": ""}


async def test_register_refuses_disposable_address(db):
    from auth.service import create_user

    with patch("auth.service.EMAIL_CONFIG", _NO_EMAIL):
        ok, user, message = await create_user(db, username="burner", email="x@yopmail.com", password="Password123!")
    assert not ok and user is None
    assert message == DISPOSABLE_EMAIL_MESSAGE


async def test_register_refuses_alias_of_existing_inbox(db):
    from auth.service import create_user

    await _user(db, "johndoe@gmail.com")
    with patch("auth.service.EMAIL_CONFIG", _NO_EMAIL):
        ok, user, message = await create_user(
            db, username="johnalias", email="john.doe+1@gmail.com", password="Password123!"
        )
    assert not ok
    assert message == INBOX_ALREADY_USED_MESSAGE


async def test_register_accepts_a_new_inbox(db):
    from auth.service import create_user

    await _user(db, "johndoe@gmail.com")
    with patch("auth.service.EMAIL_CONFIG", _NO_EMAIL):
        ok, user, _ = await create_user(db, username="jane", email="jane@gmail.com", password="Password123!")
    assert ok and user.email == "jane@gmail.com"


# ─── Essai Pro/Expert sans carte ───────────────────────────────────────────────


async def test_trial_refused_when_alias_already_subscribed(db):
    from billing.router import check_trial_eligibility

    await _user(db, "johndoe@gmail.com", plan="pro", stripe_subscription_id="sub_123")
    alias = await _user(db, "john.doe+2@gmail.com")
    result = await check_trial_eligibility("pro", alias, db)
    assert result.eligible is False


async def test_trial_refused_when_alias_had_a_purchase(db):
    from billing.router import check_trial_eligibility

    first = await _user(db, "jane@outlook.fr")
    db.add(CreditTransaction(user_id=first.id, amount=0, balance_after=0, transaction_type="purchase"))
    await db.commit()
    alias = await _user(db, "jane+2@outlook.fr")
    result = await check_trial_eligibility("expert", alias, db)
    assert result.eligible is False


async def test_trial_still_open_for_a_fresh_inbox(db):
    from billing.router import check_trial_eligibility

    await _user(db, "johndoe@gmail.com", plan="pro", stripe_subscription_id="sub_123")
    newcomer = await _user(db, "someone@gmail.com")
    result = await check_trial_eligibility("pro", newcomer, db)
    assert result.eligible is True


# ─── Essai vocal gratuit (3 min) ───────────────────────────────────────────────


async def test_voice_trial_refused_when_alias_used_it(db):
    from billing.voice_quota import check_voice_quota

    first = await _user(db, "johndoe@gmail.com")
    db.add(
        VoiceQuotaStreaming(
            user_id=first.id,
            plan="free",
            monthly_period_start=datetime.now(timezone.utc),
            lifetime_trial_used=True,
        )
    )
    await db.commit()
    alias = await _user(db, "johndoe+voice@gmail.com")
    check = await check_voice_quota(alias, db)
    assert check.allowed is False
    assert check.reason == "trial_used"


async def test_voice_trial_allowed_for_a_fresh_inbox(db):
    from billing.voice_quota import check_voice_quota

    newcomer = await _user(db, "fresh@gmail.com")
    check = await check_voice_quota(newcomer, db)
    assert check.allowed is True and check.is_trial is True


# ─── Un seul appel d'essai à la fois ───────────────────────────────────────────


class _FakeRedis:
    def __init__(self):
        self.store: dict[str, str] = {}

    async def set(self, key, value, nx=False, ex=None):
        if nx and key in self.store:
            return None
        self.store[key] = value
        return True

    async def ttl(self, key):
        return 120 if key in self.store else -2

    async def delete(self, key):
        self.store.pop(key, None)


async def test_second_parallel_trial_call_is_refused():
    from voice.router import _claim_voice_trial_slot

    redis = _FakeRedis()
    await _claim_voice_trial_slot(redis, 1)
    with pytest.raises(HTTPException) as exc:
        await _claim_voice_trial_slot(redis, 1)
    assert exc.value.status_code == 429
    assert exc.value.detail["code"] == "voice_trial_in_progress"
    assert exc.value.headers["Retry-After"] == "120"
    # Un autre compte n'est pas concerné
    await _claim_voice_trial_slot(redis, 2)


async def test_released_trial_slot_can_be_claimed_again():
    from voice.router import _claim_voice_trial_slot, _release_voice_trial_slot

    redis = _FakeRedis()
    await _claim_voice_trial_slot(redis, 1)
    await _release_voice_trial_slot(redis, 1)
    await _claim_voice_trial_slot(redis, 1)


async def test_trial_slot_fails_open_without_redis():
    from voice.router import _claim_voice_trial_slot, _release_voice_trial_slot

    await _claim_voice_trial_slot(None, 1)
    await _claim_voice_trial_slot(SimpleNamespace(), 1)
    await _release_voice_trial_slot(None, 1)
