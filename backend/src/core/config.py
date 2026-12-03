"""
CONFIGURATION CENTRALE — Deep Sight API
v4.0 — Pydantic Settings + Production Guards

DOIT RESTER SYNCHRONISE AVEC:
- Frontend: src/config/planPrivileges.ts
- Frontend: src/pages/UpgradePage.tsx
"""

import os
import sys
from typing import Dict, Any, Optional

from pydantic_settings import BaseSettings
from pydantic import Field, model_validator
from core.logging import logger
from core.subprocessors import (
    enforce_on_environ as _enforce_subprocessors_on_environ,
    enforce_on_settings as _enforce_subprocessors_on_settings,
)


# =============================================================================
# PYDANTIC SETTINGS — Validated env vars
# =============================================================================


class _DeepSightSettings(BaseSettings):
    """Validated environment configuration. Refuses to start with insecure
    defaults in production."""

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8", "extra": "ignore"}

    # -- Environment --
    ENV: str = "development"
    RAILWAY_ENVIRONMENT: Optional[str] = None
    DATABASE_PATH: str = ""
    APP_URL: str = "http://localhost:8000"
    FRONTEND_URL: str = "http://localhost:5173"
    API_PUBLIC_URL: str = "https://api.deepsightsynthesis.com"
    CUSTOM_DOMAIN: str = ""
    PORT: int = 8000

    # -- Admin --
    ADMIN_USERNAME: str = "admin"
    ADMIN_EMAIL: str = "admin@example.com"
    ADMIN_PASSWORD: str = ""
    ADMIN_SECRET_KEY: str = ""

    # -- JWT --
    JWT_SECRET_KEY: str = ""

    # -- API Keys --
    MISTRAL_API_KEY: str = ""
    SUPADATA_API_KEY: str = ""
    PERPLEXITY_API_KEY: str = ""
    BRAVE_SEARCH_API_KEY: str = ""
    OPENAI_API_KEY: str = ""
    GROQ_API_KEY: str = ""
    DEEPGRAM_API_KEY: str = ""
    ASSEMBLYAI_API_KEY: str = ""
    SEMANTIC_SCHOLAR_API_KEY: str = ""
    # OpenAlex : clé gratuite (openalex.org/settings/api), obligatoire depuis le
    # 13/02/2026. Le compte gratuit donne 1 $ d'usage par jour (~1000 recherches).
    OPENALEX_API_KEY: str = ""
    FAL_API_KEY: str = ""
    TOGETHER_API_KEY: str = ""
    MISTRAL_IMAGE_AGENT_ID: str = ""  # Mistral Agents API — DeepSight Art Director
    MISTRAL_ANALYST_AGENT_ID: str = ""  # Mistral Agents API — DeepSight Analyst (web search)
    GEMINI_API_KEY: str = ""  # Google AI Studio — Gemini 3 Pro Image (Nano Banana Pro) pour doodles Tuteur
    TUTOR_DOODLE_DAILY_CAP: int = (
        300  # Cap global quotidien images doodle Tuteur (Redis counter, anti-abuse + plafond coût)
    )

    # -- Recherche web : ordre des fournisseurs --
    # True : Brave + synthèse Mistral d'abord (5 $ / 1000 requêtes), puis
    # Perplexity et l'agent web Mistral (30 $ / 1000) si Brave échoue.
    # False : ordre historique, Brave en dernier recours.
    # Sans BRAVE_SEARCH_API_KEY, Brave est simplement sauté.
    WEB_SEARCH_BRAVE_FIRST: bool = True

    # -- Données publiques uniquement (zéro scraping) --
    # Règle produit : DeepSight ne scrape pas. Actif, ce mode coupe tout ce qui
    # extrait des données hors API officielle ou contourne un blocage : replis
    # YouTube/TikTok (Invidious, Piped, Innertube, yt-dlp, téléchargement audio ou
    # vidéo), recherches yt-dlp et tikwm, commentaires, storyboards, pages externes,
    # Google Scholar via Decodo, et le repli par proxy de smart_request. Restent :
    # Supadata et les API officielles (Mistral, Brave, OpenAlex, Crossref, arXiv,
    # Tournesol, oEmbed). Toujours actif en production (voir is_public_data_only).
    PUBLIC_DATA_ONLY: bool = False

    # -- Miro (Débat IA v2 — boards générés sur compte org DeepSight) --
    # Cf. docs/superpowers/specs/2026-05-04-debate-ia-v2.md §7.4.
    # Token admin DeepSight (account-level) — boards créés sur compte org,
    # partagés en read-only via viewLink. v2.1 : OAuth user-level.
    MIRO_API_TOKEN: str = ""

    # -- YouTube Proxy (pour contourner le blocage IP YouTube sur VPS) --
    # Tier 1 — proxy par defaut (rotating Decodo Pay-As-You-Go : nouvelle IP chaque request)
    YOUTUBE_PROXY: str = ""  # ex: socks5://user:pass@host:port ou http://user:pass@host:port
    # Kill switch Google Scholar Phase 4 (spec 2026-05-17 § 10.2). False → Phase 4 skip global.
    SCHOLAR_ENABLED: bool = True
    # Tier 2 — sticky session Decodo (port 10001-10010, IP fixe ~10 min)
    # Utilise pour cohérence cookies session, swap automatique si default cumule trop d'erreurs.
    YOUTUBE_PROXY_STICKY: Optional[str] = None
    # Tier 3 — geo-targeted Decodo (username suffix `-country-XX`)
    YOUTUBE_PROXY_GEO_US: Optional[str] = None
    YOUTUBE_PROXY_GEO_FR: Optional[str] = None
    # Tier 4 — fallback multi-provider (Webshare ou autre), totalement indépendant de Decodo.
    YOUTUBE_PROXY_LEGACY: Optional[str] = None
    # -- Proxy Circuit Breaker (Sprint D — Proxy V2 resilience) --
    # Bascule de tier après N erreurs dans une fenetre glissante de Y secondes ;
    # reset complet apres Z secondes sans erreur. Tunable sans deploy via .env.
    PROXY_CIRCUIT_BREAKER_THRESHOLD: int = 5
    PROXY_CIRCUIT_BREAKER_WINDOW_S: int = 60
    PROXY_CIRCUIT_BREAKER_RESET_S: int = 300

    # -- Decodo Web Scraping API (Phase 0 — distinct from Residential Proxy above) --
    # Tier $49/mois souscrit 2026-05-21. Endpoint: POST scraper-api.decodo.com/v2/scrape.
    # Wrapper code: backend/src/decodo/ + table `decodo_scraping_usage` (Alembic 033).
    # Spec: 01-Projects/DeepSight/Ideas/2026-05-21-decodo-scraping-phase1-quick-wins.md
    # Quotas tier: Standard 98K/mo, Standard+JS 75K/mo, Premium 54K/mo, Premium+JS 39 200/mo.
    DECODO_SCRAPING_API_KEY: str = ""  # "Basic <base64>" — provisioned Hetzner only
    DECODO_SCRAPING_DISABLED: bool = False  # kill-switch (no restart needed)
    # Hard-stop monthly request count. Default 31360 = 80% of Premium+JS 39 200/mo
    # cap. Set to 0 to disable the monthly hard-stop (e.g. dev/staging).
    DECODO_SCRAPING_MAX_MONTHLY_REQ: int = 31360

    # -- Email --
    EMAIL_ENABLED: str = "true"
    RESEND_API_KEY: str = ""
    FROM_EMAIL: str = "noreply@deepsightsynthesis.com"
    FROM_NAME: str = "DeepSight"
    # Resend API rate limit (requests per second, per worker process).
    # 4 workers × 2 req/s = ~8 req/s aggregate, safely under Resend's 10 req/s cap.
    RESEND_RATE_LIMIT_PER_SEC: int = 2

    # -- Quick Voice Call V1 — global kill switch --
    # Set to "true" to refuse all NEW Quick Voice Call streaming sessions (admin
    # bypass still works). Used as an emergency lever if ElevenLabs costs spike
    # or a backend regression slips into prod. Does NOT affect the legacy voice
    # chat (non-streaming) sessions.
    VOICE_CALL_DISABLED: str = "false"

    # -- Visual Analysis — mode ultra opt-in --
    # Set to True to enable the `ultra` visual mode for Expert plan users on
    # very long videos (>2h). Adds ~50% more frames (cap 96 vs 64) and costs
    # 4 credits instead of 3. Decoded with Decodo proxy that bypasses YouTube
    # bot challenge — only useful in environments where storyboard fetch +
    # Mistral Vision are not the bottleneck. Default False (opt-out).
    # Cf. backend/src/videos/visual_integration.py for mode selection logic
    # and audit docs/audits/2026-05-11-visual-analysis-debug.md §6 phase 3.
    VISUAL_ULTRA_ENABLED: bool = False

    # -- Stripe --
    STRIPE_ENABLED: str = "true"
    STRIPE_TEST_MODE: str = "false"
    STRIPE_SECRET_KEY_TEST: str = ""
    STRIPE_SECRET_KEY_LIVE: str = ""
    STRIPE_PUBLISHABLE_KEY_TEST: str = ""
    STRIPE_PUBLISHABLE_KEY_LIVE: str = ""
    STRIPE_WEBHOOK_SECRET: str = ""
    # Pricing v0 LEGACY — conservees pour grandfathering / mapping webhooks
    STRIPE_PRICE_PLUS_TEST: str = ""
    STRIPE_PRICE_PLUS_LIVE: str = ""
    STRIPE_PRICE_PRO_TEST: str = ""  # ⚠ ancien Pro 9.99 € (legacy), pas le nouveau Pro 8.99 €
    STRIPE_PRICE_PRO_LIVE: str = ""

    # Pricing v2 — 4 plans actifs (Pro 8.99 / Expert 19.99) × 2 cycles (8 vars)
    STRIPE_PRICE_PRO_MONTHLY_TEST: str = ""
    STRIPE_PRICE_PRO_MONTHLY_LIVE: str = ""
    STRIPE_PRICE_PRO_YEARLY_TEST: str = ""
    STRIPE_PRICE_PRO_YEARLY_LIVE: str = ""
    STRIPE_PRICE_EXPERT_MONTHLY_TEST: str = ""
    STRIPE_PRICE_EXPERT_MONTHLY_LIVE: str = ""
    STRIPE_PRICE_EXPERT_YEARLY_TEST: str = ""
    STRIPE_PRICE_EXPERT_YEARLY_LIVE: str = ""

    # -- Stripe Tax (TVA EU / VAT MOSS / IOSS) --
    # Toggle automatic_tax on Checkout sessions. Requires Stripe Tax to be
    # ENABLED in the Stripe Dashboard first (Settings -> Tax). If False,
    # checkouts run without tax computation (current legacy behavior).
    # See docs/RUNBOOK.md "Stripe Tax activation" for the rollout playbook.
    STRIPE_AUTOMATIC_TAX_ENABLED: bool = False

    # -- Google OAuth --
    GOOGLE_OAUTH_ENABLED: str = "false"
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = ""
    GOOGLE_IOS_CLIENT_ID: str = ""  # Mobile iOS client ID (fallback: GOOGLE_CLIENT_ID)
    GOOGLE_ANDROID_CLIENT_ID: str = ""  # Mobile Android client ID (fallback: GOOGLE_CLIENT_ID)

    # -- Sign in with Apple --
    # Active la verification des id_token Apple cote serveur. Le flow client (web
    # via AppleID.auth.js + mobile via expo-apple-authentication) envoie un
    # id_token JWT signe RS256, verifie ici contre les JWKs publics Apple.
    # Actif par défaut depuis le 2026-12-01 : l'app iPhone propose Google et
    # Facebook, et l'App Store (règle 4.8) exige alors Sign in with Apple. Le flux
    # natif iOS n'a besoin d'aucun secret, seulement du bundle ID ci-dessous.
    APPLE_OAUTH_ENABLED: str = "true"
    # Service ID (web) — ex: "com.deepsightsynthesis.signin". C'est l'audience
    # attendue par le SDK JS Apple. Apple Developer Console > Certificates > Identifiers > Services IDs.
    APPLE_CLIENT_ID: str = ""
    # Bundle Identifier de l'app iOS : audience de l'id_token retourne par
    # expo-apple-authentication sur iPhone/iPad (mobile/app.json → ios.bundleIdentifier).
    APPLE_BUNDLE_ID: str = "com.deepsight.app"
    # Team ID Apple Developer (10 chars) — visible dans le coin haut droit du compte.
    APPLE_TEAM_ID: str = ""
    # Key ID du Sign in with Apple key (10 chars). Apple Developer Console > Keys.
    APPLE_KEY_ID: str = ""
    # Cle privee ES256 au format PEM (le `.p8` telecharge une seule fois).
    # Stocke en multi-ligne dans .env via guillemets ou en BASE64 (decode automatique).
    APPLE_PRIVATE_KEY: str = ""

    # -- Facebook Login --
    # Flow serveur (code OAuth) : /api/auth/facebook/login → Facebook →
    # /api/auth/facebook/callback. App Meta : developers.facebook.com → app DeepSight.
    FACEBOOK_OAUTH_ENABLED: str = "false"
    FACEBOOK_APP_ID: str = ""
    FACEBOOK_APP_SECRET: str = ""
    FACEBOOK_REDIRECT_URI: str = ""  # défaut : {APP_URL}/api/auth/facebook/callback
    FACEBOOK_GRAPH_VERSION: str = "v27.0"

    # -- CRON --
    CRON_SECRET: str = ""

    # -- Monitoring --
    SENTRY_DSN: str = ""
    LOG_LEVEL: str = "INFO"
    LOG_FORMAT: str = "json"
    VERBOSE_LOGGING: str = "false"
    HEALTH_CHECK_SECRET: str = ""

    # -- Centralized logs (Axiom.co) --
    # When AXIOM_TOKEN + AXIOM_DATASET_NAME are both set, every backend log line
    # is shipped (async, non-blocking, drop-on-error) to the Axiom dataset.
    # If either is empty the handler becomes a no-op — no thread, no HTTP call,
    # no overhead. See backend/src/core/axiom_handler.py and
    # docs/RUNBOOK.md §16 for activation details.
    AXIOM_TOKEN: str = ""
    AXIOM_DATASET_NAME: str = ""
    AXIOM_INGEST_URL: str = "https://api.axiom.co"

    # -- Analytics (server-side PostHog) --
    # Optional. Server-side capture for events that cannot be tracked client-side
    # (e.g. which web search provider served a query). Best-effort: failures are
    # swallowed and never block the request.
    POSTHOG_API_KEY: str = ""
    POSTHOG_HOST: str = "https://eu.i.posthog.com"

    # -- Rate Limiting --
    RATE_LIMIT_ENABLED: str = "true"

    # -- Cache & Queues --
    REDIS_URL: str = ""
    VPS_DATABASE_URL: str = ""  # PostgreSQL VPS pour cache L2 (video content cache)
    CACHE_MAX_SIZE: int = 10000
    CACHE_TTL_TRANSCRIPT: int = 86400  # 24h
    CACHE_TTL_ANALYSIS: int = 3600  # 1h
    CACHE_TTL_FACTCHECK: int = 1800  # 30min

    # -- TTS --
    TTS_PROVIDER: str = "openai"
    ELEVENLABS_API_KEY: str = ""
    ELEVENLABS_AGENT_TEMPLATE_ID: str = ""
    ELEVENLABS_WEBHOOK_SECRET: str = ""
    ELEVENLABS_VOICE_ID: str = ""
    ELEVENLABS_MODEL_ID: str = "eleven_flash_v2_5"

    # -- Voxtral TTS (Mistral) --
    # Renamed from VOXTRAL_MODEL → VOXTRAL_TTS_MODEL (Mistral-First Phase 1, Task 1.4)
    # to clarify that this is the *TTS* (text-to-speech) model. STT now uses
    # voxtral-mini-2602 (transcribe-only) — see transcripts/youtube.py.
    VOXTRAL_TTS_MODEL: str = "voxtral-mini-tts-2603"
    VOXTRAL_VOICE_FR_FEMALE: str = ""  # voice_id created via Mistral Voices API
    VOXTRAL_VOICE_FR_MALE: str = ""
    VOXTRAL_VOICE_EN_FEMALE: str = ""
    VOXTRAL_VOICE_EN_MALE: str = ""

    # -- Legal --
    LEGAL_OWNER_NAME: str = "LEPARC Maxime Bertrand"
    LEGAL_SIRET: str = "994 558 898 00015"
    LEGAL_RCS: str = "994 558 898 R.C.S. Lyon"
    LEGAL_CITY: str = "La Mulatiere, France"
    LEGAL_ADDRESS: str = "15 Chemin Clement Mulat, 69350 La Mulatiere"
    LEGAL_EMAIL: str = "contact@deepsight.fr"

    # -- Backup / S3 --
    AWS_ACCESS_KEY_ID: str = ""
    AWS_SECRET_ACCESS_KEY: str = ""
    AWS_REGION: str = "eu-west-3"
    BACKUP_S3_BUCKET: str = "deepsight-backups"
    BACKUP_S3_PREFIX: str = "db-backups/"
    BACKUP_CRON_HOUR: int = 3
    BACKUP_CRON_MINUTE: int = 0
    BACKUP_RETENTION_DAYS: int = 30
    # Sauvegarde intégrée à l'app (pg_dump en RAM par worker). À désactiver
    # quand l'hôte fait déjà ses propres sauvegardes (VPS : backup.sh à 03:17).
    APP_BACKUP_ENABLED: bool = True

    # -- R2 Thumbnail Storage --
    R2_ACCOUNT_ID: str = ""
    R2_ACCESS_KEY_ID: str = ""
    R2_SECRET_ACCESS_KEY: str = ""
    R2_BUCKET_NAME: str = "deepsight-thumbnails"
    R2_PUBLIC_DOMAIN: str = ""
    R2_ENABLED: bool = True

    # -- Transcript --
    YTDLP_COOKIES_PATH: str = ""
    TIKTOK_COOKIES_PATH: str = ""
    MAX_DURATION_FOR_STT: int = Field(default=1200)
    # Plan-aware STT duration caps (Mistral-First Phase 1)
    MAX_DURATION_FOR_STT_FREE: int = Field(default=1200)  # 20 min
    MAX_DURATION_FOR_STT_PRO: int = Field(default=2400)  # 40 min
    MAX_DURATION_FOR_STT_EXPERT: int = Field(default=3600)  # 60 min

    # -- Moderation (Mistral content safety) --
    # Mode log_only par défaut : la modération calcule les scores et les log,
    # mais n'empêche pas la requête d'aboutir. Bascule en `enforce` après
    # 7 jours de calibration (verif faux positifs sur français familier).
    MODERATION_ENABLED: bool = True
    MODERATION_MODE: str = "log_only"  # log_only | enforce

    @property
    def is_production(self) -> bool:
        return self.ENV == "production" or self.RAILWAY_ENVIRONMENT is not None

    @model_validator(mode="after")
    def _validate_production(self):
        """Refuse to start with insecure or test config in production."""
        if not self.is_production:
            return self

        errors = []

        # Secrets must be set
        if not self.ADMIN_PASSWORD:
            errors.append("ADMIN_PASSWORD must be set in production")
        if not self.ADMIN_SECRET_KEY:
            errors.append("ADMIN_SECRET_KEY must be set in production")
        jwt_key = self.JWT_SECRET_KEY or self.ADMIN_SECRET_KEY
        if len(jwt_key) < 32:
            errors.append(
                f"JWT_SECRET_KEY (or ADMIN_SECRET_KEY) must be >= 32 chars in production (got {len(jwt_key)})"
            )

        # Reject known insecure defaults
        insecure_passwords = {"DeepSight2024!", "password", "admin", "changeme", ""}
        if self.ADMIN_PASSWORD in insecure_passwords:
            errors.append("ADMIN_PASSWORD is insecure — set a strong password")
        insecure_keys = {"deepsight_secret_key_2024", "secret", "changeme", ""}
        if self.ADMIN_SECRET_KEY in insecure_keys:
            errors.append("ADMIN_SECRET_KEY is insecure — set a random 32+ char string")

        # Reject Stripe test keys in production
        if self.STRIPE_ENABLED.lower() == "true" and self.STRIPE_TEST_MODE.lower() == "true":
            errors.append("STRIPE_TEST_MODE=true is forbidden in production")
        if self.STRIPE_SECRET_KEY_LIVE.startswith("sk_test_"):
            errors.append("STRIPE_SECRET_KEY_LIVE contains a test key (sk_test_)")
        if self.STRIPE_SECRET_KEY_TEST.startswith("sk_live_"):
            errors.append("STRIPE_SECRET_KEY_TEST contains a live key (sk_live_)")

        if errors:
            msg = "\n  PRODUCTION CONFIG ERRORS:\n  - " + "\n  - ".join(errors)
            print(f"\n{'=' * 60}\n{msg}\n{'=' * 60}\n", file=sys.stderr, flush=True)
            raise SystemExit(1)

        return self


