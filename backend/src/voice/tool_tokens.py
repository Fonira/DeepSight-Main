"""Jetons signés des webhooks d'outils ElevenLabs (/api/voice/tools/*).

Chaque agent ElevenLabs appelle nos outils avec un en-tête ``Authorization``
fixé à sa création. Ce jeton était l'identifiant de l'analyse ou du débat :
un entier séquentiel, donc devinable. N'importe qui pouvait lire les analyses
des autres utilisateurs et consommer leurs quotas de recherche web.

Le jeton est maintenant signé (HMAC-SHA256, clé dérivée de JWT_SECRET_KEY),
lié au type de ressource et à son identifiant, et il expire. L'identifiant
reste envoyé en clair dans le corps (``constant_value``) : seule la signature
prouve que l'appel vient d'un agent que nous avons créé.

Format : ``vt1.<kind>.<resource_id>.<exp>.<signature base64url>``
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
from typing import Optional, Union

from core.config import JWT_CONFIG

TOKEN_VERSION = "vt1"

# Un appel dure au plus 2 h (MAX_CALL_DURATION_SECONDS) et l'agent est supprimé
# à la fin de la session : 3 h laissent de la marge sans rendre le jeton éternel.
DEFAULT_TTL_SECONDS = 3 * 3600

# Types de ressources acceptés (un jeton de débat ne vaut pas pour une analyse).
KIND_SUMMARY = "summary"
KIND_DEBATE = "debate"
_KINDS = frozenset({KIND_SUMMARY, KIND_DEBATE})

_KEY_LABEL = b"deepsight-voice-tool-token-v1"

ResourceId = Union[int, str]


def _signing_key() -> bytes:
    secret = JWT_CONFIG.get("SECRET_KEY") or ""
    if not secret:
        raise RuntimeError("JWT_SECRET_KEY manquant : impossible de signer les jetons d'outils vocaux")
    # Clé dédiée : un jeton d'outil ne peut pas servir de JWT, ni l'inverse.
    return hmac.new(secret.encode("utf-8"), _KEY_LABEL, hashlib.sha256).digest()


def _signature(payload: str) -> str:
    mac = hmac.new(_signing_key(), payload.encode("utf-8"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).rstrip(b"=").decode("ascii")


def make_tool_token(
    kind: str,
    resource_id: ResourceId,
    *,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
    now: Optional[float] = None,
) -> str:
    """Crée le jeton Bearer d'un agent pour une analyse ou un débat."""
    if kind not in _KINDS:
        raise ValueError(f"type de ressource inconnu : {kind}")
    rid = str(resource_id)
    if not rid or "." in rid:
        raise ValueError("identifiant de ressource invalide")
    exp = int((time.time() if now is None else now) + ttl_seconds)
    payload = f"{TOKEN_VERSION}.{kind}.{rid}.{exp}"
    return f"{payload}.{_signature(payload)}"


def verify_tool_token(
    token: str,
    kind: str,
    resource_id: ResourceId,
    *,
    now: Optional[float] = None,
) -> bool:
    """Vrai si ``token`` a été signé par nous pour cette ressource et n'a pas expiré."""
    if not token or kind not in _KINDS:
        return False
    parts = token.split(".")
    if len(parts) != 5:
        return False
    version, token_kind, token_id, token_exp, signature = parts
    if version != TOKEN_VERSION or token_kind != kind or token_id != str(resource_id):
        return False
    try:
        exp = int(token_exp)
    except ValueError:
        return False
    if exp < (time.time() if now is None else now):
        return False
    expected = _signature(f"{version}.{token_kind}.{token_id}.{token_exp}")
    return hmac.compare_digest(expected, signature)
