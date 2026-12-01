"""
╔════════════════════════════════════════════════════════════════════════════════════╗
║  🔐 AUTH ROUTER — Endpoints d'authentification                                     ║
╚════════════════════════════════════════════════════════════════════════════════════╝
"""

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
import jwt  # PyJWT (Wave 1 Step 5 migration from python-jose, CVE-2024-33664/33663)
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional

import core.config as _core_config  # runtime lookup pour JWT_CONFIG (cf reload edge case dépendances)

from db.database import get_session, verify_password
from core.analytics import track_event
from core.config import FRONTEND_URL, EMAIL_CONFIG, GOOGLE_OAUTH_CONFIG, APPLE_OAUTH_CONFIG
from .schemas import (
    UserRegister,
    UserLogin,
    RefreshTokenRequest,
    VerifyEmailRequest,
    ResendVerificationRequest,
    ForgotPasswordRequest,
    ResetPasswordRequest,
    ChangePasswordRequest,
    UpdatePreferencesRequest,
    GoogleCallbackRequest,
    GoogleMobileTokenRequest,
    AppleMobileTokenRequest,
    OAuthExchangeRequest,
    DeleteAccountRequest,
    UserResponse,
    TokenResponse,
    AuthUrlResponse,
    MessageResponse,
    QuotaResponse,
    ReauthRequest,
    ReauthResponse,
    UserSessionResponse,
)
from .service import (
    create_user,
    authenticate_user,
    verify_email,
    resend_verification,
    initiate_password_reset,
    reset_password,
    change_password,
    update_user_preferences,
    get_user_by_id,
    get_user_quota,
    create_access_token,
    create_refresh_token,
    verify_token,
    get_google_auth_url,
    exchange_google_code,
    get_google_user_info,
    login_or_register_google_user,
    create_user_session,
    invalidate_user_session,
    validate_session_token,
    verify_google_id_token,
    verify_apple_id_token,
    login_or_register_apple_user,
    list_user_sessions,
    revoke_session_v2,
)
from services.audit_log import log_audit
from .dependencies import get_current_user, get_current_token_payload, enforce_private_mode, is_private_mode_allowed
from .email import send_verification_email, send_password_reset_email, send_welcome_email
from .facebook import (
    exchange_facebook_code,
    facebook_auth_url,
    get_facebook_user,
    is_facebook_login_enabled,
    login_or_register_facebook_user,
)
from .oauth_state import attach_state_cookie, clear_state_cookie, new_state, state_matches
from .mobile_oauth import (
    attach_mobile_cookie,
    clear_mobile_cookie,
    consume_login_code,
    create_login_code,
    is_valid_code_challenge,
    mobile_code_challenge,
    mobile_redirect_url,
)
from . import two_factor

router = APIRouter()


# ═══════════════════════════════════════════════════════════════════════════════
# 🔐 ÉMISSION DES JETONS — mode privé + double authentification
# ═══════════════════════════════════════════════════════════════════════════════


def _session_tokens(user, session_token: str) -> TokenResponse:
    """Jetons de session après un premier facteur réussi.

    Mode privé appliqué ici aussi (défense en profondeur) ; si le compte a la
    2FA, lève la 403 `mfa_required` au lieu de rendre des jetons.
    """
    enforce_private_mode(user)
    if two_factor.is_enabled(user):
        raise two_factor.challenge(user.id)
    return TokenResponse(
        access_token=create_access_token(user.id, user.is_admin, session_token),
        refresh_token=create_refresh_token(user.id, session_token),
        user=UserResponse.model_validate(user),
    )


async def _private_mode_refuses_sign_in(
    session: AsyncSession,
    *,
    email: Optional[str],
    provider_column=None,
    provider_value: Optional[str] = None,
) -> bool:
    """Mode privé : True si cette connexion sociale doit être refusée AVANT toute écriture.

    Compte existant → seulement s'il est autorisé (admin / allowlist).
    Compte inexistant → création permise seulement pour une adresse de
    l'allowlist, vérifiée par le fournisseur.
    """
    if not _core_config.is_private_mode():
        return False

    from sqlalchemy import or_, select

    from db.database import User

    normalized = (email or "").strip().lower() or None
    conditions = []
    if normalized:
        conditions.append(User.email == normalized)
    if provider_column is not None and provider_value:
        conditions.append(provider_column == provider_value)

    existing = None
    if conditions:
        result = await session.execute(select(User).where(or_(*conditions)).order_by(User.id))
        existing = result.scalars().first()
    if existing is not None:
        return not is_private_mode_allowed(existing)
    return not (normalized and normalized in _core_config.private_mode_allowed_emails())


def _google_id_column():
    from db.database import User

    return User.google_id


@router.get("/access")
async def access_mode() -> dict:
    """État d'accès public (sans donnée) : les applis affichent « accès privé »."""
    private = _core_config.is_private_mode()
    return {"private_mode": private, "registration_open": not private}


# ═══════════════════════════════════════════════════════════════════════════════
# 📝 INSCRIPTION / CONNEXION
# ═══════════════════════════════════════════════════════════════════════════════


@router.post("/register", response_model=MessageResponse)
async def register(data: UserRegister, session: AsyncSession = Depends(get_session)):
    """
    Inscription d'un nouvel utilisateur.
    Envoie un email de vérification si EMAIL_ENABLED.

    🚀 Launch J0 (2026-05-15) — Persiste les UTM/signup_source du payload
    dans User.preferences (JSON, migration 008 prod). Permet à PostHog de
    breakdown les cohorts et funnels par canal d'acquisition (PH, Twitter,
    Karim B2B, etc.). Aucune nouvelle migration requise.
    """
    # 🔒 Mode privé — aucune nouvelle inscription tant que l'accès est restreint.
    enforce_private_mode(None)

    success, user, message = await create_user(
        session, username=data.username, email=data.email, password=data.password
    )

    if not success:
        raise HTTPException(status_code=400, detail=message)

    # 🚀 Launch tracking — persister UTM dans User.preferences
    if user and (data.signup_source or data.utm_source or data.referrer):
        prefs = dict(user.preferences or {})
        utm_payload = {
            "signup_source": data.signup_source,
            "utm_source": data.utm_source,
            "utm_medium": data.utm_medium,
            "utm_campaign": data.utm_campaign,
            "referrer": data.referrer,
        }
        # On stocke uniquement les valeurs non-vides pour éviter de polluer
        # le JSON avec des None (rétro-compat + lisibilité admin DB).
        prefs.update({k: v for k, v in utm_payload.items() if v is not None})
        user.preferences = prefs
        await session.commit()

    # Envoyer l'email de vérification
    if EMAIL_CONFIG.get("ENABLED") and user and user.verification_code:
        email_sent = await send_verification_email(
            email=user.email, code=user.verification_code, username=user.username
        )
        if email_sent:
            message = "✅ Compte créé ! Vérifiez votre email."
        else:
            message = "✅ Compte créé ! Email de vérification non envoyé."

    return MessageResponse(success=True, message=message)