# Instantiate settings (reads .env + env vars)
# RGPD : les sous-traitants non déclarés sont neutralisés avant ET après la
# lecture (os.environ, puis valeurs venues du fichier .env). Voir core/subprocessors.py.
_enforce_subprocessors_on_environ()
_settings = _DeepSightSettings()
_enforce_subprocessors_on_settings(_settings)

# =============================================================================
# BACKWARD-COMPATIBLE MODULE EXPORTS
# =============================================================================

VERSION = "4.0.0"
APP_NAME = "Deep Sight"
IS_RAILWAY = _settings.RAILWAY_ENVIRONMENT is not None
ENV = _settings.ENV

# Data directory
DATA_DIR = _settings.DATABASE_PATH or ("/app/data" if IS_RAILWAY else "./data")
os.makedirs(DATA_DIR, exist_ok=True)

# URLs
APP_URL = _settings.APP_URL
FRONTEND_URL = _settings.FRONTEND_URL
CUSTOM_DOMAIN = _settings.CUSTOM_DOMAIN

# =============================================================================
# ADMIN
# =============================================================================

ADMIN_CONFIG = {
    "ADMIN_USERNAME": _settings.ADMIN_USERNAME,
    "ADMIN_EMAIL": _settings.ADMIN_EMAIL,
    "ADMIN_PASSWORD": _settings.ADMIN_PASSWORD,
    "ADMIN_SECRET_KEY": _settings.ADMIN_SECRET_KEY,
}

