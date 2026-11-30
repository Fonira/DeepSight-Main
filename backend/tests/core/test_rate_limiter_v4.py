"""Rate limiter v4 : comptage par compte, familles de routes, fenêtres longues.

Bugs couverts (audit anti-abus du 30/11/2026) :
- les limites « par utilisateur » étaient par IP (request.state.user jamais rempli) ;
- seules quelques URL exactes avaient une limite propre (chat, voix, études… : 300/min) ;
- une panne Redis renvoyait une 500 sur toutes les routes ;
- les 429 n'avaient pas d'en-têtes CORS (le front voyait une « erreur réseau »).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient

import middleware.rate_limiter as rl
from core.config import JWT_CONFIG


def _token(user_id: int, *, token_type: str = "access", minutes: int = 30, is_admin: bool = False) -> str:
    payload = {
        "sub": str(user_id),
        "type": token_type,
        "is_admin": is_admin,
        "exp": datetime.now(timezone.utc) + timedelta(minutes=minutes),
    }
    return jwt.encode(payload, JWT_CONFIG["SECRET_KEY"], algorithm="HS256")


def _auth(user_id: int, **kwargs) -> dict:
    return {"Authorization": f"Bearer {_token(user_id, **kwargs)}"}


@pytest.fixture(autouse=True)
def fresh_limiter(monkeypatch):
    """Compteurs vides et limites réduites pour chaque test."""
    monkeypatch.setattr(rl.rate_limiter, "backend", rl.InMemoryBackend())
    monkeypatch.setattr(rl.rate_limiter, "_fallback", rl.InMemoryBackend())
    limits = dict(rl.DEFAULT_LIMITS)
    limits.update(
        {"chat": (2, 60), "chat_ask": (2, 60), "auth_login": (2, 60), "global": (50, 60), "ip_flood": (1000, 60)}
    )
    monkeypatch.setattr(rl, "DEFAULT_LIMITS", limits)
    long_windows = dict(rl.LONG_WINDOWS)
    long_windows["voice_session"] = ((3, 3600),)
    monkeypatch.setattr(rl, "LONG_WINDOWS", long_windows)
    yield


def _app(*, with_cors: bool = False) -> FastAPI:
    app = FastAPI()

    @app.post("/api/chat/ask")
    async def chat():
        return {"ok": True}

    @app.post("/api/auth/login")
    async def login():
        return {"ok": True}

    @app.post("/api/voice/session")
    async def voice_session():
        return {"ok": True}

    @app.get("/api/videos/status/{task_id}")
    async def status(task_id: str):
        return {"ok": True}

    app.add_middleware(rl.RateLimitMiddleware, exclude_paths=["/health"])
    if with_cors:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=["https://www.deepsightsynthesis.com"],
            allow_methods=["*"],
            allow_headers=["*"],
        )
    return app


# ─── Classement des routes ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("method", "path", "category"),
    [
        ("POST", "/api/auth/login", "auth_login"),
        ("POST", "/api/auth/google/token", "auth_oauth"),
        ("POST", "/api/auth/apple/token", "auth_oauth"),
        # Un 429 au refresh déconnecterait l'utilisateur : limite globale seulement
        ("POST", "/api/auth/refresh", "global"),
        ("POST", "/api/videos/analyze", "analysis"),
        ("POST", "/api/videos/analyze/hybrid", "analysis"),
        ("POST", "/api/videos/analyze/guest", "analysis"),
        ("POST", "/api/playlists/analyze", "analysis"),
        ("POST", "/api/debate/create", "analysis"),
        ("POST", "/api/documents/analyze-url", "analysis"),
        ("POST", "/api/demo/analyze", "analysis"),
        ("POST", "/api/chat/ask", "chat_ask"),
        ("POST", "/api/chat/ask/stream", "chat"),
        ("POST", "/api/chat/12", "chat"),
        ("POST", "/api/videos/quick-chat", "chat"),
        ("POST", "/api/tutor/session/abc/turn", "chat"),
        ("POST", "/api/playlists/7/chat", "chat"),
        ("POST", "/api/demo/chat", "chat"),
        ("POST", "/api/voice/session", "voice_session"),
        ("POST", "/api/tts/summary/3", "tts"),
        ("POST", "/api/exports/3/audio", "tts"),
        ("POST", "/api/exports/", "export"),
        ("POST", "/api/study/quiz/3", "study"),
        ("POST", "/api/videos/study/3/mindmap", "study"),
        ("POST", "/api/search/global", "search"),
        ("POST", "/api/academic/search", "search"),
        ("POST", "/api/academic/export", "export"),
        ("GET", "/api/share/abc123", "share_read"),
        ("POST", "/api/share/abc123/beacon", "public_write"),
        ("POST", "/api/analytics/events", "public_write"),
        ("POST", "/api/contact", "public_write"),
        ("POST", "/api/voice/tools/web-search", "voice_tools"),
        # Le polling reste sur la limite globale
        ("GET", "/api/videos/status/abc", "global"),
        ("GET", "/api/chat/history/3", "global"),
        ("GET", "/api/study/review/due", "global"),
    ],
)
def test_resolve_category(method, path, category):
    assert rl.resolve_category(method, path) == category


# ─── Identité ──────────────────────────────────────────────────────────────────


class _Req:
    def __init__(self, headers: dict):
        self.headers = headers


def test_valid_access_token_identifies_the_account():
    assert rl.user_from_bearer(_Req(_auth(42))) == ("42", False)
    assert rl.user_from_bearer(_Req(_auth(7, is_admin=True))) == ("7", True)


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer not-a-jwt"},
        {"Authorization": "Bearer ds_live_abcdef"},
        {"Authorization": "Bearer vt1.summary.42.999.sig"},
        {"Authorization": "Basic dXNlcjpwYXNz"},
    ],
)
def test_no_account_without_valid_access_token(headers):
    assert rl.user_from_bearer(_Req(headers)) == (None, False)


def test_refresh_expired_and_forged_tokens_are_ignored():
    assert rl.user_from_bearer(_Req(_auth(1, token_type="refresh"))) == (None, False)
    assert rl.user_from_bearer(_Req(_auth(1, minutes=-5))) == (None, False)
    forged = jwt.encode(
        {"sub": "1", "type": "access", "exp": datetime.now(timezone.utc) + timedelta(minutes=5)},
        "another-secret-that-is-long-enough-123",
        algorithm="HS256",
    )
    assert rl.user_from_bearer(_Req({"Authorization": f"Bearer {forged}"})) == (None, False)


@pytest.mark.parametrize(
    ("ip", "bucket"),
    [
        ("203.0.113.7", "203.0.113.7"),
        ("2001:db8:1:2:aaaa::1", "2001:db8:1:2::/64"),
        ("2001:db8:1:2:ffff:ffff:ffff:ffff", "2001:db8:1:2::/64"),
        ("::ffff:198.51.100.4", "198.51.100.4"),
        ("unknown", "unknown"),
    ],
)
def test_ip_bucket(ip, bucket):
    assert rl.ip_bucket(ip) == bucket


# ─── Middleware ────────────────────────────────────────────────────────────────


def test_chat_limit_is_per_account_not_per_ip():
    client = TestClient(_app())
    alice, bob = _auth(1), _auth(2)
    assert client.post("/api/chat/ask", headers=alice).status_code == 200
    assert client.post("/api/chat/ask", headers=alice).status_code == 200
    blocked = client.post("/api/chat/ask", headers=alice)
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) > 0
    # Même IP, autre compte : son propre compteur
    assert client.post("/api/chat/ask", headers=bob).status_code == 200


def test_login_is_counted_per_ip_even_with_tokens():
    client = TestClient(_app())
    assert client.post("/api/auth/login", headers=_auth(1)).status_code == 200
    assert client.post("/api/auth/login", headers=_auth(2)).status_code == 200
    # Changer de jeton ne donne pas d'essais de plus
    assert client.post("/api/auth/login", headers=_auth(3)).status_code == 429


def test_forwarded_for_is_used_for_anonymous_clients():
    client = TestClient(_app())
    for _ in range(2):
        assert client.post("/api/auth/login", headers={"X-Forwarded-For": "198.51.100.1"}).status_code == 200
    assert client.post("/api/auth/login", headers={"X-Forwarded-For": "198.51.100.1"}).status_code == 429
    assert client.post("/api/auth/login", headers={"X-Forwarded-For": "198.51.100.2"}).status_code == 200


def test_ipv6_clients_share_their_64_prefix():
    client = TestClient(_app())
    for suffix in ("1", "2"):
        response = client.post("/api/auth/login", headers={"X-Forwarded-For": f"2001:db8:5:6::{suffix}"})
        assert response.status_code == 200
    assert client.post("/api/auth/login", headers={"X-Forwarded-For": "2001:db8:5:6::99"}).status_code == 429


def test_long_window_blocks_a_slow_steady_script():
    client = TestClient(_app())
    alice = _auth(1)
    # Fenêtre principale voice_session = 4/min, fenêtre longue réduite à 3/h
    for _ in range(3):
        assert client.post("/api/voice/session", headers=alice).status_code == 200
    blocked = client.post("/api/voice/session", headers=alice)
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) > 60


def test_admin_gets_a_higher_limit():
    client = TestClient(_app())
    admin = _auth(9, is_admin=True)
    for _ in range(5):
        assert client.post("/api/chat/ask", headers=admin).status_code == 200


def test_ip_flood_cap_applies_across_accounts(monkeypatch):
    limits = dict(rl.DEFAULT_LIMITS)
    limits["ip_flood"] = (3, 60)
    monkeypatch.setattr(rl, "DEFAULT_LIMITS", limits)
    client = TestClient(_app())
    for user_id in range(3):
        assert client.get("/api/videos/status/x", headers=_auth(user_id)).status_code == 200
    assert client.get("/api/videos/status/x", headers=_auth(99)).status_code == 429


def test_backend_failure_falls_back_instead_of_500(monkeypatch):
    class BrokenBackend(rl.RateLimiterBackend):
        async def check_and_increment(self, key, limit, window_seconds):
            raise ConnectionError("redis down")

    monkeypatch.setattr(rl.rate_limiter, "backend", BrokenBackend())
    client = TestClient(_app())
    alice = _auth(1)
    assert client.post("/api/chat/ask", headers=alice).status_code == 200
    assert client.post("/api/chat/ask", headers=alice).status_code == 200
    # Le compteur local prend le relais : la limite reste appliquée
    assert client.post("/api/chat/ask", headers=alice).status_code == 429


def test_preflight_is_not_counted():
    client = TestClient(_app(with_cors=True))
    preflight = {
        "Origin": "https://www.deepsightsynthesis.com",
        "Access-Control-Request-Method": "POST",
    }
    for _ in range(5):
        assert client.options("/api/auth/login", headers=preflight).status_code == 200
    assert client.post("/api/auth/login").status_code == 200


def test_429_carries_cors_headers_when_cors_is_outermost():
    client = TestClient(_app(with_cors=True))
    origin = {"Origin": "https://www.deepsightsynthesis.com"}
    client.post("/api/auth/login", headers=origin)
    client.post("/api/auth/login", headers=origin)
    blocked = client.post("/api/auth/login", headers=origin)
    assert blocked.status_code == 429
    assert blocked.headers["access-control-allow-origin"] == "https://www.deepsightsynthesis.com"


def test_main_app_adds_cors_last():
    """Dans main.py, CORS doit envelopper le rate limiter."""
    from main import app

    names = [m.cls.__name__ for m in app.user_middleware]
    assert names[0] == "CORSMiddleware"
    assert names.index("CORSMiddleware") < names.index("RateLimitMiddleware")