@router.post("/login", response_model=TokenResponse)
async def login(data: UserLogin, session: AsyncSession = Depends(get_session)):
    """
    Connexion d'un utilisateur.
    Retourne les tokens JWT si succès.
    🆕 Crée une session unique (déconnecte les autres appareils).
    🛡️ Après 10 échecs en 15 min sur un même compte (toutes IP), 429.
    """
    from auth import login_throttle

    locked_for = await login_throttle.seconds_locked(data.email)
    if locked_for:
        raise HTTPException(
            status_code=429,
            detail=login_throttle.LOCKED_MESSAGE,
            headers={"Retry-After": str(locked_for)},
        )

    success, user, message, session_token = await authenticate_user(session, email=data.email, password=data.password)

    if not success:
        if message == "📧 VERIFICATION_REQUIRED":
            raise HTTPException(
                status_code=403, detail="EMAIL_NOT_VERIFIED", headers={"X-Email": user.email if user else ""}
            )
        await login_throttle.record_failure(data.email)
        raise HTTPException(status_code=401, detail=message)

    await login_throttle.reset(data.email)

    # 🔒 Mode privé (seul l'admin obtient des jetons) + 2FA si activée.
    return _session_tokens(user, session_token)


@router.post("/refresh", response_model=TokenResponse)
async def refresh_token(data: RefreshTokenRequest, session: AsyncSession = Depends(get_session)):
    """
    Rafraîchit l'access token avec le refresh token.
    🆕 Valide le session_token et en crée un nouveau.
    """
    payload = verify_token(data.refresh_token, token_type="refresh")

    if not payload:
        raise HTTPException(status_code=401, detail="Invalid refresh token")

    sub = payload.get("sub")
    if sub is None:
        raise HTTPException(status_code=401, detail="Invalid refresh token payload")
    try:
        user_id = int(sub)
    except (ValueError, TypeError):
        raise HTTPException(status_code=401, detail="Invalid refresh token payload")
    old_session_token = payload.get("session")

    user = await get_user_by_id(session, user_id)

    if not user:
        raise HTTPException(status_code=401, detail="User not found")

    # Multi-device : tous les appareils partagent le session_token du compte
    # (create_user_session le réutilise). Un refresh token doit porter la
    # session en cours : après une déconnexion, une réinitialisation du mot de
    # passe ou l'activation de la 2FA, les anciens jetons ne valent plus rien.
    if not old_session_token or not await validate_session_token(session, user_id, old_session_token):
        raise HTTPException(status_code=401, detail="SESSION_EXPIRED", headers={"X-Session-Invalid": "true"})
    kept_session_token = old_session_token

    # 🔒 Mode privé — pas de nouveaux jetons pour un compte non autorisé.
    enforce_private_mode(user)

    access_token = create_access_token(user.id, user.is_admin, kept_session_token)
    new_refresh_token = create_refresh_token(user.id, kept_session_token)

    return TokenResponse(
        access_token=access_token, refresh_token=new_refresh_token, user=UserResponse.model_validate(user)
    )


@router.post("/logout", response_model=MessageResponse)
async def logout(current_user=Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    """
    Déconnexion de l'utilisateur.
    🆕 Invalide la session côté serveur.
    """
    # Invalider la session
    await invalidate_user_session(session, current_user.id)

    return MessageResponse(success=True, message="✅ Déconnecté")


_DELETE_CONFIRMATION_WORDS = frozenset({"SUPPRIMER", "DELETE"})


def _linked_auth_providers(user) -> list[str]:
    """Fournisseurs de connexion reliés au compte (google, apple, facebook)."""
    return [
        name
        for name, attribute in (("google", "google_id"), ("apple", "apple_sub"), ("facebook", "facebook_id"))
        if isinstance(getattr(user, attribute, None), str) and getattr(user, attribute)
    ]


# TODO Wave 1 Step 3 : add Depends(require_recent_reauth("delete")) when frontend wires the X-Reauth-Token header
@router.delete("/account", response_model=MessageResponse)
async def delete_account(
    data: DeleteAccountRequest, current_user=Depends(get_current_user), session: AsyncSession = Depends(get_session)
):
    """
    Supprime le compte de l'utilisateur connecté.
    Requiert le mot de passe pour les comptes email.
    Les comptes reliés à Google, Apple ou Facebook n'ont pas de mot de passe
    choisi (un aléatoire est posé à la création) : ils confirment en tapant
    SUPPRIMER (ou DELETE), ou avec leur mot de passe s'ils en ont défini un.

    RGPD Article 17 — suppression sans délai indu :
    1. Purge des fichiers user-specific R2 (audio summaries TTS) avant cascade
    2. Cascade DELETE PG (summaries, chat_messages, quotas, sessions, etc.)
    3. Les backups S3 expirent à J+30 (BACKUP_RETENTION_DAYS).
    """
    import logging
    from sqlalchemy import select
    from db.database import verify_password, Summary

    _logger = logging.getLogger(__name__)

    linked_providers = _linked_auth_providers(current_user)
    confirmed_by_word = (data.confirmation or "").strip().upper() in _DELETE_CONFIRMATION_WORDS

    # Vérifier le mot de passe pour les comptes avec mot de passe
    if data.password and current_user.password_hash:
        if not verify_password(data.password, current_user.password_hash):
            raise HTTPException(status_code=401, detail="Mot de passe incorrect")
    elif current_user.password_hash and not (linked_providers and confirmed_by_word):
        if linked_providers:
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "confirmation_required",
                    "message": "Tapez SUPPRIMER pour confirmer la suppression du compte.",
                },
            )
        raise HTTPException(status_code=400, detail="Mot de passe requis")

    user_id = current_user.id

    # Purge des fichiers user-specific R2 AVANT cascade DELETE PG.
    # Best-effort: si R2 est indisponible on continue (Article 17 prioritaire).
    try:
        from storage.r2 import delete_objects_by_prefix
        from tts.audio_summary import R2_AUDIO_PREFIX

        summary_ids_result = await session.scalars(select(Summary.id).where(Summary.user_id == user_id))
        summary_ids = list(summary_ids_result.all())

        objects_deleted = 0
        for sid in summary_ids:
            objects_deleted += await delete_objects_by_prefix(f"{R2_AUDIO_PREFIX}/{sid}/")

        _logger.info(
            "R2 purge during account deletion: user_id=%s summaries=%d objects_deleted=%d",
            user_id,
            len(summary_ids),
            objects_deleted,
        )
    except Exception as exc:
        _logger.error(
            "R2 purge failed during account deletion (proceeding with PG cascade): user_id=%s error=%s",
            user_id,
            exc,
        )

    # Invalider la session avant suppression
    await invalidate_user_session(session, current_user.id)

    # Audit log RGPD AVANT delete — capture user_id avant cascade SET NULL.
    await log_audit(
        session,
        action="account.deleted",
        user_id=current_user.id,
        details={
            "plan": current_user.plan,
            "auth_method": "+".join(linked_providers) or "email",
        },
    )

    # Supprimer l'utilisateur (cascade delete automatique)
    await session.delete(current_user)
    await session.commit()

    return MessageResponse(success=True, message="✅ Compte supprimé définitivement")