# =============================================================================
# PRIVATE MODE — verrouillage admin-only
# =============================================================================
# Quand actif, seul l'admin (User.is_admin ou email == ADMIN_EMAIL) peut
# s'authentifier et utiliser l'API. Les endpoints publics inoffensifs
# (/health, /api/billing/plans, webhook Stripe...) restent accessibles.
#
# Mis en place le 2026-06-10 : garder DeepSight accessible au seul fondateur
# pendant une période d'indisponibilité, sans couper l'infra.
#
# Résolution de l'état (dans l'ordre) :
#   1. Variable d'env PRIVATE_MODE définie → elle gagne (true/1/yes/on => actif).
#   2. Sinon → verrouillé en PRODUCTION uniquement (PRIVATE_MODE_LOCKDOWN),
#      ouvert en dev/test pour ne pas casser la suite de tests.
#
# Pour ROUVRIR au public, deux options :
#   - passer PRIVATE_MODE_LOCKDOWN à False ci-dessous puis redéployer, OU
#   - définir PRIVATE_MODE=false dans .env.production sur le VPS.
PRIVATE_MODE_LOCKDOWN = True

# Filet de sécurité : emails TOUJOURS autorisés en mode privé, même si
# ADMIN_EMAIL n'est pas réglé côté VPS. Garantit que le fondateur ne peut jamais
# se verrouiller dehors (il n'a pas d'accès SSH pour corriger un lockout).
# Override/extension possible via env PRIVATE_MODE_ALLOWED_EMAILS (CSV).
PRIVATE_MODE_ALLOWED_EMAILS = {"maximeleparc3@gmail.com"}


