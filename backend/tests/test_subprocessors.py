"""
Tests RGPD — sous-traitants déclarés et bloqués.

Garantit que :
- la liste du backend (core/subprocessors.py) est celle de /legal/sub-processors ;
- les clés des fournisseurs non déclarés sont neutralisées (env et settings) ;
- la clé ElevenLabs ne reste disponible que pour effacer ses données ;
- la chaîne LLM reste 100 % Mistral.
"""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from core import subprocessors
from core.subprocessors import (
    BLOCKED_PROVIDER_ENV_KEYS,
    DECLARED_SUBPROCESSORS,
    blocked_env_keys,
    enforce_on_environ,
    enforce_on_settings,
    purge_key,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
LEGAL_PAGE = REPO_ROOT / "frontend" / "src" / "pages" / "LegalSubProcessors.tsx"


@pytest.fixture(autouse=True)
def _clean_purge_keys():
    saved = dict(subprocessors._purge_keys)
    subprocessors._purge_keys.clear()
    yield
    subprocessors._purge_keys.clear()
    subprocessors._purge_keys.update(saved)


def _page_names() -> set[str]:
    source = LEGAL_PAGE.read_text(encoding="utf-8")
    block = source.split("const SUB_PROCESSORS", 1)[1].split("];", 1)[0]
    return set(re.findall(r'name:\s*"([^"]+)"', block))


@pytest.mark.skipif(not LEGAL_PAGE.exists(), reason="frontend absent du checkout")
def test_declared_list_matches_public_page() -> None:
    assert _page_names() == set(DECLARED_SUBPROCESSORS)


def test_declared_and_blocked_are_disjoint() -> None:
    assert not set(DECLARED_SUBPROCESSORS) & set(BLOCKED_PROVIDER_ENV_KEYS)


def test_elevenlabs_and_deepseek_are_blocked() -> None:
    keys = blocked_env_keys()
    assert "ELEVENLABS_API_KEY" in keys
    assert "DEEPSEEK_API_KEY" in keys
    assert "ElevenLabs" not in DECLARED_SUBPROCESSORS


def test_enforce_on_environ_removes_only_blocked_keys() -> None:
    env: dict[str, str] = {key: "secret" for key in blocked_env_keys()}
    env["MISTRAL_API_KEY"] = "keep-me"
    env["SUPADATA_API_KEY"] = "keep-me-too"

    removed = enforce_on_environ(env)

    assert set(removed) == set(blocked_env_keys())
    assert not any(key in env for key in blocked_env_keys())
    assert env["MISTRAL_API_KEY"] == "keep-me"
    assert env["SUPADATA_API_KEY"] == "keep-me-too"


def test_enforce_on_environ_is_noop_when_clean() -> None:
    env = {"MISTRAL_API_KEY": "x"}
    assert enforce_on_environ(env) == []
    assert env == {"MISTRAL_API_KEY": "x"}


def test_elevenlabs_key_is_kept_only_for_the_purge() -> None:
    env = {"ELEVENLABS_API_KEY": "sk_el", "OPENAI_API_KEY": "sk_oa"}

    enforce_on_environ(env)

    assert "ELEVENLABS_API_KEY" not in env
    assert purge_key("ELEVENLABS_API_KEY") == "sk_el"
    assert purge_key("OPENAI_API_KEY") is None


def test_second_enforcement_keeps_the_first_purge_key() -> None:
    enforce_on_environ({"ELEVENLABS_API_KEY": "sk_first"})
    enforce_on_environ({})
    enforce_on_settings(SimpleNamespace(ELEVENLABS_API_KEY=""))

    assert purge_key("ELEVENLABS_API_KEY") == "sk_first"


def test_enforce_on_settings_clears_values_read_from_dotenv() -> None:
    settings = SimpleNamespace(GROQ_API_KEY="from-dotenv", ELEVENLABS_API_KEY="sk_dotenv", MISTRAL_API_KEY="ok")

    cleared = enforce_on_settings(settings)

    assert set(cleared) == {"GROQ_API_KEY", "ELEVENLABS_API_KEY"}
    assert settings.GROQ_API_KEY == ""
    assert settings.ELEVENLABS_API_KEY == ""
    assert settings.MISTRAL_API_KEY == "ok"
    assert purge_key("ELEVENLABS_API_KEY") == "sk_dotenv"


def test_voice_calls_are_unavailable() -> None:
    from core.config import get_elevenlabs_key, is_voice_call_available

    assert get_elevenlabs_key() is None
    assert is_voice_call_available() is False
    assert is_voice_call_available(is_admin=True) is False


def test_llm_chain_is_mistral_only() -> None:
    llm_provider = pytest.importorskip("core.llm_provider")
    chain = llm_provider._build_fallback_chain("mistral-small-2603")
    assert chain, "la chaîne LLM ne doit pas être vide"
    assert {entry["provider"] for entry in chain} == {"mistral"}
    assert all("mistral.ai" in entry["url"] for entry in chain)