# ═══════════════════════════════════════════════════════════════════════════════
# 📧 VÉRIFICATION EMAIL
# ═══════════════════════════════════════════════════════════════════════════════


@router.post("/verify-email", response_model=TokenResponse)
async def verify_email_endpoint(data: VerifyEmailRequest, session: AsyncSession = Depends(get_session)):
    """
    Vérifie le code email et retourne les tokens si valide.
    🆕 Crée une session unique.
    """
    success, message = await verify_email(session, data.email, data.code)

    if not success:
        raise HTTPException(status_code=400, detail=message)

    # Récupérer l'utilisateur et générer les tokens
    from .service import get_user_by_email

    user = await get_user_by_email(session, data.email)

    if not user:
        raise HTTPException(status_code=404, detail="Utilisateur non trouvé")

    # 🔒 Mode privé : aucun jeton (ni e-mail de bienvenue) pour un compte non autorisé.
    enforce_private_mode(user)

    # 📧 Send welcome email after successful verification
    if EMAIL_CONFIG.get("ENABLED"):
        try:
            await send_welcome_email(user.email, user.username)
        except Exception:
            pass  # Non-blocking — don't fail verification if email fails

    # 🚀 Launch J0 — fire `signup_completed` server-side (fiable même si user
    # ferme l'onglet entre register et verify). PostHog cohort "Launch J0
    # signups" filtre sur `signup_source` ∈ {product_hunt, twitter, linkedin,
    # indiehackers, hackernews, karim_inmail, mobile_deeplink}.
    try:
        prefs = user.preferences or {}
        time_to_verify_seconds: Optional[float] = None
        if user.created_at:
            created_at = user.created_at
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
            time_to_verify_seconds = (datetime.now(timezone.utc) - created_at).total_seconds()

        track_event(
            "signup_completed",
            properties={
                "signup_source": prefs.get("signup_source", "direct"),
                "utm_source": prefs.get("utm_source"),
                "utm_medium": prefs.get("utm_medium"),
                "utm_campaign": prefs.get("utm_campaign"),
                "referrer": prefs.get("referrer"),
                "email_verified_at": datetime.now(timezone.utc).isoformat(),
                "time_to_verify_seconds": time_to_verify_seconds,
                "plan": user.plan,
            },
            distinct_id=str(user.id),
        )
    except Exception:
        # Best-effort — never block verify on analytics failure
        pass

    # 🆕 Créer une session unique
    session_token = await create_user_session(session, user.id)

    return _session_tokens(user, session_token)


@router.post("/resend-verification", response_model=MessageResponse)
async def resend_verification_endpoint(data: ResendVerificationRequest, session: AsyncSession = Depends(get_session)):
    """Renvoie le code de vérification email"""
    success, message, code = await resend_verification(session, data.email)

    if not success:
        raise HTTPException(status_code=400, detail=message)

    # Envoyer l'email
    if code:
        from .service import get_user_by_email

        user = await get_user_by_email(session, data.email)
        if user:
            await send_verification_email(data.email, code, user.username)

    return MessageResponse(success=True, message="✅ Nouveau code envoyé")


# ═══════════════════════════════════════════════════════════════════════════════
# 🔑 MOT DE PASSE
# ═══════════════════════════════════════════════════════════════════════════════


async def _password_reset_allowed(session: AsyncSession, email: str) -> bool:
    from .service import get_user_by_email

    target = await get_user_by_email(session, (email or "").strip().lower())
    return target is not None and is_private_mode_allowed(target)


@router.post("/forgot-password", response_model=MessageResponse)
async def forgot_password_endpoint(data: ForgotPasswordRequest, session: AsyncSession = Depends(get_session)):
    """Initie la réinitialisation du mot de passe"""
    generic = MessageResponse(success=True, message="✅ Si cet email existe, un lien de réinitialisation a été envoyé")

    # 🔒 Mode privé : seuls les comptes autorisés reçoivent un code (même réponse sinon).
    if _core_config.is_private_mode() and not await _password_reset_allowed(session, data.email):
        return generic

    success, message, code = await initiate_password_reset(session, data.email)

    # Envoyer l'email si on a un code
    if code:
        await send_password_reset_email(data.email, code)

    # Toujours retourner succès (ne pas révéler si l'email existe)
    return MessageResponse(success=True, message="✅ Si cet email existe, un lien de réinitialisation a été envoyé")


@router.post("/reset-password", response_model=MessageResponse)
async def reset_password_endpoint(data: ResetPasswordRequest, session: AsyncSession = Depends(get_session)):
    """Réinitialise le mot de passe avec le code (ferme toutes les sessions du compte)."""
    # 🔒 Mode privé : un compte non autorisé ne peut pas changer son mot de passe.
    if _core_config.is_private_mode() and not await _password_reset_allowed(session, data.email):
        raise HTTPException(status_code=400, detail="❌ Code invalide")

    success, message = await reset_password(session, data.email, data.code, data.new_password)

    if not success:
        raise HTTPException(status_code=400, detail=message)

    # Audit log RGPD — user_id absent (flow anonyme), email dans details.
    await log_audit(session, action="password.reset", details={"email": data.email})
    await session.commit()

    return MessageResponse(success=True, message=message)


# TODO Wave 1 Step 3 : add Depends(require_recent_reauth("change-password")) when frontend wires the X-Reauth-Token header
@router.post("/change-password", response_model=MessageResponse)
async def change_password_endpoint(
    data: ChangePasswordRequest, current_user=Depends(get_current_user), session: AsyncSession = Depends(get_session)
):
    """Change le mot de passe de l'utilisateur connecté"""
    success, message = await change_password(session, current_user.id, data.current_password, data.new_password)

    if not success:
        raise HTTPException(status_code=400, detail=message)

    await log_audit(session, action="password.changed", user_id=current_user.id)
    await session.commit()

    return MessageResponse(success=True, message=message)


