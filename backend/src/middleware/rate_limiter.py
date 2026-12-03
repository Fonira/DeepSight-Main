"""
╔════════════════════════════════════════════════════════════════════════════════════╗
║  🚦 RATE LIMITER MIDDLEWARE v4.0 — Protection contre les abus                      ║
╠════════════════════════════════════════════════════════════════════════════════════╣
║  FONCTIONNALITÉS:                                                                  ║
║  • 📊 Sliding window rate limiting (précis), plusieurs fenêtres par catégorie     ║
║  • 👤 Compté par compte (JWT d'accès vérifié) sinon par IP (/64 en IPv6)          ║
║  • 🎯 Catégories par famille de routes coûteuses (analyse, chat, voix, …)         ║
║  • 🌊 Plafond par IP sur toutes les requêtes, même authentifiées                  ║
║  • 📈 Headers de quota standards (X-RateLimit-*)                                  ║
║  • 💾 Backend Redis, repli in-memory si Redis échoue (jamais de 500)              ║
║  • 🧹 Auto-cleanup des entrées expirées (toutes les 5 min)                       ║
║  • 📦 Mémoire bornée: max 10000 clés, LRU eviction                              ║
╚════════════════════════════════════════════════════════════════════════════════════╝

v4.0 : avant, les limites « par utilisateur » étaient en réalité par IP
(``request.state.user`` n'est jamais rempli avant le middleware) et seules
quelques URL exactes étaient classées : toutes les autres routes coûteuses
(chat, voix, études, recherche, tuteur…) n'avaient que la limite globale.

IP du client : Caddy est le seul point d'entrée (le port 8080 n'est pas
publié) et remplace l'en-tête X-Forwarded-For par l'IP réelle ; uvicorn
(--proxy-headers) la recopie dans ``request.client.host``.
"""

import asyncio
import ipaddress
import logging
import re
import time
from collections import OrderedDict
from dataclasses import dataclass
from functools import wraps
from typing import Callable, Optional, Tuple

import jwt
from fastapi import HTTPException, Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

# Logger dédié aux violations de rate limit
rate_limit_logger = logging.getLogger("rate_limit")
rate_limit_logger.setLevel(logging.WARNING)

# Max tracked keys (LRU eviction beyond this)
MAX_TRACKED_KEYS = 10_000

# Auto-cleanup interval (seconds)
CLEANUP_INTERVAL = 300  # 5 minutes

# ═══════════════════════════════════════════════════════════════════════════════
# 📊 CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

# Fenêtre principale par catégorie (requests, window_seconds)
DEFAULT_LIMITS = {
    # Une page du site déclenche ~30 appels API au chargement, plus le polling
    # des analyses : 300/min laisse de la marge à un usage normal.
    "global": (300, 60),  # 300 req/min par compte (ou par IP sans compte)
    # Toutes requêtes confondues, par IP, même avec plusieurs comptes.
    "ip_flood": (1200, 60),
    "auth_login": (5, 60),  # 5 tentatives de login/min par IP
    "auth_register": (3, 60),  # 3 inscriptions/min par IP (anti-spam)
    "auth_oauth": (20, 60),  # connexions Google/Apple par IP
    "analysis": (10, 60),  # 10 analyses/min par compte
    "chat": (20, 60),  # 20 messages chat/min par compte
    "chat_ask": (20, 60),  # 20 questions/min par compte
    "voice_session": (4, 60),  # créations d'appel vocal (agent ElevenLabs)
    "dictation": (20, 60),  # dictées transcrites par Voxtral (Mistral)
    "study": (20, 60),  # flashcards / quiz / cartes mentales générés
    "search": (60, 60),  # recherche web, sémantique, académique
    "api": (100, 60),  # 100 appels API/min
    "export": (20, 60),  # 20 exports/min
    "tts": (10, 60),  # 10 TTS/min
    "screenshot": (5, 60),  # 5 détections/min (base64 lourd, coût Mistral OCR+Vision)
    "share_read": (60, 60),  # 60 consultations/min par IP (public, burst-friendly)
    "share_create": (10, 60),  # 10 créations/min par user (évite spam de tokens)
    "public_write": (30, 60),  # analytics, beacons, contact (sans compte)
    "auth_sensitive": (5, 60),  # 5/min — reset-password, verify-email, change-password
    "auth_email_trigger": (3, 60),  # 3/min — forgot-password, resend-verification (anti-spam email)
    # Webhooks des outils ElevenLabs : tous les appels en cours arrivent des
    # mêmes IP ElevenLabs, protégés par un jeton signé (voice/tool_tokens.py).
    "voice_tools": (3000, 60),
}

