"""🔐 Double authentification (TOTP, RFC 6238).

Connexion en deux temps pour les comptes qui l'activent (le compte admin en
premier) :

1. Le premier facteur (mot de passe, Google, Facebook, Apple) ne rend plus de
   jetons mais une 403 ``{"code": "mfa_required", "mfa_token": …}``. Le
   ``mfa_token`` est un JWT de 5 minutes de type ``mfa`` : il ne vaut pas
   jeton d'accès (``verify_token`` exige le type ``access``).
2. ``POST /api/auth/2fa/verify`` échange ``mfa_token`` + code à 6 chiffres
   (ou code de secours) contre les jetons de session.

Stockage : le secret TOTP est chiffré (Fernet, clé dérivée de
``JWT_SECRET_KEY`` par HKDF) ; les 8 codes de secours sont à usage unique et
conservés en HMAC-SHA256. Changer ``JWT_SECRET_KEY`` rend le secret illisible :
il faut alors repasser par ``ADMIN_2FA_RESET`` (voir plus bas) puis réactiver.

Anti-rejeu : un pas de temps déjà accepté (``users.totp_last_step``) est refusé.
Anti-bruteforce : 5 codes faux en 15 min bloquent la vérification du compte.

Secours si le téléphone est perdu et les codes de secours aussi : définir
``ADMIN_2FA_RESET=true`` dans ``.env.production`` puis redémarrer l'API ; la
2FA des comptes admin est désactivée au démarrage. Retirer la variable ensuite.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import struct
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from urllib.parse import quote

import jwt
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi import HTTPException, status

import core.config as _core_config

logger = logging.getLogger(__name__)

ISSUER = "DeepSight"
DIGITS = 6
PERIOD_SECONDS = 30
VALID_WINDOW = 1  # ±1 pas : 30 s de dérive d'horloge tolérée de chaque côté
MFA_TOKEN_TTL_SECONDS = 5 * 60
SETUP_TOKEN_TTL_SECONDS = 10 * 60
RECOVERY_CODE_COUNT = 8
MAX_VERIFY_FAILURES = 5
_RECOVERY_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"  # sans 0/o, 1/l/i

MFA_REQUIRED_MESSAGE = "Saisissez le code à 6 chiffres de votre application d'authentification."


# ═══════════════════════════════════════════════════════════════════════════════
# TOTP (RFC 6238 / RFC 4226)
# ═══════════════════════════════════════════════════════════════════════════════


def generate_secret() -> str:
    """Secret aléatoire de 160 bits, en base32 sans padding (format des applis)."""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _secret_bytes(secret: str) -> bytes:
    cleaned = secret.strip().replace(" ", "").upper()
    cleaned += "=" * (-len(cleaned) % 8)
    return base64.b32decode(cleaned)


def hotp(secret: str, counter: int, digits: int = DIGITS) -> str:
    """Code HOTP (RFC 4226) — HMAC-SHA1 tronqué dynamiquement."""
    digest = hmac.new(_secret_bytes(secret), struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(value % (10**digits)).zfill(digits)


def time_step(now: Optional[float] = None) -> int:
    return int((time.time() if now is None else now) // PERIOD_SECONDS)


def normalize_code(code: str) -> str:
    return "".join(ch for ch in (code or "") if not ch.isspace() and ch != "-")


def match_totp(
    secret: str,
    code: str,
    *,
    now: Optional[float] = None,
    last_step: Optional[int] = None,
) -> Optional[int]:
    """Pas de temps accepté pour ``code``, ou None.

    Un pas inférieur ou égal à ``last_step`` (déjà utilisé) est refusé.
    """
    candidate_code = normalize_code(code)
    if len(candidate_code) != DIGITS or not candidate_code.isdigit():
        return None
    current = time_step(now)
    for step in range(current - VALID_WINDOW, current + VALID_WINDOW + 1):
        if last_step is not None and step <= last_step:
            continue
        if hmac.compare_digest(hotp(secret, step), candidate_code):
            return step
    return None


def provisioning_uri(secret: str, account_name: str) -> str:
    """URI ``otpauth://`` à afficher en QR code (Google Authenticator, 1Password…)."""
    label = quote(f"{ISSUER}:{account_name}", safe="")
    return (
        f"otpauth://totp/{label}?secret={secret}&issuer={quote(ISSUER)}"
        f"&algorithm=SHA1&digits={DIGITS}&period={PERIOD_SECONDS}"
    )


