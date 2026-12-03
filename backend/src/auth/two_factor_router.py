"""🔐 Routes de la double authentification — monté sur /api/auth/2fa.

- GET  /status   état (activée, codes de secours restants)
- POST /setup    nouveau secret + URI otpauth (QR code) + setup_token (10 min)
- POST /enable   active avec le premier code ; rend les codes de secours et de
                 nouveaux jetons (les sessions ouvertes avant sont fermées)
- POST /disable  désactive avec un code TOTP ou de secours
- POST /verify   2e étape de connexion : mfa_token + code → jetons (public)
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from db.database import User, get_session
from services.audit_log import log_audit

from . import login_throttle
from . import two_factor
from .dependencies import enforce_private_mode, get_current_user
from .schemas import TokenResponse, UserResponse
from .service import (
    create_access_token,
    create_refresh_token,
    create_user_session,
    generate_session_token,
    get_user_by_id,
)

router = APIRouter()


class TwoFactorStatusResponse(BaseModel):
    enabled: bool
    recovery_codes_remaining: int


class TwoFactorSetupResponse(BaseModel):
    secret: str
    otpauth_uri: str
    setup_token: str
    expires_in: int


class TwoFactorEnableRequest(BaseModel):
    setup_token: str = Field(..., min_length=10, max_length=4096)
    code: str = Field(..., min_length=6, max_length=12)


class TwoFactorEnableResponse(BaseModel):
    enabled: bool
    recovery_codes: list[str]
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class TwoFactorCodeRequest(BaseModel):
    code: str = Field(..., min_length=6, max_length=24)


class TwoFactorVerifyRequest(BaseModel):
    mfa_token: str = Field(..., min_length=10, max_length=4096)
    code: str = Field(..., min_length=6, max_length=24)


def _throttle_key(user_id: int) -> str:
    return f"2fa-user-{user_id}"


def _error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status_code, detail={"code": code, "message": message})


INVALID_CODE_MESSAGE = "Code incorrect. Vérifiez l'heure de votre téléphone et réessayez."
LOCKED_MESSAGE = "Trop de codes incorrects. Réessayez dans quelques minutes."


async def _assert_not_locked(user_id: int) -> None:
    locked_for = await login_throttle.seconds_locked(
        _throttle_key(user_id), max_failures=two_factor.MAX_VERIFY_FAILURES
    )
    if locked_for:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": "2fa_locked", "message": LOCKED_MESSAGE},
            headers={"Retry-After": str(locked_for)},
        )


async def _record_failure(session: AsyncSession, user_id: int, request: Optional[Request], context: str) -> None:
    await login_throttle.record_failure(_throttle_key(user_id), max_failures=two_factor.MAX_VERIFY_FAILURES)
    await log_audit(session, action="auth.2fa_failed", user_id=user_id, details={"context": context}, request=request)
    await session.commit()


@router.get("/status", response_model=TwoFactorStatusResponse)
async def two_factor_status(current_user: User = Depends(get_current_user)) -> TwoFactorStatusResponse:
    return TwoFactorStatusResponse(
        enabled=two_factor.is_enabled(current_user),
        recovery_codes_remaining=two_factor.recovery_codes_remaining(current_user.totp_recovery_codes)
        if two_factor.is_enabled(current_user)
        else 0,
    )


@router.post("/setup", response_model=TwoFactorSetupResponse)
async def two_factor_setup(current_user: User = Depends(get_current_user)) -> TwoFactorSetupResponse:
    if two_factor.is_enabled(current_user):
        raise _error(status.HTTP_409_CONFLICT, "2fa_already_enabled", "La double authentification est déjà active.")

    secret = two_factor.generate_secret()
    return TwoFactorSetupResponse(
        secret=secret,
        otpauth_uri=two_factor.provisioning_uri(secret, current_user.email),
        setup_token=two_factor.create_setup_token(current_user.id, secret),
        expires_in=two_factor.SETUP_TOKEN_TTL_SECONDS,
    )


@router.post("/enable", response_model=TwoFactorEnableResponse)
async def two_factor_enable(
    data: TwoFactorEnableRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> TwoFactorEnableResponse:
    if two_factor.is_enabled(current_user):
        raise _error(status.HTTP_409_CONFLICT, "2fa_already_enabled", "La double authentification est déjà active.")

    secret = two_factor.read_setup_token(data.setup_token, current_user.id)
    if not secret:
        raise _error(
            status.HTTP_400_BAD_REQUEST,
            "2fa_setup_expired",
            "La configuration a expiré : recommencez l'activation.",
        )

    await _assert_not_locked(current_user.id)
    step = two_factor.match_totp(secret, data.code)
    if step is None:
        await _record_failure(session, current_user.id, request, "enable")
        raise _error(status.HTTP_400_BAD_REQUEST, "2fa_invalid_code", INVALID_CODE_MESSAGE)

    recovery_codes = two_factor.generate_recovery_codes()
    current_user.totp_secret_enc = two_factor.encrypt_secret(secret)
    current_user.totp_enabled = True
    current_user.totp_last_step = step
    current_user.totp_recovery_codes = two_factor.hash_recovery_codes(recovery_codes)
    # Nouvelle session : les jetons émis avant l'activation (autres appareils,
    # ou jeton volé) ne sont plus acceptés. L'appareil courant reçoit les siens.
    new_session_token = generate_session_token()
    current_user.session_token = new_session_token
    await log_audit(session, action="auth.2fa_enabled", user_id=current_user.id, request=request)
    await session.commit()
    await login_throttle.reset(_throttle_key(current_user.id))

    return TwoFactorEnableResponse(
        enabled=True,
        recovery_codes=recovery_codes,
        access_token=create_access_token(current_user.id, current_user.is_admin, new_session_token),
        refresh_token=create_refresh_token(current_user.id, new_session_token),
    )


@router.post("/disable", response_model=TwoFactorStatusResponse)
async def two_factor_disable(
    data: TwoFactorCodeRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> TwoFactorStatusResponse:
    if not two_factor.is_enabled(current_user):
        return TwoFactorStatusResponse(enabled=False, recovery_codes_remaining=0)

    await _assert_not_locked(current_user.id)
    if two_factor.check_second_factor(current_user, data.code) is None:
        await _record_failure(session, current_user.id, request, "disable")
        raise _error(status.HTTP_400_BAD_REQUEST, "2fa_invalid_code", INVALID_CODE_MESSAGE)

    two_factor.clear(current_user)
    await log_audit(session, action="auth.2fa_disabled", user_id=current_user.id, request=request)
    await session.commit()
    await login_throttle.reset(_throttle_key(current_user.id))
    return TwoFactorStatusResponse(enabled=False, recovery_codes_remaining=0)


@router.post("/verify", response_model=TokenResponse)
async def two_factor_verify(
    data: TwoFactorVerifyRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> TokenResponse:
    """2e étape de connexion. Publique : le mfa_token prouve le premier facteur."""
    user_id = two_factor.read_mfa_token(data.mfa_token)
    if user_id is None:
        raise _error(
            status.HTTP_401_UNAUTHORIZED,
            "mfa_expired",
            "La vérification a expiré. Reconnectez-vous.",
        )

    await _assert_not_locked(user_id)

    user = await get_user_by_id(session, user_id)
    if user is None or not two_factor.is_enabled(user):
        raise _error(
            status.HTTP_401_UNAUTHORIZED,
            "mfa_expired",
            "La vérification a expiré. Reconnectez-vous.",
        )

    # 🔒 Mode privé : même règle que les autres connexions.
    enforce_private_mode(user)

    outcome = two_factor.check_second_factor(user, data.code)
    if outcome is None:
        await _record_failure(session, user.id, request, "sign_in")
        raise _error(status.HTTP_400_BAD_REQUEST, "2fa_invalid_code", INVALID_CODE_MESSAGE)

    two_factor.apply_second_factor(user, outcome)
    await log_audit(
        session,
        action="auth.2fa_verified",
        user_id=user.id,
        details={"method": outcome["method"]},
        request=request,
    )
    await session.commit()
    await login_throttle.reset(_throttle_key(user.id))

    session_token = await create_user_session(session, user.id)
    return TokenResponse(
        access_token=create_access_token(user.id, user.is_admin, session_token),
        refresh_token=create_refresh_token(user.id, session_token),
        user=UserResponse.model_validate(user),
    )
