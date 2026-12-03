"""Notifications push d'analyse : canal Android « analysis » (2026-12-02).

Sans channelId, Android range la notification dans un canal par défaut à
importance normale (pas de bannière). L'app mobile crée le canal « analysis »
en importance haute.
"""

import os
import sys
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import core.push_notifications as push  # noqa: E402


class _FakeResult:
    def __init__(self, tokens):
        self._tokens = tokens

    def scalars(self):
        return self

    def all(self):
        return self._tokens


class _FakeSession:
    def __init__(self, tokens):
        self._tokens = tokens

    async def execute(self, *args, **kwargs):
        return _FakeResult(self._tokens)

    async def commit(self):
        return None


def _patch(monkeypatch, tokens):
    sent = []

    @asynccontextmanager
    async def fake_session_maker():
        yield _FakeSession(tokens)

    class FakeResponse:
        status_code = 200

        def __init__(self, count):
            self._count = count

        def json(self):
            return {"data": [{"status": "ok"}] * self._count}

    class FakeClient:
        async def post(self, url, json=None, headers=None, timeout=None):
            sent.extend(json)
            return FakeResponse(len(json))

    @asynccontextmanager
    async def fake_http_client(**kwargs):
        yield FakeClient()

    monkeypatch.setattr(push, "async_session_maker", fake_session_maker)
    monkeypatch.setattr(push, "shared_http_client", fake_http_client)
    return sent


@pytest.mark.asyncio
async def test_analysis_complete_push_uses_the_android_analysis_channel(monkeypatch):
    sent = _patch(monkeypatch, [SimpleNamespace(token="ExponentPushToken[abc]")])

    result = await push.send_analysis_complete_push(
        user_id=1, video_title="Ma vidéo", summary_id=42, video_id="dQw4w9WgXcQ"
    )

    assert result["sent"] == 1
    assert sent[0]["channelId"] == "analysis"
    assert sent[0]["data"]["summaryId"] == "42"
    assert sent[0]["data"]["type"] == "analysis_complete"


@pytest.mark.asyncio
async def test_generic_push_has_no_channel_by_default(monkeypatch):
    sent = _patch(monkeypatch, [SimpleNamespace(token="ExponentPushToken[abc]")])

    await push.send_push(user_id=1, title="t", body="b")

    assert "channelId" not in sent[0]
