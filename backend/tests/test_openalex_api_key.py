"""
OpenAlex — clé API (obligatoire pour un usage réel depuis le 13/02/2026).

La clé part en Bearer dans l'en-tête Authorization, jamais dans l'URL.
"""

import httpx
import pytest

from academic import openalex as openalex_mod
from academic.openalex import OpenAlexClient


def _work(title: str = "Paper") -> dict:
    return {
        "id": "https://openalex.org/W1",
        "title": title,
        "display_name": title,
        "authorships": [],
        "cited_by_count": 3,
        "publication_year": 2024,
        "open_access": {"is_oa": False},
        "locations": [],
    }


def _patch_transport(monkeypatch, handler):
    """Route every httpx.AsyncClient created by the module through a MockTransport."""
    real_client = httpx.AsyncClient

    def fake_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(openalex_mod.httpx, "AsyncClient", fake_client)


def test_settings_declare_openalex_key():
    from core.config import _DeepSightSettings

    assert _DeepSightSettings.model_fields["OPENALEX_API_KEY"].default == ""


@pytest.mark.asyncio
async def test_search_sends_key_as_bearer_header_not_in_url(monkeypatch):
    monkeypatch.setattr(openalex_mod, "get_openalex_key", lambda: "oa-secret")
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("Authorization")
        seen["url"] = str(request.url)
        return httpx.Response(200, json={"results": [_work("Climate paper")]})

    _patch_transport(monkeypatch, handler)

    papers = await OpenAlexClient().search("climate", limit=5)

    assert seen["auth"] == "Bearer oa-secret"
    assert "oa-secret" not in seen["url"]
    assert "api_key" not in seen["url"]
    assert [p.title for p in papers] == ["Climate paper"]


@pytest.mark.asyncio
async def test_search_without_key_sends_no_authorization(monkeypatch):
    monkeypatch.setattr(openalex_mod, "get_openalex_key", lambda: "")
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("Authorization")
        seen["ua"] = request.headers.get("User-Agent")
        return httpx.Response(200, json={"results": []})

    _patch_transport(monkeypatch, handler)

    assert await OpenAlexClient().search("climate") == []
    assert seen["auth"] is None
    assert "mailto" not in seen["ua"]


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [403, 429])
async def test_search_refusal_returns_empty_list(monkeypatch, status):
    monkeypatch.setattr(openalex_mod, "get_openalex_key", lambda: "oa-secret")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"error": "refused", "reason": "daily_budget"})

    _patch_transport(monkeypatch, handler)

    assert await OpenAlexClient().search("climate") == []


@pytest.mark.asyncio
async def test_doi_lookup_sends_key(monkeypatch):
    monkeypatch.setattr(openalex_mod, "get_openalex_key", lambda: "oa-secret")
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("Authorization")
        return httpx.Response(200, json=_work("DOI paper"))

    _patch_transport(monkeypatch, handler)

    paper = await OpenAlexClient().get_work_by_doi("10.1234/abc")

    assert seen["auth"] == "Bearer oa-secret"
    assert paper is not None and paper.title == "DOI paper"