# ═══════════════════════════════════════════════════════════════════════════════
# 👤 PROFIL UTILISATEUR
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("/me/export")
async def export_my_data(
    request: Request,
    current_user=Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """RGPD Article 20 — Export de toutes les données personnelles en ZIP.

    Returns a ZIP archive (user.json + analyses.json + chats.json +
    transactions.json + audit_logs.json + README.md). The download is
    audit-logged.
    """
    from auth.export import build_user_export_zip

    zip_bytes = await build_user_export_zip(session, current_user)

    await log_audit(
        session,
        action="data.exported",
        user_id=current_user.id,
        request=request,
        details={"size_bytes": len(zip_bytes)},
    )
    await session.commit()

    today = datetime.now(timezone.utc).strftime("%Y%m%d")
    filename = f"deepsight-export-{current_user.id}-{today}.zip"
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/me", response_model=UserResponse)
async def get_me(current_user=Depends(get_current_user)):
    """Retourne les informations de l'utilisateur connecté"""
    from core.config import ADMIN_CONFIG
    from billing.plan_config import get_limits

    # Déterminer si l'utilisateur est admin (par email ou flag DB)
    admin_email = ADMIN_CONFIG.get("ADMIN_EMAIL", "").lower()
    is_admin = current_user.is_admin or (current_user.email.lower() == admin_email)

    # Récupérer les crédits mensuels du plan
    plan = current_user.plan or "free"
    plan_limits = get_limits(plan)
    credits_monthly = plan_limits.get("monthly_credits", 0)

    # Créer une copie avec is_admin mis à jour
    user_data = {
        "id": current_user.id,
        "username": current_user.username,
        "email": current_user.email,
        "email_verified": current_user.email_verified,
        "plan": current_user.plan,
        "credits": current_user.credits,
        "credits_monthly": credits_monthly,  # Nouveau champ !
        "is_admin": is_admin,  # Dynamique !
        "avatar_url": current_user.avatar_url,
        "default_lang": current_user.default_lang,
        "default_mode": current_user.default_mode,
        "default_model": current_user.default_model,
        "total_videos": current_user.total_videos,
        "total_words": current_user.total_words,
        "total_playlists": current_user.total_playlists,
        "created_at": current_user.created_at,
        # Ambient Lighting v3 + future feature flags. `or {}` garantit que le
        # frontend ne reçoit jamais null (default = empty dict côté client).
        "preferences": getattr(current_user, "preferences", None) or {},
    }

    return UserResponse(**user_data)


@router.get("/quota", response_model=QuotaResponse)
async def get_quota(current_user=Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    """Retourne les quotas de l'utilisateur"""
    quota = await get_user_quota(session, current_user.id)
    return QuotaResponse(**quota)


@router.get("/limits")
async def get_plan_limits(current_user=Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    """
    🎫 Retourne le statut complet des limites pour l'utilisateur.

    Inclut:
    - Limites quotidiennes d'analyses (utilisées/max)
    - Crédits restants
    - Features bloquées
    - Suggestion d'upgrade

    Utile pour afficher les alertes d'upgrade dans l'interface.
    """
    from core.plan_limits import get_user_limits_status

    lang = current_user.default_lang or "fr"
    limits_status = await get_user_limits_status(session, current_user, lang)

    return limits_status


@router.put("/preferences", response_model=MessageResponse)
async def update_preferences(
    data: UpdatePreferencesRequest, current_user=Depends(get_current_user), session: AsyncSession = Depends(get_session)
):
    """Met à jour les préférences utilisateur.

    - Champs scalaires (`default_lang`, `default_mode`, `default_model`) → colonnes dédiées.
    - `ambient_lighting_enabled` (bool) → persisté dans `User.preferences` JSON.
    - `extra_preferences` (dict arbitraire) → mergé non-destructivement dans
      `User.preferences` JSON — permet aux clients d'ajouter des prefs UI
      futures sans nouvelle migration.
    """
    success = await update_user_preferences(
        session,
        current_user.id,
        default_lang=data.default_lang,
        default_mode=data.default_mode,
        default_model=data.default_model,
        ambient_lighting_enabled=data.ambient_lighting_enabled,
        extra_preferences=data.extra_preferences,
    )

    if not success:
        raise HTTPException(status_code=400, detail="Erreur mise à jour")

    return MessageResponse(success=True, message="✅ Préférences mises à jour")


# ═══════════════════════════════════════════════════════════════════════════════
# 🔐 GOOGLE OAUTH
# ═══════════════════════════════════════════════════════════════════════════════


def _oauth_redirect(url: str, provider: str) -> RedirectResponse:
    """Redirection de fin de flux OAuth : les cookies du flux ne servent qu'une fois."""
    response = RedirectResponse(url=url, status_code=302)
    clear_state_cookie(response, provider)
    clear_mobile_cookie(response, provider)
    return response


def _oauth_error(code: str, provider: str, mobile_challenge: Optional[str] = None) -> RedirectResponse:
    # `code` vient toujours d'une liste fixe : jamais d'un paramètre reçu.
    if mobile_challenge:
        return _oauth_redirect(mobile_redirect_url(error=code), provider)
    return _oauth_redirect(f"{FRONTEND_URL}/login?error={code}", provider)


def _oauth_success(user, session_token: Optional[str], provider: str, mobile_challenge: Optional[str]):
    """Fin de flux réussie : jetons pour le site, code à usage unique pour l'app.

    Compte avec 2FA : l'app reçoit quand même son code (POST /oauth/exchange
    rend alors le défi mfa_required) ; le site est renvoyé sur
    /login?mfa_token=… pour saisir le code.
    """
    if mobile_challenge:
        login_code = create_login_code(
            user_id=user.id,
            session_token=session_token,
            code_challenge=mobile_challenge,
            provider=provider,
        )
        return _oauth_redirect(mobile_redirect_url(login_code=login_code), provider)

    if two_factor.is_enabled(user):
        mfa_token = two_factor.create_mfa_token(user.id)
        return _oauth_redirect(f"{FRONTEND_URL}/login?mfa_token={mfa_token}", provider)

    access_token = create_access_token(user.id, user.is_admin, session_token)
    refresh_token = create_refresh_token(user.id, session_token)
    # Jetons masqués dans les logs Caddy (voir deploy/vps/caddy/Caddyfile)
    return _oauth_redirect(
        f"{FRONTEND_URL}/auth/callback?access_token={access_token}&refresh_token={refresh_token}", provider
    )


def _oauth_start_error(code: str, mobile: bool, redirect: bool, status: int, detail: str):
    """Échec au départ du flux : retour vers l'app, vers le site, ou erreur JSON."""
    if redirect:
        url = mobile_redirect_url(error=code) if mobile else f"{FRONTEND_URL}/login?error={code}"
        return RedirectResponse(url=url)
    raise HTTPException(status_code=status, detail=detail)


def _oauth_start(provider: str, auth_url: str, state: str, redirect: bool, mobile_challenge: Optional[str]):
    """Redirige vers le fournisseur et dépose les cookies propres à ce navigateur."""
    if redirect:
        response = RedirectResponse(url=auth_url, status_code=302)
    else:
        response = JSONResponse(AuthUrlResponse(auth_url=auth_url).model_dump())
    attach_state_cookie(response, provider, state)
    if mobile_challenge:
        attach_mobile_cookie(response, provider, mobile_challenge)
    else:
        # Une connexion web lancée après une connexion mobile abandonnée dans le
        # même navigateur (Safari partage ses cookies avec l'app) reste web.
        clear_mobile_cookie(response, provider)
    return response


@router.get("/google/login")
async def google_login(
    redirect: bool = Query(default=False),
    client: Optional[str] = Query(default=None, pattern="^(web|mobile)$"),
    code_challenge: Optional[str] = Query(default=None, max_length=128),
):
    """Retourne l'URL d'authentification Google ou redirige directement.

    Le state envoyé à Google est aussi déposé dans un cookie (voir
    auth/oauth_state.py) : le web passe par ?redirect=true. L'app mobile
    ajoute client=mobile et son challenge PKCE (voir auth/mobile_oauth.py).
    """
    mobile = client == "mobile"
    if mobile and not is_valid_code_challenge(code_challenge):
        return _oauth_start_error("invalid_request", True, redirect, 400, "code_challenge PKCE (S256) requis")

    if not GOOGLE_OAUTH_CONFIG.get("ENABLED"):
        return _oauth_start_error("oauth_disabled", mobile, redirect, 400, "Google OAuth non activé")

    state = new_state()
    auth_url = get_google_auth_url(state)

    if not auth_url:
        return _oauth_start_error("oauth_config", mobile, redirect, 500, "Erreur configuration OAuth")

    return _oauth_start("google", auth_url, state, redirect, code_challenge if mobile else None)


@router.get("/google/callback")
async def google_callback(
    request: Request,
    code: Optional[str] = None,
    state: Optional[str] = None,
    error: Optional[str] = None,
    session: AsyncSession = Depends(get_session),
):
    """
    Callback Google OAuth.
    Redirige vers le frontend avec les tokens, ou vers l'app avec un code à usage unique.
    🆕 Crée une session unique.
    """
    mobile = mobile_code_challenge(request, "google")

    # Gestion des erreurs Google (annulation par l'utilisateur, etc.)
    if error:
        return _oauth_error("access_denied" if error == "access_denied" else "auth_failed", "google", mobile)

    # 🔒 Le retour doit venir du navigateur qui a lancé la connexion (anti login CSRF)
    if not state_matches(request, "google", state):
        return _oauth_error("invalid_state", "google", mobile)

    if not code:
        return _oauth_error("no_code", "google", mobile)

    # Échanger le code contre un token
    token_data = await exchange_google_code(code)

    if not token_data or "access_token" not in token_data:
        return _oauth_error("token_exchange_failed", "google", mobile)

    # Récupérer les infos utilisateur
    google_user = await get_google_user_info(token_data["access_token"])

    if not google_user:
        return _oauth_error("userinfo_failed", "google", mobile)

    # Une adresse Google non vérifiée ne doit jamais se rattacher à un compte existant.
    if google_user.get("verified_email") is False:
        return _oauth_error("auth_failed", "google", mobile)

    # 🔒 Mode privé — refus AVANT toute écriture (ni création, ni rattachement).
    if await _private_mode_refuses_sign_in(
        session,
        email=google_user.get("email"),
        provider_column=_google_id_column(),
        provider_value=google_user.get("id"),
    ):
        return _oauth_error("private_mode", "google", mobile)

    # Créer ou connecter l'utilisateur (avec session unique)
    try:
        success, user, message, session_token = await login_or_register_google_user(session, google_user)
    except Exception as e:
        import logging

        logging.getLogger(__name__).error(f"Google OAuth DB error: {e}")
        return _oauth_error("database_error", "google", mobile)

    if not success or not user:
        return _oauth_error("auth_failed", "google", mobile)

    # 🔒 Mode privé — seul l'admin/allowlist peut se connecter (redirection, pas de token).
    if _core_config.is_private_mode() and not is_private_mode_allowed(user):
        return _oauth_error("private_mode", "google", mobile)

    # Jetons (site), code à usage unique (app), ou étape 2FA
    return _oauth_success(user, session_token, "google", mobile)


@router.post("/google/callback", response_model=TokenResponse)
async def google_callback_post(
    request: Request, data: GoogleCallbackRequest, session: AsyncSession = Depends(get_session)
):
    """
    Callback Google OAuth (POST alternative).
    Pour les SPAs qui préfèrent gérer le callback côté client.
    🆕 Crée une session unique.
    """
    # 🔒 Même contrôle que le callback GET : le state doit être celui de ce navigateur.
    if not state_matches(request, "google", data.state):
        raise HTTPException(status_code=400, detail="Invalid OAuth state")

    # Échanger le code
    token_data = await exchange_google_code(data.code)

    if not token_data or "access_token" not in token_data:
        raise HTTPException(status_code=400, detail="Token exchange failed")

    # Récupérer les infos utilisateur
    google_user = await get_google_user_info(token_data["access_token"])

    if not google_user:
        raise HTTPException(status_code=400, detail="Could not get user info")

    if google_user.get("verified_email") is False:
        raise HTTPException(status_code=401, detail="Google email not verified")

    # 🔒 Mode privé — refus AVANT toute écriture (ni création, ni rattachement).
    if await _private_mode_refuses_sign_in(
        session,
        email=google_user.get("email"),
        provider_column=_google_id_column(),
        provider_value=google_user.get("id"),
    ):
        enforce_private_mode(None)

    # Créer ou connecter (avec session unique)
    try:
        success, user, message, session_token = await login_or_register_google_user(session, google_user)
    except Exception as e:
        import logging

        logging.getLogger(__name__).error(f"Google OAuth DB error: {e}")
        raise HTTPException(status_code=503, detail="Database temporarily unavailable. Please try again.")

    if not success or not user:
        raise HTTPException(status_code=400, detail=message)

    # 🔒 Mode privé (seul l'admin obtient des jetons) + 2FA si activée.
    return _session_tokens(user, session_token)


@router.post("/google/token", response_model=TokenResponse)
async def google_token_login(data: GoogleMobileTokenRequest, session: AsyncSession = Depends(get_session)):
    """
    Google OAuth mobile — vérifie un `id_token` Google (JWT signé) et retourne
    nos propres JWT (access_token + refresh_token).

    Flow côté mobile (Expo + @react-native-google-signin/google-signin):
      1. Mobile appelle GoogleSignin.signIn() → reçoit un `id_token` JWT.
      2. Mobile envoie cet `id_token` à ce endpoint.
      3. Backend vérifie la signature + audience via `google.oauth2.id_token`.
      4. Backend lookup/crée l'utilisateur, génère JWT, retourne TokenResponse.

    Réponse identique à POST /login pour réutiliser le flow mobile.
    """
    import logging

    log = logging.getLogger(__name__)

    # 1. Vérifier cryptographiquement l'id_token avec Google
    claims = verify_google_id_token(data.id_token, client_platform=data.client_platform)
    if not claims:
        log.warning(f"Google mobile login: invalid id_token (platform={data.client_platform})")
        raise HTTPException(status_code=401, detail="Invalid Google ID token")

    # 2. Extraire les claims essentiels
    google_sub = claims.get("sub")
    email = (claims.get("email") or "").lower().strip()
    email_verified = bool(claims.get("email_verified", False))
    name = claims.get("name") or (email.split("@")[0] if email else "")
    picture = claims.get("picture")

    if not google_sub or not email:
        log.warning("Google mobile login: id_token missing sub or email claim")
        raise HTTPException(status_code=401, detail="Invalid Google ID token payload")

    if not email_verified:
        log.warning(f"Google mobile login: email not verified for {email}")
        raise HTTPException(status_code=401, detail="Google email not verified")

    # 3. Construire la structure google_user attendue par login_or_register_google_user
    #    (qui utilise la clé "id" pour le google_id, pas "sub")
    google_user = {
        "id": google_sub,
        "email": email,
        "name": name,
        "picture": picture,
        "verified_email": email_verified,
    }

    # 🔒 Mode privé — refus AVANT toute écriture (ni création, ni rattachement).
    if await _private_mode_refuses_sign_in(
        session, email=email, provider_column=_google_id_column(), provider_value=google_sub
    ):
        enforce_private_mode(None)

    # 4. Login ou création avec merge par email (comportement existant)
    try:
        success, user, message, session_token = await login_or_register_google_user(
            session, google_user, auto_create=data.auto_create
        )
    except Exception as e:
        log.error(f"Google mobile login DB error for {email}: {e}")
        raise HTTPException(status_code=503, detail="Database temporarily unavailable. Please try again.")

    # Cas silent auto-login extension: user inexistant et auto_create=False
    # → retourner 404 avec les claims Google pour redirect signup pré-rempli.
    if not success and message == "NOT_REGISTERED":
        log.info(
            f"Google silent login: no DeepSight account for {email} (platform={data.client_platform}) → redirect signup"
        )
        raise HTTPException(
            status_code=404,
            detail={
                "code": "user_not_registered",
                "email": email,
                "name": name,
                "picture": picture,
            },
        )

    if not success or not user:
        log.warning(f"Google mobile login failed for {email}: {message}")
        raise HTTPException(status_code=400, detail=message)

    # 5. Nos JWT — mode privé (seul l'admin) + 2FA si activée
    tokens = _session_tokens(user, session_token)

    log.info(
        f"Google mobile login success: user_id={user.id} email={email} "
        f"google_id={google_sub} platform={data.client_platform} "
        f"device={data.device_name or 'unknown'}"
    )

    return tokens


# ═══════════════════════════════════════════════════════════════════════════════
# 📘 FACEBOOK LOGIN — flow serveur (voir auth/facebook.py)
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("/facebook/login")
async def facebook_login(
    redirect: bool = Query(default=False),
    client: Optional[str] = Query(default=None, pattern="^(web|mobile)$"),
    code_challenge: Optional[str] = Query(default=None, max_length=128),
):
    """Démarre Facebook Login : redirection (web, app) ou URL en JSON (test de disponibilité)."""
    mobile = client == "mobile"
    if mobile and not is_valid_code_challenge(code_challenge):
        return _oauth_start_error("invalid_request", True, redirect, 400, "code_challenge PKCE (S256) requis")

    if not is_facebook_login_enabled():
        return _oauth_start_error("oauth_disabled", mobile, redirect, 400, "Facebook Login non activé")

    state = new_state()
    return _oauth_start("facebook", facebook_auth_url(state), state, redirect, code_challenge if mobile else None)


@router.get("/facebook/callback")
async def facebook_callback(
    request: Request,
    code: Optional[str] = None,
    state: Optional[str] = None,
    error: Optional[str] = None,
    session: AsyncSession = Depends(get_session),
):
    """Retour de Facebook : vérifie le state, échange le code, connecte ou crée le compte."""
    mobile = mobile_code_challenge(request, "facebook")

    if not is_facebook_login_enabled():
        return _oauth_error("oauth_disabled", "facebook", mobile)

    # Annulation sur la boîte de dialogue Facebook (error=access_denied)
    if error:
        return _oauth_error("access_denied" if error == "access_denied" else "auth_failed", "facebook", mobile)

    # 🔒 Le retour doit venir du navigateur qui a lancé la connexion (anti login CSRF)
    if not state_matches(request, "facebook", state):
        return _oauth_error("invalid_state", "facebook", mobile)

    if not code:
        return _oauth_error("no_code", "facebook", mobile)

    facebook_token = await exchange_facebook_code(code)
    if not facebook_token:
        return _oauth_error("token_exchange_failed", "facebook", mobile)

    facebook_user = await get_facebook_user(facebook_token)
    if not facebook_user:
        return _oauth_error("userinfo_failed", "facebook", mobile)

    try:
        user, issue, session_token = await login_or_register_facebook_user(session, facebook_user)
    except Exception as e:
        import logging

        logging.getLogger(__name__).error(f"Facebook Login DB error: {type(e).__name__}: {e}")
        return _oauth_error("database_error", "facebook", mobile)

    if user is None or not session_token:
        return _oauth_error(issue if user is None else "auth_failed", "facebook", mobile)

    # Jetons (site), code à usage unique (app), ou étape 2FA
    return _oauth_success(user, session_token, "facebook", mobile)


# ═══════════════════════════════════════════════════════════════════════════════
# 📱 APP MOBILE — échange du code de connexion, fournisseurs disponibles
# ═══════════════════════════════════════════════════════════════════════════════


@router.post("/oauth/exchange", response_model=TokenResponse)
async def oauth_exchange(data: OAuthExchangeRequest, session: AsyncSession = Depends(get_session)):
    """Échange le code reçu par l'app (deepsight://oauth-callback) contre ses jetons.

    Le code n'est valable que 2 minutes, une seule fois, et seulement avec le
    `code_verifier` PKCE de l'app qui a lancé la connexion (auth/mobile_oauth.py).
    """
    invalid = HTTPException(
        status_code=400,
        detail={"code": "invalid_login_code", "message": "Connexion expirée ou déjà utilisée. Réessayez."},
    )
    payload = await consume_login_code(data.login_code, data.code_verifier)
    if not payload:
        raise invalid
    try:
        user_id = int(payload["sub"])
    except (TypeError, ValueError):
        raise invalid
    user = await get_user_by_id(session, user_id)
    if not user:
        raise invalid

    # 🔒 Mode privé revérifié au moment de délivrer les jetons, et 2FA : un
    # compte qui l'a activée reçoit le défi mfa_required à la place des jetons.
    return _session_tokens(user, payload.get("ses"))


@router.get("/providers")
async def auth_providers():
    """Connexions sociales que l'API sait traiter : l'app n'affiche que celles-ci.

    `apple` = Sign in with Apple natif sur iPhone (id_token dont l'audience est
    le bundle iOS).
    """
    return {
        "google": bool(
            GOOGLE_OAUTH_CONFIG.get("ENABLED")
            and GOOGLE_OAUTH_CONFIG.get("CLIENT_ID")
            and GOOGLE_OAUTH_CONFIG.get("CLIENT_SECRET")
        ),
        "facebook": is_facebook_login_enabled(),
        "apple": bool(APPLE_OAUTH_CONFIG.get("ENABLED") and APPLE_OAUTH_CONFIG.get("BUNDLE_ID")),
    }


# ═══════════════════════════════════════════════════════════════════════════════
# 🍎 SIGN IN WITH APPLE
# ═══════════════════════════════════════════════════════════════════════════════


@router.post("/apple/token", response_model=TokenResponse)
async def apple_token_login(data: AppleMobileTokenRequest, session: AsyncSession = Depends(get_session)):
    """
    Sign in with Apple — verifie un `id_token` Apple (JWT signe RS256) et retourne
    nos propres JWT (access_token + refresh_token).

    Flow client (toutes plateformes) :
      - Web : AppleID.auth.signIn() en popup → recoit `authorization.id_token` + `user` (first login only)
      - iOS : expo-apple-authentication.signInAsync() → recoit `identityToken` + `fullName/email` (first login only)
      - Extension : ouvre tab web Sign in with Apple, recupere id_token via redirect handler

    Apple ne renvoie full_name QU'AU PREMIER LOGIN : le client le transmet alors
    (`data.full_name`). L'adresse e-mail, elle, ne vient que de l'id_token signé
    par Apple (sinon le compte est créé avec une adresse Private Relay générique).

    Reponse identique a POST /login pour reutiliser le flow standard.
    """
    import logging

    log = logging.getLogger(__name__)

    if not APPLE_OAUTH_CONFIG.get("ENABLED"):
        log.warning("Apple Sign In disabled (APPLE_OAUTH_ENABLED=false)")
        raise HTTPException(status_code=400, detail="Sign in with Apple non activé")

    # 1. Verifier cryptographiquement l'id_token avec Apple
    claims = await verify_apple_id_token(data.id_token, client_platform=data.client_platform)
    if not claims:
        log.warning(f"Apple login: invalid id_token (platform={data.client_platform})")
        raise HTTPException(status_code=401, detail="Invalid Apple ID token")

    # 2. Extraire les claims essentiels
    apple_sub = claims.get("sub")
    # 🔒 Seule l'adresse signée par Apple sert à retrouver, lier ou créer un compte.
    # `data.email` vient de l'app sans preuve : s'en servir permettrait de se
    # connecter au compte d'un autre (et même au compte admin) avec son propre
    # identifiant Apple. Il est ignoré.
    token_email = (claims.get("email") or "").lower().strip()
    email = token_email or None

    if not apple_sub:
        log.warning("Apple login: id_token missing 'sub' claim")
        raise HTTPException(status_code=401, detail="Invalid Apple ID token payload")

    # 🔒 Mode privé : aucun compte créé ; un compte existant doit être autorisé,
    # et le refus tombe AVANT toute écriture (pas de rattachement d'apple_sub).
    private_mode = _core_config.is_private_mode()
    from db.database import User as _User

    if await _private_mode_refuses_sign_in(
        session, email=email, provider_column=_User.apple_sub, provider_value=apple_sub
    ):
        enforce_private_mode(None)

    # 3. Login ou creation
    try:
        success, user, message, session_token = await login_or_register_apple_user(
            session,
            apple_sub=apple_sub,
            email=email,
            full_name=data.full_name,
            auto_create=data.auto_create and not private_mode,
        )
    except Exception as e:
        log.error(f"Apple login DB error for sub={apple_sub[:8]}***: {e}")
        raise HTTPException(status_code=503, detail="Database temporarily unavailable. Please try again.")

    # Cas silent flow : user inexistant et auto_create=False
    if not success and message == "NOT_REGISTERED":
        if private_mode:
            enforce_private_mode(None)
        log.info(f"Apple login: no DeepSight account for sub={apple_sub[:8]}*** → redirect signup")
        raise HTTPException(
            status_code=404,
            detail={
                "code": "user_not_registered",
                "email": email,
                "full_name": data.full_name,
            },
        )

    if not success or not user:
        log.warning(f"Apple login failed: {message}")
        raise HTTPException(status_code=400, detail=message)

    # 4. Nos JWT — mode privé (seul l'admin) + 2FA si activée
    tokens = _session_tokens(user, session_token)

    log.info(
        f"Apple login success: user_id={user.id} apple_sub={apple_sub[:8]}*** "
        f"platform={data.client_platform} device={data.device_name or 'unknown'}"
    )

    return tokens


# Alias POST /apple/callback → meme handler. Le SDK web AppleID.auth.js peut
# rediriger soit en popup (id_token direct) soit en redirect (avec code), mais
# DeepSight utilise le mode popup, donc /apple/callback recoit aussi un id_token.
@router.post("/apple/callback", response_model=TokenResponse)
async def apple_callback_post(data: AppleMobileTokenRequest, session: AsyncSession = Depends(get_session)):
    """Alias POST de /apple/token pour rester aligne avec /google/callback (web SPA)."""
    return await apple_token_login(data, session)


# ═══════════════════════════════════════════════════════════════════════════════
# 🔐 AUTH V2 — Sessions multi-device + Re-auth scopé (Wave 1 Step 3, 2026-05-21)
# ═══════════════════════════════════════════════════════════════════════════════
# Spec : 01-Projects/DeepSight/Specs/2026-05-21-auth-v2-complet-design.md §4.4 + §4.6.
#
# Endpoints :
#   GET    /api/auth/sessions       → liste les sessions actives (page Settings)
#   DELETE /api/auth/sessions/{id}  → révoque une session spécifique
#   DELETE /api/auth/sessions       → révoque toutes les autres sessions
#   POST   /api/auth/reauth         → émet un reauth_token scopé (5 min)


@router.get("/sessions", response_model=list[UserSessionResponse])
async def list_active_sessions(
    current_user=Depends(get_current_user),
    current_token_payload: dict = Depends(get_current_token_payload),
    session: AsyncSession = Depends(get_session),
):
    """Liste les sessions actives de l'utilisateur (non révoquées, non expirées).

    La session associée au JWT courant est marquée `current=True` via comparaison
    avec le `jti` du token V2. Pour les tokens legacy (V1, sans `jti`), aucune
    session n'est marquée current (false par défaut).
    """
    sessions = await list_user_sessions(session, current_user.id)
    current_jti = current_token_payload.get("jti")  # None pour les tokens legacy V1
    return [
        UserSessionResponse(
            id=s.id,
            device_label=s.device_label,
            ip_hash=s.ip_hash,
            user_agent=s.user_agent,
            last_seen_at=s.last_seen_at,
            created_at=s.issued_at,
            current=(s.id == current_jti),
        )
        for s in sessions
    ]


@router.delete("/sessions/{session_id}", response_model=MessageResponse)
async def revoke_session_by_id(
    session_id: str,
    current_user=Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Révoque une session spécifique par UUID.

    Security : `revoke_session_v2` vérifie déjà que la session appartient au
    user qui demande la révocation — empêche un user A de révoquer une session
    d'un user B par énumération d'UUIDs.
    """
    ok = await revoke_session_v2(session, session_id, current_user.id)
    if not ok:
        raise HTTPException(status_code=404, detail="Session not found or already revoked")
    await log_audit(
        session,
        action="session.revoked",
        user_id=current_user.id,
        details={"session_id": session_id, "scope": "single"},
    )
    await session.commit()
    return MessageResponse(success=True, message="✅ Session révoquée")


@router.delete("/sessions", response_model=MessageResponse)
async def revoke_all_other_sessions(
    current_user=Depends(get_current_user),
    current_token_payload: dict = Depends(get_current_token_payload),
    session: AsyncSession = Depends(get_session),
):
    """Révoque toutes les sessions de l'utilisateur SAUF celle du JWT courant.

    Comportement « Sign out everywhere else » de la page Settings. Pour les
    tokens legacy V1 (sans `jti`), toutes les sessions V2 sont révoquées.
    """
    current_jti = current_token_payload.get("jti")
    sessions = await list_user_sessions(session, current_user.id)
    revoked_count = 0
    for s in sessions:
        if s.id == current_jti:
            continue
        if await revoke_session_v2(session, s.id, current_user.id):
            revoked_count += 1
    await log_audit(
        session,
        action="session.revoked",
        user_id=current_user.id,
        details={"scope": "all_other", "revoked_count": revoked_count},
    )
    await session.commit()
    return MessageResponse(success=True, message=f"✅ {revoked_count} sessions révoquées")


@router.post("/reauth", response_model=ReauthResponse)
async def reauth(
    data: ReauthRequest,
    request: Request,
    current_user=Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Re-vérifie le mot de passe et émet un reauth_token scopé pour une action sensible.

    Spec : §4.6 — JWT 5 min, scope=reauth, aud=<audience>. Le client doit
    re-fournir ce token dans `X-Reauth-Token: <jwt>` lors de l'appel à
    l'endpoint sensible (via `Depends(require_recent_reauth(audience))`).
    """
    # Verify password (réutilise verify_password de db.database — supporte
    # bcrypt et legacy SHA256 cf migration auto au login).
    if not current_user.password_hash or not verify_password(data.password, current_user.password_hash):
        # Audit log SECURITY pour détection de brute-force.
        # Wave 1 Step 6 (2026-05-21) — action name `auth.reauth_failed_wrong_password`
        # explicite pour query/alerting facile côté observability (Sentry rule sur
        # repeated entries pour le même user_id en <5 min).
        # Article 30 RGPD — traçabilité des tentatives de re-authentification.
        await log_audit(
            session,
            action="auth.reauth_failed_wrong_password",
            user_id=current_user.id,
            request=request,
            details={"reason": "wrong_password", "audience": data.audience},
        )
        await session.commit()
        raise HTTPException(status_code=401, detail="REAUTH_WRONG_PASSWORD")

    # Émet JWT 5 min — scope=reauth + aud=audience (validé par require_recent_reauth)
    expires_in = 5 * 60  # 300s
    now = datetime.now(timezone.utc)
    expire_at = now + timedelta(seconds=expires_in)
    payload = {
        "sub": str(current_user.id),
        "scope": "reauth",
        "aud": data.audience,
        "iat": now,
        "exp": expire_at,
    }
    reauth_token = jwt.encode(
        payload,
        _core_config.JWT_CONFIG["SECRET_KEY"],
        algorithm=_core_config.JWT_CONFIG["ALGORITHM"],
    )

    await log_audit(
        session,
        action="auth.reauth_success",
        user_id=current_user.id,
        request=request,
        details={"audience": data.audience, "expires_in": expires_in},
    )
    await session.commit()

    return ReauthResponse(reauth_token=reauth_token, expires_in=expires_in)


# ═══════════════════════════════════════════════════════════════════════════════
# 🦊 GITLAB OAUTH (Désactivé - fonctionnalité non implémentée)
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("/gitlab/login", response_model=AuthUrlResponse)
async def gitlab_login():
    """GitLab OAuth non implémenté"""
    raise HTTPException(status_code=501, detail="GitLab OAuth non implémenté")


@router.get("/gitlab/callback")
async def gitlab_callback(
    code: Optional[str] = None,
    state: Optional[str] = None,
    error: Optional[str] = None,
    session: AsyncSession = Depends(get_session),
):
    """GitLab OAuth callback non implémenté"""
    return RedirectResponse(url=f"{FRONTEND_URL}/login?error=gitlab_not_implemented", status_code=302)