# Fenêtres longues en plus de la fenêtre principale : un script régulier
# (une requête toutes les 10 s, 24 h sur 24) ne dépasse jamais la limite
# à la minute. Les seuils par IP restent larges : un campus ou un opérateur
# mobile (CGNAT) met beaucoup d'utilisateurs derrière une même IP. Le
# bruteforce sur un compte est freiné par compte (auth/login_throttle.py).
# Le refresh n'a pas de catégorie : un 429 y déconnecterait l'utilisateur.
LONG_WINDOWS: dict[str, tuple[tuple[int, int], ...]] = {
    "auth_login": ((100, 3600),),
    "auth_register": ((50, 86400),),
    "auth_oauth": ((200, 3600),),
    "auth_sensitive": ((30, 3600),),
    "auth_email_trigger": ((10, 3600),),
    "analysis": ((60, 3600),),
    "chat": ((300, 3600),),
    "chat_ask": ((300, 3600),),
    "voice_session": ((20, 3600),),
    "dictation": ((200, 3600),),
    "study": ((200, 3600),),
    "tts": ((100, 3600),),
    "screenshot": ((60, 3600),),
    "share_create": ((100, 86400),),
    "public_write": ((500, 3600),),
}

# Catégories toujours comptées par IP. Pour l'auth, un jeton valide ne doit
# pas ouvrir un compteur à part : sinon, avec 100 comptes, on aurait 100 fois
# plus d'essais de mot de passe depuis la même IP.
IP_KEYED_CATEGORIES = frozenset(
    {
        "ip_flood",
        "auth_login",
        "auth_register",
        "auth_oauth",
        "auth_sensitive",
        "auth_email_trigger",
        "share_read",
        "public_write",
        "voice_tools",
    }
)

# IPs whitelistées (pas de rate limiting)
WHITELISTED_IPS = {"127.0.0.1", "::1"}

# Limites par plan utilisateur (multiplicateur). Le plan n'est pas dans le JWT :
# seuls l'admin (claim is_admin) et les appels explicites utilisent ce tableau.
PLAN_MULTIPLIERS = {
    "free": 1.0,
    "starter": 2.0,
    "pro": 5.0,
    "expert": 10.0,
    "unlimited": 100.0,  # Effectivement illimité
}
ADMIN_MULTIPLIER = 10.0

# Endpoints exacts et leurs catégories (toutes méthodes)
ENDPOINT_CATEGORIES = {
    "/api/auth/login": "auth_login",
    "/api/auth/register": "auth_register",
    "/api/auth/forgot-password": "auth_email_trigger",
    "/api/auth/resend-verification": "auth_email_trigger",
    "/api/auth/reset-password": "auth_sensitive",
    "/api/auth/verify-email": "auth_sensitive",
    "/api/auth/change-password": "auth_sensitive",
    # Codes 2FA : 5/min et 30/h par IP, en plus du blocage par compte (auth/two_factor.py)
    "/api/auth/2fa/verify": "auth_sensitive",
    "/api/auth/2fa/enable": "auth_sensitive",
    "/api/auth/2fa/disable": "auth_sensitive",
    "/api/videos/analyze": "analysis",
    "/api/videos/stream": "analysis",
    "/api/chat": "chat",
    "/api/chat/message": "chat",
    "/api/chat/ask": "chat_ask",
    "/api/export": "export",
    "/api/tts": "tts",
    "/api/dictation/transcribe": "dictation",
    "/api/images/detect": "screenshot",
    "/api/share": "share_create",
}

