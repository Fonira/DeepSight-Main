"""
Sous-traitants RGPD — source de vérité du backend.

Règle : un fournisseur ne reçoit des données que s'il est déclaré publiquement
sur /legal/sub-processors (frontend/src/pages/LegalSubProcessors.tsx).

- DECLARED_SUBPROCESSORS : noms exacts affichés sur la page légale.
  tests/test_subprocessors.py vérifie que les deux listes concordent.
- BLOCKED_PROVIDER_ENV_KEYS : fournisseurs non déclarés. Leurs clés sont
  neutralisées au démarrage (os.environ, puis valeurs lues dans .env), même
  si elles restent dans l'environnement Docker : aucun appel n'est possible.
- PURGE_ONLY_KEYS : clés d'un ancien sous-traitant, retirées de l'environnement
  comme les autres mais gardées en mémoire pour un seul usage : effacer les
  données qu'il détient encore (privacy/elevenlabs_purge.py, via purge_key).

Pour activer un nouveau fournisseur :
  1. le retirer de BLOCKED_PROVIDER_ENV_KEYS ;
  2. l'ajouter à DECLARED_SUBPROCESSORS ;
  3. l'ajouter à LegalSubProcessors.tsx et au registre (docs/rgpd/).

Ce module n'importe pas core.logging : il doit tourner avant lui (core.logging
branche Axiom à l'import si AXIOM_TOKEN est défini).
"""

from __future__ import annotations

import logging
import os
from collections.abc import Iterable, MutableMapping
from typing import Any, Final

logger = logging.getLogger(__name__)

DECLARED_SUBPROCESSORS: Final[tuple[str, ...]] = (
    "netcup",
    "Cloudflare R2",
    "Mistral AI",
    "Supadata",
    "Stripe",
    "Resend",
    "Expo",
    "Brave Search",
    "Sentry",
    "PostHog",
)

BLOCKED_PROVIDER_ENV_KEYS: Final[dict[str, tuple[str, ...]]] = {
    "ElevenLabs": ("ELEVENLABS_API_KEY",),
    "DeepSeek": ("DEEPSEEK_API_KEY",),
    "Groq": ("GROQ_API_KEY",),
    "OpenAI": ("OPENAI_API_KEY",),
    "Anthropic": ("ANTHROPIC_API_KEY",),
    "Google Gemini": ("GEMINI_API_KEY",),
    "Together AI": ("TOGETHER_API_KEY",),
    "Fal": ("FAL_API_KEY",),
    "Deepgram": ("DEEPGRAM_API_KEY",),
    "AssemblyAI": ("ASSEMBLYAI_API_KEY",),
    "Perplexity AI": ("PERPLEXITY_API_KEY",),
    "Decodo": ("DECODO_SCRAPING_API_KEY",),
    "Miro": ("MIRO_API_TOKEN",),
    "Axiom": ("AXIOM_TOKEN",),
    # Anciennes sauvegardes applicatives : remplacées par la copie chiffrée du
    # serveur vers Cloudflare R2 (deploy/vps/scripts/backup.sh).
    "AWS S3": ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"),
}

PURGE_ONLY_KEYS: Final[tuple[str, ...]] = ("ELEVENLABS_API_KEY",)

_purge_keys: dict[str, str] = {}


def blocked_env_keys() -> tuple[str, ...]:
    """Toutes les variables d'environnement à neutraliser."""
    return tuple(key for keys in BLOCKED_PROVIDER_ENV_KEYS.values() for key in keys)


def _keep_for_purge(key: str, value: str) -> None:
    if key in PURGE_ONLY_KEYS and value and key not in _purge_keys:
        _purge_keys[key] = value


def purge_key(key: str) -> str | None:
    """Clé d'un ancien sous-traitant, réservée à l'effacement de ses données."""
    return _purge_keys.get(key)


def enforce_on_environ(environ: MutableMapping[str, str] | None = None) -> list[str]:
    """
    Retire de l'environnement les clés des fournisseurs non déclarés.

    À appeler avant l'instanciation des settings et avant l'import des modules
    qui lisent os.environ directement. Retourne la liste des clés retirées.
    """
    env = os.environ if environ is None else environ
    removed: list[str] = []
    for key in blocked_env_keys():
        value = env.pop(key, None)
        if value:
            removed.append(key)
            _keep_for_purge(key, value)
    if removed:
        logger.warning("RGPD: clés de sous-traitants non déclarés ignorées: %s", ", ".join(removed))
    return removed


def enforce_on_settings(settings: Any, keys: Iterable[str] | None = None) -> list[str]:
    """
    Neutralise les champs correspondants d'un objet settings : pydantic-settings
    lit aussi le fichier .env, que enforce_on_environ ne couvre pas.
    """
    cleared: list[str] = []
    for key in keys if keys is not None else blocked_env_keys():
        value = getattr(settings, key, "") if hasattr(settings, key) else ""
        if value:
            _keep_for_purge(key, str(value))
            setattr(settings, key, "")
            cleared.append(key)
    if cleared:
        logger.warning(
            "RGPD: clés de sous-traitants non déclarés lues depuis .env et neutralisées: %s",
            ", ".join(cleared),
        )
    return cleared