# ═══════════════════════════════════════════════════════════════════════════════
# Chiffrement du secret, jeton d'activation, codes de secours
# ═══════════════════════════════════════════════════════════════════════════════


def _jwt_secret() -> str:
    return _core_config.JWT_CONFIG["SECRET_KEY"]


def _derived_key(purpose: bytes) -> bytes:
    hkdf = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"deepsight:2fa:" + purpose)
    return hkdf.derive(_jwt_secret().encode("utf-8"))


def _fernet(purpose: bytes) -> Fernet:
    return Fernet(base64.urlsafe_b64encode(_derived_key(purpose)))


def encrypt_secret(secret: str) -> str:
    return _fernet(b"totp-secret:v1").encrypt(secret.encode("ascii")).decode("ascii")


def decrypt_secret(token: Optional[str]) -> Optional[str]:
    if not token:
        return None
    try:
        return _fernet(b"totp-secret:v1").decrypt(token.encode("ascii")).decode("ascii")
    except (InvalidToken, ValueError):
        logger.error("2FA: stored TOTP secret cannot be decrypted (JWT_SECRET_KEY changed?)")
        return None


def create_setup_token(user_id: int, secret: str) -> str:
    """Secret en attente d'activation, chiffré et lié au compte (10 min)."""
    payload = json.dumps({"uid": user_id, "secret": secret}).encode("utf-8")
    return _fernet(b"totp-setup:v1").encrypt(payload).decode("ascii")


def read_setup_token(token: str, user_id: int) -> Optional[str]:
    try:
        raw = _fernet(b"totp-setup:v1").decrypt(token.encode("ascii"), ttl=SETUP_TOKEN_TTL_SECONDS)
        data = json.loads(raw)
    except (InvalidToken, ValueError, TypeError):
        return None
    if not isinstance(data, dict) or data.get("uid") != user_id:
        return None
    secret = data.get("secret")
    return secret if isinstance(secret, str) and secret else None


def generate_recovery_codes() -> list[str]:
    codes = []
    for _ in range(RECOVERY_CODE_COUNT):
        raw = "".join(secrets.choice(_RECOVERY_ALPHABET) for _ in range(10))
        codes.append(f"{raw[:5]}-{raw[5:]}")
    return codes


def _recovery_digest(code: str) -> str:
    normalized = normalize_code(code).lower()
    return hmac.new(_derived_key(b"recovery-code:v1"), normalized.encode("utf-8"), hashlib.sha256).hexdigest()


def hash_recovery_codes(codes: list[str]) -> str:
    return json.dumps([_recovery_digest(code) for code in codes])


def _stored_digests(stored: Optional[str]) -> list[str]:
    try:
        digests = json.loads(stored or "[]")
    except (TypeError, ValueError):
        return []
    return [d for d in digests if isinstance(d, str)] if isinstance(digests, list) else []


def recovery_codes_remaining(stored: Optional[str]) -> int:
    return len(_stored_digests(stored))


def consume_recovery_code(stored: Optional[str], code: str) -> Optional[str]:
    """Nouvelle liste (JSON) sans le code utilisé, ou None si le code est inconnu."""
    candidate = normalize_code(code)
    if len(candidate) != 10:
        return None
    wanted = _recovery_digest(candidate)
    digests = _stored_digests(stored)
    for index, digest in enumerate(digests):
        if hmac.compare_digest(digest, wanted):
            return json.dumps(digests[:index] + digests[index + 1 :])
    return None


# ═══════════════════════════════════════════════════════════════════════════════
# État du compte et vérification d'un second facteur
# ═══════════════════════════════════════════════════════════════════════════════