_POST = frozenset({"POST", "PUT", "PATCH"})
_GET = frozenset({"GET"})
_ANY = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE"})

# Règles par famille de routes, après ENDPOINT_CATEGORIES, dans l'ordre :
# la première qui correspond gagne. Seules les écritures sont classées : le
# polling (GET) des analyses reste sur la limite globale.
_PATH_RULES: tuple[tuple[frozenset, "re.Pattern[str]", str], ...] = tuple(
    (methods, re.compile(pattern), category)
    for methods, pattern, category in (
        (_ANY, r"^/api/voice/tools/", "voice_tools"),
        # Auth
        (_POST, r"^/api/auth/(google|apple)/(token|callback)$", "auth_oauth"),
        (_POST, r"^/api/auth/oauth/exchange$", "auth_oauth"),
        (_GET, r"^/api/auth/(google|facebook|gitlab)/(login|callback)$", "auth_oauth"),
        (_POST, r"^/api/auth/reauth$", "auth_sensitive"),
        # Analyses (Mistral + transcription Supadata/STT)
        (_POST, r"^/api/videos/analyze", "analysis"),
        (_POST, r"^/api/videos/reliability/analyze$", "analysis"),
        (_POST, r"^/api/videos/summary/[^/]+/enrich$", "analysis"),
        (_POST, r"^/api/playlists/(analyze|analyze-corpus|corpus/analyze)$", "analysis"),
        (_POST, r"^/api/playlists/[^/]+/corpus-summary$", "analysis"),
        (_POST, r"^/api/batch/", "analysis"),
        (_POST, r"^/api/debate/(create|[^/]+/add-perspective|[^/]+/generate-miro-board)$", "analysis"),
        (_POST, r"^/api/comparison/", "analysis"),
        (_POST, r"^/api/documents/", "analysis"),
        (_POST, r"^/api/hub/workspaces$", "analysis"),
        (_POST, r"^/api/geo/", "analysis"),
        (_POST, r"^/api/demo/analyze$", "analysis"),
        (_POST, r"^/api/v1/(analyze|batch/analyze)$", "analysis"),
        # Chat, tuteur (Mistral, Perplexity)
        (_POST, r"^/api/chat/", "chat"),
        (_POST, r"^/api/videos/quick-chat", "chat"),
        (_POST, r"^/api/playlists/[^/]+/chat$", "chat"),
        (_POST, r"^/api/debate/(chat|[^/]+/chat)$", "chat"),
        (_POST, r"^/api/tutor/", "chat"),
        (_POST, r"^/api/demo/chat$", "chat"),
        (_POST, r"^/api/v1/chat$", "chat"),
        (_POST, r"^/api/search/explain-passage$", "chat"),
        # Voix (ElevenLabs)
        (_POST, r"^/api/voice/session$", "voice_session"),
        (_POST, r"^/api/tts", "tts"),
        (_POST, r"^/api/exports/[^/]+/audio$", "tts"),
        # Outils d'étude générés
        (_POST, r"^/api/study/(all|flashcards|quiz|mindmap)/", "study"),
        (_POST, r"^/api/videos/study/", "study"),
        # Exports
        (_POST, r"^/api/academic/export$", "export"),
        (_POST, r"^/api/exports", "export"),
        # Recherche (Brave, embeddings, sources académiques)
        (_POST, r"^/api/search/", "search"),
        (_POST, r"^/api/videos/discover", "search"),
        (_POST, r"^/api/academic/", "search"),
        (_POST, r"^/api/tournesol/search$", "search"),
        # Partage public et écritures sans compte
        (_POST, r"^/api/share/[^/]+/beacon$", "public_write"),
        (_GET, r"^/api/share/[^/]+", "share_read"),
        (_POST, r"^/api/analytics/events$", "public_write"),
        (_POST, r"^/api/contact$", "public_write"),
    )
)


