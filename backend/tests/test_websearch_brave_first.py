"""
Recherche web — Brave en tête (WEB_SEARCH_BRAVE_FIRST).

Comportement testé :
  • flag ON + clé Brave  → [brave, perplexity, mistral_agent], Brave appelé une seule fois
  • flag ON sans clé     → ordre historique (Brave sauté en tête)
  • flag OFF             → ordre historique, Brave en last-resort
  • batch                → Brave batch d'abord, agent Mistral en secours (une réussite suffit)
"""

from unittest.mock import AsyncMock, patch

import pytest


def _result(provider: str, success: bool = True, content: str = "ok"):
    from videos.web_search_provider import WebSearchResult

    return WebSearchResult(
        success=success,
        content=content if success else "",
        sources=[{"title": "S", "url": f"https://example.com/{provider}", "snippet": ""}] if success else [],
        tokens_used=100 if success else 0,
        error=None if success else f"{provider} failed",
        provider=provider,
    )


def _brave_configured(flag: bool = True, brave_key: str = "brave-key"):
    """Patches communs : flag Brave-first + clés Brave / Mistral."""
    return (
        patch("videos.web_search_provider.WEB_SEARCH_BRAVE_FIRST", flag),
        patch("videos.web_search_provider.get_brave_key", return_value=brave_key),
        patch("videos.web_search_provider.get_mistral_key", return_value="mistral-key"),
    )


def test_settings_default_brave_first_on():
    """WEB_SEARCH_BRAVE_FIRST existe et vaut True par défaut."""
    from core.config import _DeepSightSettings

    assert _DeepSightSettings.model_fields["WEB_SEARCH_BRAVE_FIRST"].default is True


@pytest.mark.asyncio
async def test_brave_served_first_when_configured():
    from videos import web_search_provider

    flag, brave_key, mistral_key = _brave_configured()
    with flag, brave_key, mistral_key, patch(
        "videos.web_search_provider._brave_fallback_search", AsyncMock(return_value=_result("brave"))
    ) as brave_mock, patch(
        "videos.web_search_provider.is_perplexity_provider_available", return_value=True
    ), patch(
        "videos.web_search_provider.perplexity_search", AsyncMock()
    ) as pplx_mock, patch(
        "videos.web_search_provider._try_agent_search", AsyncMock()
    ) as agent_mock:
        result = await web_search_provider.web_search_and_synthesize(query="q", context="", purpose="fact_check")

    assert result.success is True
    assert result.provider == "brave"
    brave_mock.assert_called_once()
    pplx_mock.assert_not_called()
    agent_mock.assert_not_called()


@pytest.mark.asyncio
async def test_brave_failure_falls_back_to_agent_without_retrying_brave():
    from videos import web_search_provider

    flag, brave_key, mistral_key = _brave_configured()
    with flag, brave_key, mistral_key, patch(
        "videos.web_search_provider._brave_fallback_search",
        AsyncMock(return_value=_result("brave", success=False)),
    ) as brave_mock, patch(
        "videos.web_search_provider.is_perplexity_provider_available", return_value=False
    ), patch(
        "videos.web_search_provider._try_agent_search", AsyncMock(return_value=_result("agent"))
    ) as agent_mock:
        result = await web_search_provider.web_search_and_synthesize(query="q", context="", purpose="chat")

    assert result.success is True
    assert result.provider == "agent"
    brave_mock.assert_called_once()
    agent_mock.assert_called_once()


@pytest.mark.asyncio
async def test_brave_first_then_perplexity_before_agent_by_default():
    """Brave échoue → Perplexity (si clé) avant l'agent Mistral quand MISTRAL_AGENT_PRIMARY=False."""
    from videos import web_search_provider

    flag, brave_key, mistral_key = _brave_configured()
    with flag, brave_key, mistral_key, patch("videos.web_search_provider.MISTRAL_AGENT_PRIMARY", False), patch(
        "videos.web_search_provider._brave_fallback_search",
        AsyncMock(return_value=_result("brave", success=False)),
    ), patch(
        "videos.web_search_provider.is_perplexity_provider_available", return_value=True
    ), patch(
        "videos.web_search_provider.perplexity_search", AsyncMock(return_value=_result("perplexity"))
    ) as pplx_mock, patch(
        "videos.web_search_provider._try_agent_search", AsyncMock()
    ) as agent_mock:
        result = await web_search_provider.web_search_and_synthesize(query="q", context="", purpose="chat")

    assert result.provider == "perplexity"
    pplx_mock.assert_called_once()
    agent_mock.assert_not_called()