def is_private_mode() -> bool:
    """Retourne True si l'accès à DeepSight est restreint à l'admin uniquement."""
    raw = os.getenv("PRIVATE_MODE")
    if raw is not None:
        return raw.strip().lower() in ("1", "true", "yes", "on")
    return PRIVATE_MODE_LOCKDOWN and _settings.is_production


def is_public_data_only() -> bool:
    """True si DeepSight doit se limiter à Supadata et aux API officielles (zéro scraping).

    Résolution : variable d'env `PUBLIC_DATA_ONLY` (true/1/yes/on) si elle est
    définie, sinon le réglage `PUBLIC_DATA_ONLY`, et toujours vrai en production.
    """
    raw = os.getenv("PUBLIC_DATA_ONLY")
    if raw is not None and raw.strip():
        return raw.strip().lower() in ("1", "true", "yes", "on")
    return bool(getattr(_settings, "PUBLIC_DATA_ONLY", False)) or bool(getattr(_settings, "is_production", False))


def private_mode_allowed_emails() -> set:
    """Emails autorisés à accéder pendant le mode privé.

    Union de : allowlist hardcodée (fondateur) + env PRIVATE_MODE_ALLOWED_EMAILS
    (CSV) + ADMIN_EMAIL courant. Tout en minuscules.
    """
    emails = {e.lower() for e in PRIVATE_MODE_ALLOWED_EMAILS}
    raw = os.getenv("PRIVATE_MODE_ALLOWED_EMAILS", "")
    for e in raw.split(","):
        e = e.strip().lower()
        if e:
            emails.add(e)
    admin_email = (ADMIN_CONFIG.get("ADMIN_EMAIL") or "").lower()
    if admin_email:
        emails.add(admin_email)
    return emails

# =============================================================================
# API KEYS
# =============================================================================

MISTRAL_API_KEY = _settings.MISTRAL_API_KEY
SUPADATA_API_KEY = _settings.SUPADATA_API_KEY
PERPLEXITY_API_KEY = _settings.PERPLEXITY_API_KEY
BRAVE_SEARCH_API_KEY = _settings.BRAVE_SEARCH_API_KEY
WEB_SEARCH_BRAVE_FIRST: bool = _settings.WEB_SEARCH_BRAVE_FIRST
OPENALEX_API_KEY = _settings.OPENALEX_API_KEY
OPENAI_API_KEY = _settings.OPENAI_API_KEY
FAL_API_KEY = _settings.FAL_API_KEY
TOGETHER_API_KEY = _settings.TOGETHER_API_KEY
MISTRAL_IMAGE_AGENT_ID = _settings.MISTRAL_IMAGE_AGENT_ID
MISTRAL_ANALYST_AGENT_ID = _settings.MISTRAL_ANALYST_AGENT_ID
GEMINI_API_KEY = _settings.GEMINI_API_KEY
TUTOR_DOODLE_DAILY_CAP = _settings.TUTOR_DOODLE_DAILY_CAP
YOUTUBE_PROXY = _settings.YOUTUBE_PROXY
SCHOLAR_ENABLED: bool = _settings.SCHOLAR_ENABLED
# Sprint D — Proxy V2 advanced (geo + sticky + multi-provider fallback)
YOUTUBE_PROXY_STICKY = _settings.YOUTUBE_PROXY_STICKY
YOUTUBE_PROXY_GEO_US = _settings.YOUTUBE_PROXY_GEO_US
YOUTUBE_PROXY_GEO_FR = _settings.YOUTUBE_PROXY_GEO_FR
YOUTUBE_PROXY_LEGACY = _settings.YOUTUBE_PROXY_LEGACY
PROXY_CIRCUIT_BREAKER_THRESHOLD: int = _settings.PROXY_CIRCUIT_BREAKER_THRESHOLD
PROXY_CIRCUIT_BREAKER_WINDOW_S: int = _settings.PROXY_CIRCUIT_BREAKER_WINDOW_S
PROXY_CIRCUIT_BREAKER_RESET_S: int = _settings.PROXY_CIRCUIT_BREAKER_RESET_S
# Decodo Web Scraping API (Phase 0)
DECODO_SCRAPING_API_KEY: str = _settings.DECODO_SCRAPING_API_KEY
DECODO_SCRAPING_DISABLED: bool = _settings.DECODO_SCRAPING_DISABLED
DECODO_SCRAPING_MAX_MONTHLY_REQ: int = _settings.DECODO_SCRAPING_MAX_MONTHLY_REQ


def get_fal_key() -> str:
    return FAL_API_KEY


def is_fal_available() -> bool:
    return bool(FAL_API_KEY)


def get_together_key() -> Optional[str]:
    """Get Together AI API key (used for FLUX Schnell image generation)."""
    return TOGETHER_API_KEY or None


def get_mistral_image_agent_id() -> Optional[str]:
    """Get the Mistral Agent ID for DeepSight Art Director (image generation)."""
    return MISTRAL_IMAGE_AGENT_ID or None


def get_mistral_analyst_agent_id() -> str | None:
    """ID de l'agent Mistral « DeepSight Analyst » (web search), s'il est fixé.

    Renseigné → réutilisé tel quel, sans appel à l'API Agents au démarrage.
    """
    return MISTRAL_ANALYST_AGENT_ID or None


# =============================================================================
# CRON
# =============================================================================

CRON_SECRET = _settings.CRON_SECRET or "deepsight-cron-secret"

# =============================================================================
# EMAIL (Resend)
# =============================================================================

EMAIL_CONFIG = {
    "ENABLED": _settings.EMAIL_ENABLED.lower() == "true",
    "RESEND_API_KEY": _settings.RESEND_API_KEY,
    "FROM_EMAIL": _settings.FROM_EMAIL,
    "FROM_NAME": _settings.FROM_NAME,
}

# Resend API rate limit (per-worker, intra-process). See email_rate_limiter.py.
RESEND_RATE_LIMIT_PER_SEC: int = int(os.getenv("RESEND_RATE_LIMIT_PER_SEC", str(_settings.RESEND_RATE_LIMIT_PER_SEC)))

# =============================================================================
# VOICE — Quick Voice Call V1
# =============================================================================

# Emergency kill switch for Quick Voice Call streaming sessions. Admin users
# bypass this flag (they can still test). Toggle without restart by editing
# .env.production then `docker compose up -d` (or `docker exec ... reload`).
VOICE_CALL_DISABLED: bool = _settings.VOICE_CALL_DISABLED.lower() == "true"

# =============================================================================
# VISUAL ANALYSIS — Mode ultra opt-in
# =============================================================================

# Enables the `ultra` visual mode for Expert plan users on very long videos
# (>2h). Adds ~50% more frames analyzed (cap 96 vs 64) and costs 4 credits
# instead of 3. Default False — toggle via .env.production VISUAL_ULTRA_ENABLED.
# Cf. videos/visual_integration._select_mode_for_plan() and audit
# docs/audits/2026-05-11-visual-analysis-debug.md §6 phase 3.
VISUAL_ULTRA_ENABLED: bool = _settings.VISUAL_ULTRA_ENABLED

# =============================================================================
# STRIPE
# =============================================================================

# Stripe Tax (TVA EU / VAT MOSS / IOSS) — toggle automatic_tax on Checkout
# sessions. Requires Stripe Tax to be enabled in the Stripe Dashboard first.
# See docs/RUNBOOK.md "Stripe Tax activation" for the rollout playbook.
STRIPE_AUTOMATIC_TAX_ENABLED: bool = _settings.STRIPE_AUTOMATIC_TAX_ENABLED