def resolve_category(method: str, path: str) -> str:
    """Catégorie de rate limit d'une requête (``global`` par défaut)."""
    exact = ENDPOINT_CATEGORIES.get(path)
    if exact:
        return exact
    method = method.upper()
    for methods, pattern, category in _PATH_RULES:
        if method in methods and pattern.match(path):
            return category
    return "global"


# ═══════════════════════════════════════════════════════════════════════════════
# 👤 IDENTITÉ DU CLIENT
# ═══════════════════════════════════════════════════════════════════════════════


def get_client_ip(request: Request) -> str:
    """IP du client telle que transmise par Caddy (voir l'en-tête du module)."""
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        first = forwarded.split(",")[0].strip()
        if first:
            return first
    return request.client.host if request.client else "unknown"


def ip_bucket(ip: str) -> str:
    """Clé de comptage d'une IP : l'adresse en IPv4, le préfixe /64 en IPv6.

    Un client IPv6 dispose en général d'un /64 entier : compter chaque
    adresse séparément permettrait d'en changer à chaque requête.
    """
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.ipv4_mapped:
            return str(addr.ipv4_mapped)
        return str(ipaddress.ip_network(f"{addr}/64", strict=False))
    return str(addr)


@dataclass
class ClientIdentity:
    """Qui envoie la requête, du point de vue du rate limiter."""

    ip: str
    user_id: Optional[str] = None
    is_admin: bool = False

    @property
    def ip_key(self) -> str:
        return f"ip:{ip_bucket(self.ip)}"

    @property
    def key(self) -> str:
        return f"user:{self.user_id}" if self.user_id else self.ip_key


def _jwt_secret() -> Optional[str]:
    try:
        from core.config import JWT_CONFIG

        return JWT_CONFIG.get("SECRET_KEY") or None
    except Exception:  # pragma: no cover - config import failure
        return None


def user_from_bearer(request: Request) -> Tuple[Optional[str], bool]:
    """(user_id, is_admin) d'un JWT d'accès valide dans Authorization, sinon (None, False).

    Seule la signature et l'expiration sont vérifiées (pas la base) : il s'agit
    de compter les requêtes par compte, l'endpoint fait sa propre
    authentification. Les clés API (ds_live_…) et les jetons d'outils vocaux
    ne sont pas des JWT : ils restent comptés par IP.
    """
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        return None, False
    token = auth[7:].strip()
    if token.count(".") != 2:
        return None, False
    secret = _jwt_secret()
    if not secret:
        return None, False
    try:
        payload = jwt.decode(token, secret, algorithms=["HS256"], options={"require": ["exp", "sub"]})
    except jwt.PyJWTError:
        return None, False
    if payload.get("type") != "access":
        return None, False
    return str(payload["sub"]), bool(payload.get("is_admin"))


def identify(request: Request) -> ClientIdentity:
    user_id, is_admin = user_from_bearer(request)
    return ClientIdentity(ip=get_client_ip(request), user_id=user_id, is_admin=is_admin)


# ═══════════════════════════════════════════════════════════════════════════════
# 📊 TYPES
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass
class RateLimitResult:
    """Résultat d'une vérification de rate limit"""

    allowed: bool
    limit: int
    remaining: int
    reset_at: int  # Unix timestamp
    retry_after: Optional[int] = None  # Seconds until reset


@dataclass
class RateLimitConfig:
    """Configuration d'un rate limiter"""

    requests: int
    window_seconds: int
    key_prefix: str = ""