@pytest.mark.asyncio
async def test_all_providers_fail_returns_brave_error_once():
    from videos import web_search_provider

    flag, brave_key, mistral_key = _brave_configured()
    with flag, brave_key, mistral_key, patch(
        "videos.web_search_provider._brave_fallback_search",
        AsyncMock(return_value=_result("brave", success=False)),
    ) as brave_mock, patch(
        "videos.web_search_provider.is_perplexity_provider_available", return_value=False
    ), patch(
        "videos.web_search_provider._try_agent_search", AsyncMock(return_value=None)
    ):
        result = await web_search_provider.web_search_and_synthesize(query="q", context="", purpose="chat")

    assert result.success is False
    assert result.provider == "brave"
    brave_mock.assert_called_once()


@pytest.mark.asyncio
async def test_no_brave_key_keeps_legacy_order():
    """Flag ON mais pas de clé Brave → l'agent Mistral sert, Brave n'est jamais tenté en tête."""
    from videos import web_search_provider

    flag, brave_key, mistral_key = _brave_configured(brave_key="")
    with flag, brave_key, mistral_key, patch(
        "videos.web_search_provider.is_perplexity_provider_available", return_value=False
    ), patch(
        "videos.web_search_provider._try_agent_search", AsyncMock(return_value=_result("agent"))
    ) as agent_mock, patch(
        "videos.web_search_provider._brave_fallback_search", AsyncMock()
    ) as brave_mock:
        result = await web_search_provider.web_search_and_synthesize(query="q", context="", purpose="chat")

    assert result.provider == "agent"
    agent_mock.assert_called_once()
    brave_mock.assert_not_called()


@pytest.mark.asyncio
async def test_flag_off_keeps_brave_last_resort():
    """Flag OFF avec clé Brave → ordre historique : l'agent sert avant Brave."""
    from videos import web_search_provider

    flag, brave_key, mistral_key = _brave_configured(flag=False)
    with flag, brave_key, mistral_key, patch(
        "videos.web_search_provider.is_perplexity_provider_available", return_value=False
    ), patch(
        "videos.web_search_provider._try_agent_search", AsyncMock(return_value=_result("agent"))
    ), patch(
        "videos.web_search_provider._brave_fallback_search", AsyncMock()
    ) as brave_mock:
        result = await web_search_provider.web_search_and_synthesize(query="q", context="", purpose="chat")

    assert result.provider == "agent"
    brave_mock.assert_not_called()


# ═══════════════════════════════════════════════════════════════════════════════
# Batch (deep research)
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_batch_brave_first():
    from videos import web_search_provider

    flag, brave_key, mistral_key = _brave_configured()
    with flag, brave_key, mistral_key, patch("videos.web_search_provider.ENRICHMENT_AVAILABLE", True), patch(
        "videos.web_search_provider._brave_batch_search", AsyncMock(return_value=_result("brave"))
    ) as brave_batch, patch(
        "videos.web_search_provider._agent_batch_search", AsyncMock()
    ) as agent_batch:
        result = await web_search_provider.web_search_batch(["a", "b"], context="", purpose="deep_research")

    assert result.provider == "brave"
    brave_batch.assert_called_once()
    agent_batch.assert_not_called()


@pytest.mark.asyncio
async def test_batch_brave_failure_uses_agent_with_any_success():
    from videos import web_search_provider

    flag, brave_key, mistral_key = _brave_configured()
    with flag, brave_key, mistral_key, patch("videos.web_search_provider.ENRICHMENT_AVAILABLE", True), patch(
        "videos.web_search_provider._brave_batch_search",
        AsyncMock(return_value=_result("brave", success=False)),
    ), patch(
        "videos.web_search_provider._agent_batch_search", AsyncMock(return_value=_result("agent"))
    ) as agent_batch:
        result = await web_search_provider.web_search_batch(["a", "b"], context="", purpose="deep_research")

    assert result.provider == "agent"
    assert agent_batch.call_args.kwargs["min_success_ratio"] == 0.0


@pytest.mark.asyncio
async def test_batch_legacy_order_without_brave_key():
    from videos import web_search_provider

    flag, brave_key, mistral_key = _brave_configured(brave_key="")
    with flag, brave_key, mistral_key, patch("videos.web_search_provider.ENRICHMENT_AVAILABLE", True), patch(
        "videos.web_search_provider._agent_batch_search", AsyncMock(return_value=_result("agent"))
    ) as agent_batch, patch(
        "videos.web_search_provider._brave_batch_search", AsyncMock()
    ) as brave_batch:
        result = await web_search_provider.web_search_batch(["a", "b"], context="", purpose="deep_research")

    assert result.provider == "agent"
    assert agent_batch.call_args.kwargs["min_success_ratio"] == 0.5
    brave_batch.assert_not_called()