STRIPE_CONFIG = {
    "ENABLED": _settings.STRIPE_ENABLED.lower() == "true",
    "TEST_MODE": _settings.STRIPE_TEST_MODE.lower() == "true",
    "SECRET_KEY_TEST": _settings.STRIPE_SECRET_KEY_TEST,
    "SECRET_KEY_LIVE": _settings.STRIPE_SECRET_KEY_LIVE,
    "PUBLISHABLE_KEY_TEST": _settings.STRIPE_PUBLISHABLE_KEY_TEST,
    "PUBLISHABLE_KEY_LIVE": _settings.STRIPE_PUBLISHABLE_KEY_LIVE,
    "WEBHOOK_SECRET": _settings.STRIPE_WEBHOOK_SECRET,
    "PRICES": {
        # v0 legacy (grandfathering — ne plus utiliser pour nouveaux checkouts)
        "plus": {
            "test": _settings.STRIPE_PRICE_PLUS_TEST,
            "live": _settings.STRIPE_PRICE_PLUS_LIVE,
            "amount": 499,
            "name": "Plus (legacy)",
        },
        # v2 — actif
        "pro": {
            "monthly": {
                "test": _settings.STRIPE_PRICE_PRO_MONTHLY_TEST,
                "live": _settings.STRIPE_PRICE_PRO_MONTHLY_LIVE,
                "amount": 899,
            },
            "yearly": {
                "test": _settings.STRIPE_PRICE_PRO_YEARLY_TEST,
                "live": _settings.STRIPE_PRICE_PRO_YEARLY_LIVE,
                "amount": 8990,
            },
            "name": "Pro",
            # legacy fields pour rétro-compat code v0 — pointent sur l'ancien Pro 9.99
            "test": _settings.STRIPE_PRICE_PRO_TEST,
            "live": _settings.STRIPE_PRICE_PRO_LIVE,
        },
        "expert": {
            "monthly": {
                "test": _settings.STRIPE_PRICE_EXPERT_MONTHLY_TEST,
                "live": _settings.STRIPE_PRICE_EXPERT_MONTHLY_LIVE,
                "amount": 1999,
            },
            "yearly": {
                "test": _settings.STRIPE_PRICE_EXPERT_YEARLY_TEST,
                "live": _settings.STRIPE_PRICE_EXPERT_YEARLY_LIVE,
                "amount": 19990,
            },
            "name": "Expert",
        },
    },
}

# =============================================================================
# GOOGLE OAUTH
# =============================================================================

GOOGLE_OAUTH_CONFIG = {
    "ENABLED": _settings.GOOGLE_OAUTH_ENABLED.lower() == "true",
    "CLIENT_ID": _settings.GOOGLE_CLIENT_ID,
    "CLIENT_SECRET": _settings.GOOGLE_CLIENT_SECRET,
    "REDIRECT_URI": _settings.GOOGLE_REDIRECT_URI or f"{APP_URL}/api/auth/google/callback",
    # Mobile client IDs (fallback to web CLIENT_ID if not set)
    "IOS_CLIENT_ID": _settings.GOOGLE_IOS_CLIENT_ID or _settings.GOOGLE_CLIENT_ID,
    "ANDROID_CLIENT_ID": _settings.GOOGLE_ANDROID_CLIENT_ID or _settings.GOOGLE_CLIENT_ID,
}

# =============================================================================
# APPLE SIGN IN
# =============================================================================
# Verification des id_token Apple (web via AppleID.auth.js, mobile via
# expo-apple-authentication). Audiences acceptees : Service ID web + Bundle ID iOS.
# Le mobile Android ne supporte pas le flow natif (Apple JS web requis).

APPLE_OAUTH_CONFIG = {
    "ENABLED": _settings.APPLE_OAUTH_ENABLED.lower() == "true",
    "CLIENT_ID": _settings.APPLE_CLIENT_ID,
    "BUNDLE_ID": _settings.APPLE_BUNDLE_ID,
    "TEAM_ID": _settings.APPLE_TEAM_ID,
    "KEY_ID": _settings.APPLE_KEY_ID,
    "PRIVATE_KEY": _settings.APPLE_PRIVATE_KEY,
}

# =============================================================================
# FACEBOOK LOGIN
# =============================================================================
# Flow serveur uniquement (code OAuth + secret d'app). Actif seulement si les
# trois valeurs sont renseignées : un ENABLED=true sans clés ne casse rien.

FACEBOOK_OAUTH_CONFIG = {
    "ENABLED": _settings.FACEBOOK_OAUTH_ENABLED.lower() == "true"
    and bool(_settings.FACEBOOK_APP_ID)
    and bool(_settings.FACEBOOK_APP_SECRET),
    "APP_ID": _settings.FACEBOOK_APP_ID,
    "APP_SECRET": _settings.FACEBOOK_APP_SECRET,
    "REDIRECT_URI": _settings.FACEBOOK_REDIRECT_URI or f"{APP_URL}/api/auth/facebook/callback",
    "GRAPH_VERSION": _settings.FACEBOOK_GRAPH_VERSION or "v27.0",
}

# =============================================================================
# JWT
# =============================================================================

JWT_CONFIG = {
    "SECRET_KEY": _settings.JWT_SECRET_KEY or _settings.ADMIN_SECRET_KEY,
    "ALGORITHM": "HS256",
    # Sprint C (2026-05-21) — TTLs alignés Claude/ChatGPT (60 min / 30 j).
    # Avant : 10080 min (7 j) / 365 j — voir audit `01-Projects/DeepSight/Sessions/2026-05-21-audit-auth-sprint-c.md`.
    # Override sans rebuild via env `ACCESS_TOKEN_TTL_MIN` / `REFRESH_TOKEN_TTL_DAYS`.
    "ACCESS_TOKEN_EXPIRE_MINUTES": int(os.getenv("ACCESS_TOKEN_TTL_MIN", "60")),
    "REFRESH_TOKEN_EXPIRE_DAYS": int(os.getenv("REFRESH_TOKEN_TTL_DAYS", "30")),
}

# =============================================================================
# LEGAL
# =============================================================================

LEGAL_CONFIG = {
    "OWNER_NAME": _settings.LEGAL_OWNER_NAME,
    "SIRET": _settings.LEGAL_SIRET,
    "RCS": _settings.LEGAL_RCS,
    "CITY": _settings.LEGAL_CITY,
    "ADDRESS": _settings.LEGAL_ADDRESS,
    "EMAIL": _settings.LEGAL_EMAIL,
    "HOST_NAME": "Hetzner Online GmbH",
    "HOST_ADDRESS": "Industriestr. 25, 91710 Gunzenhausen, Germany",
    "HOST_WEBSITE": "https://www.hetzner.com",
    "AI_PROVIDER": "Mistral AI SAS",
    "AI_PROVIDER_ADDRESS": "15 rue des Halles, 75001 Paris, France",
    "AI_PROVIDER_WEBSITE": "https://mistral.ai",
    "AI_DATA_LOCATION": "Union Européenne",
    "AI_DPA_URL": "https://legal.mistral.ai/terms/data-processing-addendum",
    "GDPR_COMPLIANT": True,
    "EU_AI_ACT_COMPLIANT": True,
    "CLOUD_ACT_EXEMPT": True,
    "SITE_NAME": "Deep Sight",
    "SITE_URL": APP_URL,
}

# =============================================================================
# PLAN_LIMITS shim removed 2026-05-12 (Phase 1B).
# All callsites migrated to billing.plan_config.get_limits() and get_plan().
# Field renames applied: daily_analyses→monthly_analyses, models→allowed_models,
# chat_per_video_limit→chat_questions_per_video, can_use_playlists→playlists_enabled,
# history_days→history_retention_days, name/color/price→get_plan(plan).
# 'blocked_features' semantics replaced by positive *_enabled flags.
# 'unlimited' tier dropped — admin uses 'expert' + is_admin flag instead.
# =============================================================================

# =============================================================================
# BACKUP / S3
# =============================================================================

BACKUP_CONFIG = {
    "AWS_ACCESS_KEY_ID": _settings.AWS_ACCESS_KEY_ID,
    "AWS_SECRET_ACCESS_KEY": _settings.AWS_SECRET_ACCESS_KEY,
    "AWS_REGION": _settings.AWS_REGION,
    "S3_BUCKET": _settings.BACKUP_S3_BUCKET,
    "S3_PREFIX": _settings.BACKUP_S3_PREFIX,
    "CRON_HOUR": _settings.BACKUP_CRON_HOUR,
    "CRON_MINUTE": _settings.BACKUP_CRON_MINUTE,
    "RETENTION_DAYS": _settings.BACKUP_RETENTION_DAYS,
    "ENABLED": _settings.APP_BACKUP_ENABLED,
}

# =============================================================================
# R2 THUMBNAIL STORAGE
# =============================================================================