# ═══════════════════════════════════════════════════════════════════════════════
# 💾 RATE LIMITER BACKEND
# ═══════════════════════════════════════════════════════════════════════════════


class RateLimiterBackend:
    """Backend abstrait pour le rate limiting"""

    async def check_and_increment(self, key: str, limit: int, window_seconds: int) -> RateLimitResult:
        raise NotImplementedError


class InMemoryBackend(RateLimiterBackend):
    """Backend in-memory avec sliding window, LRU eviction et auto-cleanup."""

    # Les clés des fenêtres longues contiennent leur durée (":3600s:") : le
    # nettoyage ne doit pas effacer un compteur horaire ou journalier en cours.
    _WINDOW_IN_KEY = re.compile(r":(\d+)s:")
    DEFAULT_CLEANUP_WINDOW = 120

    @classmethod
    def _cleanup_window(cls, key: str) -> int:
        match = cls._WINDOW_IN_KEY.search(key)
        return int(match.group(1)) if match else cls.DEFAULT_CLEANUP_WINDOW

    def __init__(self, max_keys: int = MAX_TRACKED_KEYS):
        self.requests: OrderedDict[str, list] = OrderedDict()
        self._lock = asyncio.Lock()
        self._max_keys = max_keys
        self._last_cleanup = time.time()
        self._cleanup_task: Optional[asyncio.Task] = None

    def start_cleanup_loop(self):
        """Start the periodic cleanup background task."""
        if self._cleanup_task is None or self._cleanup_task.done():
            self._cleanup_task = asyncio.create_task(self._cleanup_loop())

    async def _cleanup_loop(self):
        """Remove expired entries every CLEANUP_INTERVAL seconds."""
        while True:
            await asyncio.sleep(CLEANUP_INTERVAL)
            await self._cleanup_expired()

    async def _cleanup_expired(self):
        """Remove all keys with no timestamps left in their window."""
        async with self._lock:
            now = time.time()
            keys_to_delete = []
            for key, timestamps in self.requests.items():
                cutoff = now - self._cleanup_window(key)
                fresh = [ts for ts in timestamps if ts > cutoff]
                if not fresh:
                    keys_to_delete.append(key)
                else:
                    self.requests[key] = fresh
            for key in keys_to_delete:
                del self.requests[key]
            if keys_to_delete:
                rate_limit_logger.info(
                    f"Cleanup: removed {len(keys_to_delete)} expired keys, {len(self.requests)} active keys remaining"
                )

    def _evict_lru(self):
        """Evict oldest keys when max_keys is exceeded (called under lock)."""
        while len(self.requests) > self._max_keys:
            self.requests.popitem(last=False)  # Remove oldest (LRU)

    async def check_and_increment(self, key: str, limit: int, window_seconds: int) -> RateLimitResult:
        async with self._lock:
            now = time.time()
            window_start = now - window_seconds

            # Initialize or clean old requests
            if key not in self.requests:
                self.requests[key] = []
                # LRU eviction if at capacity
                self._evict_lru()
            else:
                # Move to end (most recently used)
                self.requests.move_to_end(key)

            # Remove expired timestamps
            self.requests[key] = [ts for ts in self.requests[key] if ts > window_start]

            current_count = len(self.requests[key])
            reset_at = int(now + window_seconds)

            if current_count >= limit:
                # Rate limited
                oldest = min(self.requests[key]) if self.requests[key] else now
                retry_after = int(oldest + window_seconds - now) + 1

                return RateLimitResult(
                    allowed=False,
                    limit=limit,
                    remaining=0,
                    reset_at=reset_at,
                    retry_after=retry_after,
                )

            # Add current request
            self.requests[key].append(now)

            return RateLimitResult(
                allowed=True,
                limit=limit,
                remaining=limit - current_count - 1,
                reset_at=reset_at,
            )


