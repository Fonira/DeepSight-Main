"""Signed Bearer tokens of the ElevenLabs tool webhooks (/api/voice/tools/*).

Before: the Bearer token was the summary/debate id, a sequential integer, so
anyone could call the tools for any analysis (data leak + quota abuse).
"""

from __future__ import annotations

import json

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from voice.elevenlabs import ElevenLabsClient
from voice.router import verify_debate_tool_request, verify_tool_request
from voice.tool_tokens import (
    DEFAULT_TTL_SECONDS,
    KIND_DEBATE,
    KIND_SUMMARY,
    make_tool_token,
    verify_tool_token,
)


def _tool_request(token: str | None, body) -> Request:
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    headers = [(b"content-type", b"application/json")]
    if token is not None:
        headers.append((b"authorization", f"Bearer {token}".encode()))
    sent = False

    async def receive():
        nonlocal sent
        if sent:
            return {"type": "http.disconnect"}
        sent = True
        return {"type": "http.request", "body": raw, "more_body": False}

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/voice/tools/web-search",
        "headers": headers,
        "query_string": b"",
    }
    return Request(scope, receive)


class TestToolToken:
    def test_roundtrip(self):
        token = make_tool_token(KIND_SUMMARY, 42)
        assert verify_tool_token(token, KIND_SUMMARY, 42)
        assert verify_tool_token(token, KIND_SUMMARY, "42")

    def test_bound_to_resource_id(self):
        token = make_tool_token(KIND_SUMMARY, 42)
        assert not verify_tool_token(token, KIND_SUMMARY, 43)

    def test_bound_to_kind(self):
        token = make_tool_token(KIND_SUMMARY, 42)
        assert not verify_tool_token(token, KIND_DEBATE, 42)

    def test_expires(self):
        token = make_tool_token(KIND_SUMMARY, 42, now=1_000_000)
        assert verify_tool_token(token, KIND_SUMMARY, 42, now=1_000_000 + DEFAULT_TTL_SECONDS - 1)
        assert not verify_tool_token(token, KIND_SUMMARY, 42, now=1_000_000 + DEFAULT_TTL_SECONDS + 1)

    def test_tampered_expiry_is_rejected(self):
        token = make_tool_token(KIND_SUMMARY, 42, now=1_000_000)
        version, kind, rid, _exp, sig = token.split(".")
        forged = ".".join([version, kind, rid, str(9_999_999_999), sig])
        assert not verify_tool_token(forged, KIND_SUMMARY, 42)

    @pytest.mark.parametrize("token", ["", "42", "vt1.summary.42", "a.b.c.d.e", "vt1.summary.42.notanint.sig"])
    def test_malformed(self, token):
        assert not verify_tool_token(token, KIND_SUMMARY, 42)

    def test_bare_id_is_not_a_token(self):
        assert not verify_tool_token("42", KIND_SUMMARY, "42")

    def test_rejects_unknown_kind_and_dotted_ids(self):
        with pytest.raises(ValueError):
            make_tool_token("user", 1)
        with pytest.raises(ValueError):
            make_tool_token(KIND_SUMMARY, "1.2")


class TestToolsConfigHeaders:
    def test_summary_tools_send_signed_token_and_keep_id_constant(self):
        token = make_tool_token(KIND_SUMMARY, 42)
        tools = ElevenLabsClient.build_tools_config("https://api.example.com", api_token="42", auth_token=token)
        for tool in tools:
            schema = tool["api_schema"]
            assert schema["request_headers"] == {"Authorization": f"Bearer {token}"}
            props = schema["request_body_schema"]["properties"]
            assert props["summary_id"] == {"type": "string", "constant_value": "42"}

    def test_debate_tools_send_signed_token(self):
        token = make_tool_token(KIND_DEBATE, 7)
        tools = ElevenLabsClient.build_debate_tools_config("https://api.example.com", api_token="7", auth_token=token)
        assert tools
        for tool in tools:
            assert tool["api_schema"]["request_headers"] == {"Authorization": f"Bearer {token}"}


class TestVerifyToolRequest:
    async def test_bare_summary_id_is_refused(self, async_db_session, sample_summary):
        request = _tool_request(str(sample_summary.id), {"summary_id": str(sample_summary.id), "query": "x"})
        with pytest.raises(HTTPException) as exc:
            await verify_tool_request(request, async_db_session)
        assert exc.value.status_code == 401
        assert exc.value.detail["code"] == "token_mismatch"

    async def test_signed_token_is_accepted(self, async_db_session, sample_summary):
        token = make_tool_token(KIND_SUMMARY, sample_summary.id)
        request = _tool_request(token, {"summary_id": str(sample_summary.id), "query": "x"})
        summary, body = await verify_tool_request(request, async_db_session)
        assert summary.id == sample_summary.id
        assert body["query"] == "x"

    async def test_token_of_another_summary_is_refused(self, async_db_session, sample_summary):
        token = make_tool_token(KIND_SUMMARY, sample_summary.id + 1)
        request = _tool_request(token, {"summary_id": str(sample_summary.id)})
        with pytest.raises(HTTPException) as exc:
            await verify_tool_request(request, async_db_session)
        assert exc.value.status_code == 401

    async def test_summary_id_in_parameters_is_read(self, async_db_session, sample_summary):
        token = make_tool_token(KIND_SUMMARY, sample_summary.id)
        request = _tool_request(token, {"parameters": {"summary_id": str(sample_summary.id)}})
        summary, _ = await verify_tool_request(request, async_db_session)
        assert summary.id == sample_summary.id

    async def test_missing_token(self, async_db_session, sample_summary):
        request = _tool_request(None, {"summary_id": str(sample_summary.id)})
        with pytest.raises(HTTPException) as exc:
            await verify_tool_request(request, async_db_session)
        assert exc.value.detail["code"] == "missing_auth"

    async def test_invalid_json_is_400(self, async_db_session):
        request = _tool_request(make_tool_token(KIND_SUMMARY, 1), b"not json")
        with pytest.raises(HTTPException) as exc:
            await verify_tool_request(request, async_db_session)
        assert exc.value.status_code == 400

    async def test_debate_bare_id_is_refused(self, async_db_session):
        request = _tool_request("5", {"debate_id": "5"})
        with pytest.raises(HTTPException) as exc:
            await verify_debate_tool_request(request, async_db_session)
        assert exc.value.status_code == 401
        assert exc.value.detail["code"] == "token_mismatch"

    async def test_summary_token_cannot_open_a_debate(self, async_db_session):
        request = _tool_request(make_tool_token(KIND_SUMMARY, 5), {"debate_id": "5"})
        with pytest.raises(HTTPException) as exc:
            await verify_debate_tool_request(request, async_db_session)
        assert exc.value.status_code == 401