R2_CONFIG = {
    "ACCOUNT_ID": _settings.R2_ACCOUNT_ID,
    "ACCESS_KEY_ID": _settings.R2_ACCESS_KEY_ID,
    "SECRET_ACCESS_KEY": _settings.R2_SECRET_ACCESS_KEY,
    "BUCKET": _settings.R2_BUCKET_NAME,
    "PUBLIC_DOMAIN": _settings.R2_PUBLIC_DOMAIN,
    "ENABLED": _settings.R2_ENABLED,
}

# =============================================================================
# VOICE CHAT LIMITS
# =============================================================================

VOICE_LIMITS: Dict[str, Dict[str, Any]] = {
    "free": {"enabled": False, "monthly_minutes": 0, "max_session_minutes": 0},
    "plus": {"enabled": False, "monthly_minutes": 0, "max_session_minutes": 0},
    "pro": {"enabled": True, "monthly_minutes": 45, "max_session_minutes": 15},
}

VOICE_CHAT_CONFIG: Dict[str, Any] = {
    "max_session_duration_seconds": 600,
    "min_billable_seconds": 5,
    "silence_timeout_seconds": 30,
    "quota_warning_thresholds": [50, 80, 95, 100],
    "grace_period_seconds": 15,
    "max_sessions_per_day": 50,
}

# =============================================================================
# MISTRAL MODELS — Gamme 2026 (Migration Mars 2026)
# =============================================================================
# 🇫🇷 100% Mistral AI — IA Française, données hébergées en UE
# DPA: https://legal.mistral.ai/terms/data-processing-addendum
# Zero Data Retention activé sur le compte API DeepSight
# =============================================================================

MISTRAL_MODELS = {
    # ── Tier 0 : Micro-tâches internes (entités, classification, flashcards) ──
    "ministral-8b-2512": {
        "name": "Ministral 8B",
        "context": 128000,
        "speed": "very_fast",
        "quality": "adequate",
        "cost_input_per_1m": 0.10,
        "cost_output_per_1m": 0.10,
        "plans": ["free", "plus", "pro"],
        "internal_only": True,
        "use_cases": ["entity_extraction", "flashcards", "classification", "study_tools"],
        "description": {
            "fr": "Ultra-rapide pour les tâches automatiques (extraction, flashcards)",
            "en": "Ultra-fast for automated tasks (extraction, flashcards)",
        },
    },
    # ── Tier 1 : Standard (Free + Plus + Pro) ──
    "mistral-small-2603": {
        "name": "Mistral Small 3.1",
        "context": 128000,
        "speed": "fast",
        "quality": "good",
        "cost_input_per_1m": 0.10,
        "cost_output_per_1m": 0.30,
        "plans": ["free", "plus", "pro"],
        "description": {
            "fr": "Rapide et intelligent, idéal pour les analyses courantes",
            "en": "Fast and smart, ideal for standard analyses",
        },
    },
    # ── Tier 2 : Avancé (Plus + Pro) ──
    "mistral-medium-2508": {
        "name": "Mistral Medium 3.1",
        "context": 131000,
        "speed": "medium",
        "quality": "very_good",
        "cost_input_per_1m": 0.40,
        "cost_output_per_1m": 2.00,
        "plans": ["plus", "pro"],
        "description": {
            "fr": "Analyses approfondies, raisonnement de niveau GPT-4",
            "en": "Deep analyses, GPT-4 level reasoning",
        },
    },
    # ── Tier 3 : Premium (Pro uniquement) ──
    "mistral-large-2512": {
        "name": "Mistral Large 3",
        "context": 262000,
        "speed": "medium",
        "quality": "excellent",
        "cost_input_per_1m": 0.50,
        "cost_output_per_1m": 1.50,
        "plans": ["pro"],
        "description": {
            "fr": "Maximum de qualité, contexte 262K pour vidéos longues",
            "en": "Maximum quality, 262K context for long videos",
        },
    },
}

# Mapping ancien → nouveau (rétrocompatibilité API + DB)
MISTRAL_MODEL_ALIASES: Dict[str, str] = {
    "mistral-small-latest": "mistral-small-2603",
    "mistral-medium-latest": "mistral-medium-2508",
    "mistral-large-latest": "mistral-large-2512",
}

# Modèle dédié aux micro-tâches internes (entités, flashcards, classification)
MISTRAL_INTERNAL_MODEL = "ministral-8b-2512"

# Modèle par défaut pour l'Agent Mistral (web search)
MISTRAL_AGENT_MODEL = "mistral-small-2603"

# Agent Mistral — web search natif (remplace pipeline Brave+Mistral)
# L'Agent est créé au runtime si activé. Brave reste en fallback.
MISTRAL_AGENT_ENABLED = True  # Set False to force Brave-only pipeline

# Mistral-First migration P5 — bascule la PRIORITÉ du provider primary entre
# Mistral Agent et Perplexity. Le flag est OFF par défaut pour permettre le
# merge sans rollout : tant que le benchmark qualité Mistral Agent vs Perplexity
# Sonar Pro n'a pas validé Mistral, on garde Perplexity en première intention.
#   - False (defaut)  → ordre = [perplexity, mistral_agent, brave]
#   - True            → ordre = [mistral_agent, perplexity, brave]
# Brave reste TOUJOURS en last-resort (n'est pas affecté par ce flag).
MISTRAL_AGENT_PRIMARY = False

# Modèle de modération contenu
MISTRAL_MODERATION_MODEL = "mistral-moderation-latest"

# =============================================================================
# MAGISTRAL — Modèle de raisonnement épistémique (Phase 4 migration Mistral-First)
# =============================================================================
# Magistral Medium 1.2 (v25.09) = modèle frontier de raisonnement chain-of-thought
# de Mistral. Utilisé en OVERRIDE Expert-only pour la génération de la synthèse
# avec marqueurs épistémiques (SOLID/PLAUSIBLE/UNCERTAIN/À VÉRIFIER).
#
# Source officielle (vérifié 2026-05-02):
#   https://docs.mistral.ai/getting-started/models/models_overview/
#
# Stratégie: override Expert-only via duration_router.get_optimal_model(),
# hors MISTRAL_FALLBACK_ORDER. Si Magistral fail (429/5xx), la chaîne de
# fallback existante (mistral-large-2512 → medium → small, 100 % Mistral) prend
# le relais via llm_complete().
#
# ROLLOUT: flag par défaut OFF. Activation après validation qualité manuelle
# sur 10 vidéos avec marqueurs visibles. Toggle = .env MAGISTRAL_EPISTEMIC_ENABLED=true
# =============================================================================

MAGISTRAL_EPISTEMIC_ENABLED: bool = os.getenv("MAGISTRAL_EPISTEMIC_ENABLED", "false").lower() == "true"
MAGISTRAL_EPISTEMIC_MODEL: str = os.getenv("MAGISTRAL_EPISTEMIC_MODEL", "magistral-medium-2509")
MAGISTRAL_EPISTEMIC_TIERS: list = [
    t.strip().lower() for t in os.getenv("MAGISTRAL_EPISTEMIC_TIERS", "expert").split(",") if t.strip()
]


# 🔍 Semantic Search V1 (extended : summary + flashcard + quiz + chat)
SEMANTIC_SEARCH_V1_ENABLED: bool = os.getenv("SEMANTIC_SEARCH_V1_ENABLED", "false").lower() == "true"

# =============================================================================
# AUTH V2 — Feature flag rollout (Wave 1 Step 4, 2026-05-21)
# =============================================================================
# Permet de basculer progressivement les utilisateurs sur le flow Auth V2
# (multi-device UserSession + sliding/absolute TTL + single-use refresh
# rotation). Sans ces flags, le code reste sur le flow legacy V1
# (User.session_token unique partagé entre devices).
#
# Stratégie de rollout :
#   1. AUTH_V2_ENABLED=true + AUTH_V2_BUCKET_PERCENT=10  → 10% des users V2
#   2. AUTH_V2_BUCKET_PERCENT=50                          → 50% des users V2
#   3. AUTH_V2_BUCKET_PERCENT=100                         → 100% (full migration)
#
# AUTH_V2_CUTOVER_DATE permet de distinguer les tokens émis avant/après le
# basculement V2. Les tokens avec `iat < cutover` restent dans le flow legacy
# (V1) pendant 30 jours après le cutover (grace period), puis sont rejetés.
# Les tokens avec `iat >= cutover` passent par le flow V2.
#
# Spec : 01-Projects/DeepSight/Specs/2026-05-21-auth-v2-complet-design.md §4.5.
# =============================================================================