class RedisBackend(RateLimiterBackend):
    """Backend Redis avec sliding window précis"""

    def __init__(self, redis_client):
        self.redis = redis_client

    async def check_and_increment(self, key: str, limit: int, window_seconds: int) -> RateLimitResult:
        now = time.time()
        window_start = now - window_seconds
        member = f"{now:.6f}"

        # Use Redis sorted set for sliding window
        pipe = self.redis.pipeline()

        # Remove old entries
        pipe.zremrangebyscore(key, 0, window_start)

        # Count current entries
        pipe.zcount(key, window_start, now)

        # Add current request
        pipe.zadd(key, {member: now})

        # Set expiry
        pipe.expire(key, window_seconds + 1)

        results = await pipe.execute()
        current_count = results[1]

        reset_at = int(now + window_seconds)

        if current_count >= limit:
            # Rate limited - remove the request we just added
            await self.redis.zrem(key, member)

            # Find retry_after
            oldest = await self.redis.zrange(key, 0, 0, withscores=True)
            retry_after = int(oldest[0][1] + window_seconds - now) + 1 if oldest else window_seconds

            return RateLimitResult(
                allowed=False,
                limit=limit,
                remaining=0,
                reset_at=reset_at,
                retry_after=retry_after,
            )

        return RateLimitResult(
            allowed=True,
            limit=limit,
            remaining=limit - current_count - 1,
            reset_at=reset_at,
        )


# ═══════════════════════════════════════════════════════════════════════════════
# 🚦 RATE LIMITER SERVICE
# ═══════════════════════════════════════════════════════════════════════════════


class RateLimiter:
    """
    Service de rate limiting avec support multi-backend.
    """

    _instance: Optional["RateLimiter"] = None

    # Un log d'erreur backend au plus toutes les 60 s (Redis en panne = chaque requête).
    _BACKEND_ERROR_LOG_INTERVAL = 60.0

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self):
        if hasattr(self, "_initialized"):
            return

        self._initialized = True
        self.backend: RateLimiterBackend = InMemoryBackend()
        self._fallback = InMemoryBackend()
        self._redis_available = False
        self._last_backend_error_log = 0.0

    async def init_redis(self, redis_url: str):
        """Initialize Redis backend"""
        try:
            import redis.asyncio as redis

            client = redis.from_url(redis_url, decode_responses=True)
            await client.ping()
            self.backend = RedisBackend(client)
            self._redis_available = True
            print("✅ [RATE_LIMITER] Redis backend initialized", flush=True)
        except Exception as e:
            print(f"⚠️ [RATE_LIMITER] Redis unavailable, using in-memory: {e}", flush=True)

    def _windows(self, category: str, multiplier: float) -> list[Tuple[int, int]]:
        base = DEFAULT_LIMITS.get(category, DEFAULT_LIMITS["global"])
        windows = [base, *LONG_WINDOWS.get(category, ())]
        return [(max(1, int(limit * multiplier)), window) for limit, window in windows]

    def _get_limit_for_category(self, category: str, user_plan: str = "free") -> Tuple[int, int]:
        """Get the main rate limit (requests, window) for a category and plan"""
        return self._windows(category, PLAN_MULTIPLIERS.get(user_plan, 1.0))[0]

    async def _check_window(self, key: str, limit: int, window: int) -> RateLimitResult:
        try:
            return await self.backend.check_and_increment(key, limit, window)
        except Exception as exc:
            # Redis en panne : on continue avec un compteur local plutôt que de
            # renvoyer une 500 sur toutes les routes.
            now = time.monotonic()
            if now - self._last_backend_error_log > self._BACKEND_ERROR_LOG_INTERVAL:
                self._last_backend_error_log = now
                rate_limit_logger.error(f"Rate limiter backend error, using in-memory fallback: {exc}")
            return await self._fallback.check_and_increment(key, limit, window)

    async def check(
        self,
        key: str,
        category: str = "global",
        user_plan: str = "free",
        multiplier: Optional[float] = None,
    ) -> RateLimitResult:
        """
        Check if request is allowed and increment counter, for every window
        of the category (main window first, then LONG_WINDOWS).

        Args:
            key: Unique identifier (e.g., "user:42", "ip:1.2.3.4")
            category: Rate limit category
            user_plan: User's subscription plan (multiplier)
            multiplier: Explicit multiplier, overrides user_plan
        """
        factor = multiplier if multiplier is not None else PLAN_MULTIPLIERS.get(user_plan, 1.0)
        windows = self._windows(category, factor)
        main_limit, main_window = windows[0]
        # La fenêtre principale garde la clé historique.
        main = await self._check_window(f"ratelimit:{category}:{key}", main_limit, main_window)
        if not main.allowed:
            return main
        for limit, window in windows[1:]:
            result = await self._check_window(f"ratelimit:{category}:{window}s:{key}", limit, window)
            if not result.allowed:
                return result
        return main

    async def check_identity(self, identity: ClientIdentity, category: str) -> RateLimitResult:
        if category in IP_KEYED_CATEGORIES:
            return await self.check(identity.ip_key, category, multiplier=1.0)
        multiplier = ADMIN_MULTIPLIER if identity.is_admin else 1.0
        return await self.check(identity.key, category, multiplier=multiplier)

    async def check_request(
        self,
        request: Request,
        category: Optional[str] = None,
    ) -> RateLimitResult:
        """
        Check rate limit for a FastAPI request.

        Automatically extracts the account (verified access JWT) or the IP.
        """
        if category is None:
            category = resolve_category(request.method, request.url.path)
        return await self.check_identity(identify(request), category)