def is_enabled(user: Any) -> bool:
    secret = getattr(user, "totp_secret_enc", None)
    return getattr(user, "totp_enabled", False) is True and isinstance(secret, str) and bool(secret)


def check_second_factor(user: Any, code: str) -> Optional[dict]:
    """Vérifie un code TOTP ou de secours SANS rien écrire.

    Retourne les champs à appliquer au compte (``totp_last_step`` ou
    ``totp_recovery_codes``) et la méthode utilisée, ou None si le code est faux.
    """
    secret = decrypt_secret(getattr(user, "totp_secret_enc", None))
    if secret:
        step = match_totp(secret, code, last_step=getattr(user, "totp_last_step", None))
        if step is not None:
            return {"method": "totp", "totp_last_step": step}
    remaining = consume_recovery_code(getattr(user, "totp_recovery_codes", None), code)
    if remaining is not None:
        return {"method": "recovery_code", "totp_recovery_codes": remaining}
    return None


def apply_second_factor(user: Any, outcome: dict) -> None:
    for field in ("totp_last_step", "totp_recovery_codes"):
        if field in outcome:
            setattr(user, field, outcome[field])


def clear(user: Any) -> None:
    user.totp_enabled = False
    user.totp_secret_enc = None
    user.totp_last_step = None
    user.totp_recovery_codes = None


# ═══════════════════════════════════════════════════════════════════════════════
# Jeton intermédiaire de connexion (premier facteur validé)
# ═══════════════════════════════════════════════════════════════════════════════


def create_mfa_token(user_id: int) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "type": "mfa",
        "iat": now,
        "exp": now + timedelta(seconds=MFA_TOKEN_TTL_SECONDS),
        "jti": secrets.token_urlsafe(8),
    }
    return jwt.encode(payload, _jwt_secret(), algorithm=_core_config.JWT_CONFIG["ALGORITHM"])


def read_mfa_token(token: str) -> Optional[int]:
    """user_id porté par un ``mfa_token`` valide et non expiré, sinon None."""
    try:
        payload = jwt.decode(token, _jwt_secret(), algorithms=[_core_config.JWT_CONFIG["ALGORITHM"]])
    except jwt.PyJWTError:
        return None
    if payload.get("type") != "mfa":
        return None
    try:
        return int(payload.get("sub"))
    except (TypeError, ValueError):
        return None


def challenge(user_id: int) -> HTTPException:
    """403 renvoyée par le premier facteur quand la 2FA est active.

    Une 403 (et non un 200 d'une autre forme) : les anciennes versions des
    applis affichent le message au lieu de stocker des jetons absents.
    """
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={
            "code": "mfa_required",
            "message": MFA_REQUIRED_MESSAGE,
            "mfa_token": create_mfa_token(user_id),
            "expires_in": MFA_TOKEN_TTL_SECONDS,
        },
    )


# ═══════════════════════════════════════════════════════════════════════════════
# Secours : ADMIN_2FA_RESET=true désactive la 2FA des comptes admin au démarrage
# ═══════════════════════════════════════════════════════════════════════════════


def admin_reset_requested() -> bool:
    return os.getenv("ADMIN_2FA_RESET", "").strip().lower() in ("1", "true", "yes", "on")


async def reset_admin_two_factor_if_requested() -> int:
    """Désactive la 2FA des comptes admin si ADMIN_2FA_RESET est actif. Retourne le nombre de comptes."""
    if not admin_reset_requested():
        return 0

    from sqlalchemy import func, or_, select

    from db.database import User, async_session_maker

    emails = sorted(_core_config.private_mode_allowed_emails())
    async with async_session_maker() as session:
        result = await session.execute(
            select(User).where(
                User.totp_enabled.is_(True),
                or_(User.is_admin.is_(True), func.lower(User.email).in_(emails)),
            )
        )
        users = list(result.scalars())
        for user in users:
            clear(user)
            user.session_token = None  # toutes les sessions de ce compte sont fermées
        await session.commit()

    logger.warning("ADMIN_2FA_RESET: two-factor disabled for %d admin account(s); remove the variable", len(users))
    return len(users)