AUTH_V2_ENABLED: bool = os.getenv("AUTH_V2_ENABLED", "false").lower() == "true"
# Bucket de rollout déterministe : hash(user_id) % 100 < AUTH_V2_BUCKET_PERCENT
# → utilisateur dans le bucket V2. Permet rollout 10 → 50 → 100% sans redeploy.
AUTH_V2_BUCKET_PERCENT: int = int(os.getenv("AUTH_V2_BUCKET_PERCENT", "0"))
# Date ISO du basculement V2 (ex: "2026-05-22" ou "2026-05-22T00:00:00").
# Vide → pas de cutover défini, tous les tokens vont au flow décidé par le bucket.
AUTH_V2_CUTOVER_DATE: str = os.getenv("AUTH_V2_CUTOVER_DATE", "")
# Grace period (jours) après cutover pendant laquelle les tokens V1 restent
# acceptés en parallèle des tokens V2. Au-delà, les tokens V1 sont rejetés
# (force re-login). Défaut : 30 jours (spec §4.5).
AUTH_V2_GRACE_PERIOD_DAYS: int = int(os.getenv("AUTH_V2_GRACE_PERIOD_DAYS", "30"))

# Modération — Phase 2 migration Mistral-First
# log_only : calcule + log les scores mais laisse passer (calibration)
# enforce  : bloque les contenus flagged (raise HTTP 400)
MODERATION_ENABLED: bool = _settings.MODERATION_ENABLED
MODERATION_MODE: str = _settings.MODERATION_MODE


def resolve_mistral_model(model_id: str) -> str:
    """Résout un alias de modèle legacy vers le nouveau modèle."""
    return MISTRAL_MODEL_ALIASES.get(model_id, model_id)


# Context windows centralisés — source of truth unique
# Valeurs en tokens (pas en caractères).
MISTRAL_CONTEXT_WINDOWS: Dict[str, int] = {
    "ministral-8b-2512": 131_072,
    "mistral-small-2603": 131_072,
    "mistral-medium-2508": 131_072,
    "mistral-large-2512": 262_144,
}


def get_context_window(model_id: str) -> int:
    """Retourne la taille du context window en tokens pour un modèle Mistral."""
    resolved = resolve_mistral_model(model_id)
    return MISTRAL_CONTEXT_WINDOWS.get(resolved, 131_072)


# =============================================================================
# CATEGORIES
# =============================================================================

CATEGORIES = {
    "interview": {"fr": "Interview", "en": "Interview", "icon": "mic"},
    "podcast": {"fr": "Podcast", "en": "Podcast", "icon": "headphones"},
    "documentary": {"fr": "Documentaire", "en": "Documentary", "icon": "film"},
    "tutorial": {"fr": "Tutoriel", "en": "Tutorial", "icon": "book-open"},
    "news": {"fr": "Actualit\u00e9s", "en": "News", "icon": "newspaper"},
    "conference": {"fr": "Conf\u00e9rence", "en": "Conference", "icon": "graduation-cap"},
    "debate": {"fr": "D\u00e9bat", "en": "Debate", "icon": "scale"},
    "science": {"fr": "Science", "en": "Science", "icon": "flask"},
    "tech": {"fr": "Tech", "en": "Tech", "icon": "laptop"},
    "finance": {"fr": "Finance", "en": "Finance", "icon": "coins"},
    "health": {"fr": "Sant\u00e9", "en": "Health", "icon": "heart-pulse"},
    "general": {"fr": "G\u00e9n\u00e9ral", "en": "General", "icon": "clipboard"},
}

# =============================================================================
# UTILITY FUNCTIONS (backward compatible)
# =============================================================================


def get_stripe_key() -> str:
    if STRIPE_CONFIG["TEST_MODE"]:
        return STRIPE_CONFIG["SECRET_KEY_TEST"] or STRIPE_CONFIG["SECRET_KEY_LIVE"]
    return STRIPE_CONFIG["SECRET_KEY_LIVE"]


def get_stripe_publishable_key() -> str:
    if STRIPE_CONFIG["TEST_MODE"]:
        return STRIPE_CONFIG["PUBLISHABLE_KEY_TEST"] or STRIPE_CONFIG["PUBLISHABLE_KEY_LIVE"]
    return STRIPE_CONFIG["PUBLISHABLE_KEY_LIVE"]


def get_mistral_key() -> str:
    return MISTRAL_API_KEY


def get_supadata_key() -> str:
    return SUPADATA_API_KEY


def get_youtube_proxy() -> str:
    return YOUTUBE_PROXY


def get_youtube_proxy_sticky() -> Optional[str]:
    """Tier 2 — sticky Decodo session (cohérence cookies pendant ~10min)."""
    return YOUTUBE_PROXY_STICKY or None


def get_youtube_proxy_geo_us() -> Optional[str]:
    """Tier 3 — Decodo geo-targeted US (username suffix `-country-us`)."""
    return YOUTUBE_PROXY_GEO_US or None


def get_youtube_proxy_geo_fr() -> Optional[str]:
    """Tier 3 — Decodo geo-targeted FR (username suffix `-country-fr`)."""
    return YOUTUBE_PROXY_GEO_FR or None


def get_youtube_proxy_legacy() -> Optional[str]:
    """Tier 4 — fallback multi-provider (Webshare etc.), indépendant de Decodo."""
    return YOUTUBE_PROXY_LEGACY or None


def get_ytdlp_cookies_path() -> str:
    return _settings.YTDLP_COOKIES_PATH


def get_tiktok_cookies_path() -> str:
    return _settings.TIKTOK_COOKIES_PATH


def get_perplexity_key() -> str:
    return PERPLEXITY_API_KEY


def get_brave_key() -> str:
    return BRAVE_SEARCH_API_KEY


def get_openalex_key() -> str:
    return OPENALEX_API_KEY


def get_openai_key() -> Optional[str]:
    return OPENAI_API_KEY or None


def is_openai_available() -> bool:
    return bool(OPENAI_API_KEY)


def get_gemini_key() -> Optional[str]:
    """Google AI Studio key for Gemini 3 Pro Image (Nano Banana Pro).

    Used by `images/keyword_images.py:_stage2_gemini_doodle` for the Tuteur
    concept carousel doodles. Falls back to DALL-E 3 if absent.
    """
    return GEMINI_API_KEY or None


def is_gemini_available() -> bool:
    return bool(GEMINI_API_KEY)


def is_api_configured() -> bool:
    return bool(MISTRAL_API_KEY)


def is_perplexity_available() -> bool:
    """DEPRECATED: Use is_web_search_available() instead."""
    return bool(PERPLEXITY_API_KEY)


def is_web_search_available() -> bool:
    """Check if Web Search (Brave + Mistral) is available."""
    return bool(BRAVE_SEARCH_API_KEY and MISTRAL_API_KEY)


def is_mistral_agent_available() -> bool:
    """Check if Mistral Agent web search is enabled and configured."""
    return bool(MISTRAL_AGENT_ENABLED and MISTRAL_API_KEY)


def is_visual_analysis_enabled() -> bool:
    """Couche visuelle (Supadata Extract, repli vignettes + OCR Mistral) activée sur ce serveur.

    Résolution, lue à chaque appel : variable d'env VISUAL_ANALYSIS_ENABLED si
    elle est définie (kill switch : `false`), sinon activée en production
    seulement. Depuis 2026-12-01 la couche ne scrape plus, donc elle peut
    tourner par défaut sous PUBLIC_DATA_ONLY.
    """
    raw = os.getenv("VISUAL_ANALYSIS_ENABLED")
    if raw is not None and raw.strip():
        return raw.strip().lower() in {"1", "true", "yes", "on"}
    return bool(getattr(_settings, "is_production", False))