# Singleton instance
rate_limiter = RateLimiter()


# ═══════════════════════════════════════════════════════════════════════════════
# 🔧 FASTAPI MIDDLEWARE
# ═══════════════════════════════════════════════════════════════════════════════


def _too_many_requests(result: RateLimitResult) -> JSONResponse:
    return JSONResponse(
        status_code=429,
        content={
            "detail": "Rate limit exceeded",
            "retry_after": result.retry_after,
            "message": f"Trop de requêtes. Réessayez dans {result.retry_after} secondes.",
        },
        headers={
            "X-RateLimit-Limit": str(result.limit),
            "X-RateLimit-Remaining": "0",
            "X-RateLimit-Reset": str(result.reset_at),
            "Retry-After": str(result.retry_after),
        },
    )


class RateLimitMiddleware(BaseHTTPMiddleware):
    """
    Middleware FastAPI pour le rate limiting automatique.
    """

    def __init__(self, app, exclude_paths: list = None):
        super().__init__(app)
        self.exclude_paths = exclude_paths or [
            "/health",
            "/docs",
            "/openapi.json",
            "/static",
        ]

    def _is_excluded(self, path: str) -> bool:
        """Préfixe pour les chemins exclus, sauf "/" qui ne vaut que pour la racine.

        Sans ce cas particulier, "/" (préfixe de toutes les URLs) exemptait
        toutes les routes, y compris login/register, du rate limiting.
        """
        for excluded in self.exclude_paths:
            if excluded == "/":
                if path == "/":
                    return True
            elif path == excluded or path.startswith(excluded.rstrip("/") + "/"):
                return True
        return False

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        path = request.url.path
        # Préflights CORS et chemins exclus : jamais comptés
        if request.method == "OPTIONS" or self._is_excluded(path):
            return await call_next(request)

        identity = identify(request)
        if identity.ip in WHITELISTED_IPS:
            return await call_next(request)

        category = resolve_category(request.method, path)

        # Plafond par IP, même pour des requêtes authentifiées (plusieurs comptes
        # depuis une machine). Les webhooks ElevenLabs ont leur propre plafond.
        if category != "voice_tools":
            flood = await rate_limiter.check_identity(identity, "ip_flood")
            if not flood.allowed:
                rate_limit_logger.warning(
                    f"🚫 IP flood limit exceeded: {request.method} {path} | ip={identity.ip} | "
                    f"limit={flood.limit} | retry_after={flood.retry_after}s"
                )
                return _too_many_requests(flood)

        result = await rate_limiter.check_identity(identity, category)

        if not result.allowed:
            # 📝 Log la violation pour monitoring
            who = f"user_id={identity.user_id}" if identity.user_id else f"ip={identity.ip}"
            rate_limit_logger.warning(
                f"🚫 Rate limit exceeded: {request.method} {path} | category={category} | "
                f"{who} | limit={result.limit} | retry_after={result.retry_after}s"
            )
            return _too_many_requests(result)

        # Process request
        response = await call_next(request)

        # Add rate limit headers to response
        response.headers["X-RateLimit-Limit"] = str(result.limit)
        response.headers["X-RateLimit-Remaining"] = str(result.remaining)
        response.headers["X-RateLimit-Reset"] = str(result.reset_at)

        return response


# ═══════════════════════════════════════════════════════════════════════════════
# 🎨 DECORATOR FOR ROUTES
# ═══════════════════════════════════════════════════════════════════════════════


def rate_limit(
    category: str = "global",
    requests: Optional[int] = None,
    window_seconds: Optional[int] = None,
):
    """
    Decorator for rate limiting specific routes.

    Usage:
        @router.post("/analyze")
        @rate_limit(category="analysis")
        async def analyze(request: Request):
            ...
    """

    def decorator(func: Callable) -> Callable:
        @wraps(func)
        async def wrapper(*args, **kwargs):
            # Find request in args/kwargs
            request = None
            for arg in args:
                if isinstance(arg, Request):
                    request = arg
                    break
            if not request:
                request = kwargs.get("request")

            if not request:
                # No request found, skip rate limiting
                return await func(*args, **kwargs)

            # Check rate limit
            result = await rate_limiter.check_request(request, category)

            if not result.allowed:
                raise HTTPException(
                    status_code=429,
                    detail={
                        "message": "Rate limit exceeded",
                        "retry_after": result.retry_after,
                    },
                    headers={
                        "Retry-After": str(result.retry_after),
                    },
                )

            return await func(*args, **kwargs)

        return wrapper

    return decorator


# ═══════════════════════════════════════════════════════════════════════════════
# 🔌 FASTAPI INTEGRATION
# ═══════════════════════════════════════════════════════════════════════════════


async def init_rate_limiter(redis_url: Optional[str] = None):
    """Initialize rate limiter with Redis if available, start cleanup loop."""
    if redis_url:
        await rate_limiter.init_redis(redis_url)
    # Start auto-cleanup for in-memory backends (fallback included)
    if isinstance(rate_limiter.backend, InMemoryBackend):
        rate_limiter.backend.start_cleanup_loop()
    rate_limiter._fallback.start_cleanup_loop()


def add_rate_limiting(app, exclude_paths: list = None):
    """Add rate limiting middleware to FastAPI app"""
    app.add_middleware(RateLimitMiddleware, exclude_paths=exclude_paths)


# ═══════════════════════════════════════════════════════════════════════════════
# 📤 DEPENDENCY FOR ROUTES
# ═══════════════════════════════════════════════════════════════════════════════


async def check_rate_limit(
    request: Request,
    category: str = "global",
) -> RateLimitResult:
    """
    FastAPI dependency for checking rate limits.

    Usage:
        @router.post("/analyze")
        async def analyze(
            request: Request,
            rate_check: RateLimitResult = Depends(lambda r: check_rate_limit(r, "analysis"))
        ):
            ...
    """
    result = await rate_limiter.check_request(request, category)

    if not result.allowed:
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded",
            headers={"Retry-After": str(result.retry_after)},
        )

    return result