def is_semantic_search_v1_enabled() -> bool:
    """Check if extended semantic search V1 is enabled (gates UI rollout).

    The endpoints exist regardless, but the frontend hides the search tab if
    this returns False. Allows progressive rollout.
    """
    return SEMANTIC_SEARCH_V1_ENABLED and bool(MISTRAL_API_KEY)


def get_groq_key() -> Optional[str]:
    return _settings.GROQ_API_KEY or None


def get_deepgram_key() -> Optional[str]:
    return _settings.DEEPGRAM_API_KEY or None


def get_assemblyai_key() -> Optional[str]:
    return _settings.ASSEMBLYAI_API_KEY or None


def get_elevenlabs_key() -> Optional[str]:
    return _settings.ELEVENLABS_API_KEY or None


def is_voice_call_available(is_admin: bool = False, email: str | None = None) -> bool:
    """Appels vocaux ElevenLabs utilisables sur ce serveur.

    Faux sans ELEVENLABS_API_KEY (/voice/session répondrait 503), ou quand le
    kill switch VOICE_CALL_DISABLED est actif — sauf pour un admin, que
    /voice/session laisse appeler. Admin au même sens que /voice/session :
    flag is_admin ou email == ADMIN_EMAIL. Le plan n'entre pas en compte : les
    quotas restent vérifiés à l'ouverture de chaque session.
    """
    if not get_elevenlabs_key():
        return False
    admin_email = (ADMIN_CONFIG.get("ADMIN_EMAIL") or "").lower()
    effective_admin = is_admin or (bool(email) and email.lower() == admin_email)
    return effective_admin or not VOICE_CALL_DISABLED


# =============================================================================
# VOXTRAL TTS CONFIG
# =============================================================================

_VOXTRAL_VOICE_MAP = {
    ("fr", "female"): lambda: _settings.VOXTRAL_VOICE_FR_FEMALE,
    ("fr", "male"): lambda: _settings.VOXTRAL_VOICE_FR_MALE,
    ("en", "female"): lambda: _settings.VOXTRAL_VOICE_EN_FEMALE,
    ("en", "male"): lambda: _settings.VOXTRAL_VOICE_EN_MALE,
}


def get_voxtral_voice_id(language: str = "fr", gender: str = "female") -> Optional[str]:
    """Get Voxtral voice_id for a language/gender combo. Returns None if not configured."""
    getter = _VOXTRAL_VOICE_MAP.get((language, gender))
    if getter:
        val = getter()
        return val if val else None
    # Fallback: try any configured voice
    for g in [getter for getter in _VOXTRAL_VOICE_MAP.values()]:
        val = g()
        if val:
            return val
    return None


def is_voxtral_available() -> bool:
    """Voxtral TTS is available if we have a Mistral key + at least one voice configured."""
    if not get_mistral_key():
        return False
    return bool(get_voxtral_voice_id("fr", "female") or get_voxtral_voice_id("en", "female"))


# =============================================================================
# TRANSCRIPT CONFIG
# =============================================================================

# =============================================================================
# CACHE CONFIG
# =============================================================================

CACHE_CONFIG = {
    "REDIS_URL": _settings.REDIS_URL,
    "VPS_DATABASE_URL": _settings.VPS_DATABASE_URL,
    "MAX_SIZE": _settings.CACHE_MAX_SIZE,
    "TTL_TRANSCRIPT": _settings.CACHE_TTL_TRANSCRIPT,
    "TTL_ANALYSIS": _settings.CACHE_TTL_ANALYSIS,
    "TTL_FACTCHECK": _settings.CACHE_TTL_FACTCHECK,
}

# =============================================================================
# RATE LIMITING
# =============================================================================

RATE_LIMIT_ENABLED = _settings.RATE_LIMIT_ENABLED.lower() == "true"

# Health Check
HEALTH_CHECK_SECRET = _settings.HEALTH_CHECK_SECRET

# =============================================================================
# TRANSCRIPT CONFIG
# =============================================================================

MAX_DURATION_FOR_STT = _settings.MAX_DURATION_FOR_STT

# Plan-aware STT duration caps (Mistral-First Phase 1)
# Voxtral can handle up to 3h audio, so tier upgrades unlock longer videos.
MAX_DURATION_FOR_STT_FREE = _settings.MAX_DURATION_FOR_STT_FREE
MAX_DURATION_FOR_STT_PRO = _settings.MAX_DURATION_FOR_STT_PRO
MAX_DURATION_FOR_STT_EXPERT = _settings.MAX_DURATION_FOR_STT_EXPERT


def get_max_stt_duration(plan: str) -> int:
    """
    Return max STT duration (seconds) allowed for the given plan.

    Free / Starter: 20 min
    Student / Pro:  40 min
    Expert:         60 min

    Unknown plans fall back to Free.
    """
    if not plan:
        return MAX_DURATION_FOR_STT_FREE
    return {
        "free": MAX_DURATION_FOR_STT_FREE,
        "starter": MAX_DURATION_FOR_STT_FREE,
        "student": MAX_DURATION_FOR_STT_PRO,
        "pro": MAX_DURATION_FOR_STT_PRO,
        "expert": MAX_DURATION_FOR_STT_EXPERT,
    }.get(plan.lower(), MAX_DURATION_FOR_STT_FREE)


TRANSCRIPT_CONFIG = {
    "circuit_breaker_failure_threshold": 5,
    "circuit_breaker_recovery_timeout": 300,
    "backoff_base": 1.0,
    "backoff_max": 30.0,
    "health_check_interval": 600,
    "instance_timeout_threshold": 3,
    "ytdlp_cookies_path": _settings.YTDLP_COOKIES_PATH,
}

# =============================================================================
# STARTUP BANNER
# =============================================================================

if __name__ != "__main__":
    _env_label = "PRODUCTION" if _settings.is_production else "DEVELOPMENT"
    logger.info(f"Deep Sight API v{VERSION} [{_env_label}]")
    logger.info(f"  Railway: {IS_RAILWAY}")
    logger.info(f"  Stripe: {STRIPE_CONFIG['ENABLED']} (test_mode={STRIPE_CONFIG['TEST_MODE']})")
    logger.info(f"  Google OAuth: {GOOGLE_OAUTH_CONFIG['ENABLED']}")
    logger.info(f"  Facebook Login: {FACEBOOK_OAUTH_CONFIG['ENABLED']}")
    logger.info(f"  Email: {EMAIL_CONFIG['ENABLED']}")
    logger.info(f"  Mistral: {'yes' if MISTRAL_API_KEY else 'no'}")
    logger.info(
        f"  Web Search (Brave+Mistral): {'yes' if is_web_search_available() else 'no'}"
        f" (Brave first: {'yes' if WEB_SEARCH_BRAVE_FIRST else 'no'})"
    )
    logger.info(f"  OpenAlex key: {'yes' if OPENALEX_API_KEY else 'no'}")
    logger.info(f"  Public data only (no scraping): {'yes' if is_public_data_only() else 'no'}")
    logger.info(f"  Supadata: {'yes' if SUPADATA_API_KEY else 'no'}")
    logger.info(f"  YouTube Proxy: {'yes' if YOUTUBE_PROXY else 'no (direct)'}")
    logger.info(
        f"  Audio: Groq={'yes' if get_groq_key() else 'no'}"
        f" OpenAI={'yes' if get_openai_key() else 'no'}"
        f" Deepgram={'yes' if get_deepgram_key() else 'no'}"
        f" AssemblyAI={'yes' if get_assemblyai_key() else 'no'}"
        f" ElevenLabs={'yes' if get_elevenlabs_key() else 'no'}"
    )
    logger.info(f"  Rate Limit: {RATE_LIMIT_ENABLED}")
    logger.warning(
        f"  Cache: Redis={'yes' if _settings.REDIS_URL else 'no (memory fallback)'} max_size={_settings.CACHE_MAX_SIZE}"
    )
    logger.info(f"  Video Cache L2: {'yes' if _settings.VPS_DATABASE_URL else 'no (VPS_DATABASE_URL not set)'}")
    logger.info(f"  Backup S3: {'yes' if _settings.AWS_ACCESS_KEY_ID else 'no'}")
