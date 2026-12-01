"""
Tests pour videos/visual_supadata.py — couche visuelle via Supadata Extract.

Couvre :
- Budget « Économe » (1 relevé / 30 s, min 3, plafond 40 Pro / 60 Expert)
- Estimation des crédits Supadata (5 / minute entamée, 5 minimum) et timeouts
- Garde-fous : durée max par plan, réserve de crédits des transcripts via
  GET /v1/me (fail-closed), kill switch VISUAL_SUPADATA_ENABLED
- Cycle d'un job : POST /v1/extract (202) → poll → completed / failed / timeout
- Normalisation de la réponse vers le format de l'onglet Visuel

Aucun appel réseau : un faux serveur Supadata via httpx.MockTransport.
"""

import json
import os
import sys

import httpx
import pytest

_src_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "src"))
if _src_dir not in sys.path:
    sys.path.insert(0, _src_dir)

from videos import visual_supadata as vs  # noqa: E402

YT_URL = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"

COMPLETED_DATA = {
    "visual_hook": "Titre plein écran sur fond noir",
    "visual_structure": "slides",
    "summary_visual": "Une suite de slides qui détaillent le plan.",
    "screen_text": [
        {"timestamp_s": 0, "text": "Plan du cours", "visual": "Slide de titre"},
        {"timestamp_s": 30, "text": "1. Définitions", "visual": "Slide à puces"},
    ],
    "key_moments": [{"timestamp_s": 30, "description": "Passage aux définitions", "type": "transition"}],
    "visual_seo_indicators": {"hook_brightness": "low", "face_visible_in_hook": False},
}


class _FakeSupadata:
    """Faux serveur Supadata : /me, /metadata, /extract, /extract/{jobId}."""

    def __init__(
        self,
        *,
        max_credits=3000,
        used_credits=0,
        me_status=200,
        post_status=202,
        polls=None,
        metadata=None,
    ):
        self.max_credits = max_credits
        self.used_credits = used_credits
        self.me_status = me_status
        self.post_status = post_status
        self.polls = list(polls or [])
        self.metadata = metadata or {}
        self.requests = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/v1/me":
            if self.me_status != 200:
                return httpx.Response(self.me_status, json={"error": "internal-error"})
            return httpx.Response(
                200,
                json={
                    "organizationId": "org",
                    "plan": "Pro",
                    "maxCredits": self.max_credits,
                    "usedCredits": self.used_credits,
                },
            )
        if path == "/v1/metadata":
            return httpx.Response(200, json=self.metadata)
        if path == "/v1/extract" and request.method == "POST":
            if self.post_status == 202:
                return httpx.Response(202, json={"jobId": "job-1"})
            return httpx.Response(
                self.post_status,
                json={"error": "limit-exceeded", "message": "Limit Exceeded"},
            )
        if path == "/v1/extract/job-1":
            status, body = self.polls.pop(0) if self.polls else (200, {"status": "active"})
            return httpx.Response(status, json=body)
        return httpx.Response(404, json={"error": "not-found"})

    def paths(self):
        return [(r.method, r.url.path) for r in self.requests]

    def post_body(self):
        for request in self.requests:
            if request.method == "POST":
                return json.loads(request.content)
        return None


@pytest.fixture
def supadata(monkeypatch):
    """Installe un faux serveur Supadata et neutralise l'attente entre deux polls."""

    def _install(**kwargs):
        server = _FakeSupadata(**kwargs)
        transport = httpx.MockTransport(server.handler)
        monkeypatch.setattr(
            vs,
            "_client",
            lambda timeout: httpx.AsyncClient(transport=transport, timeout=timeout),
        )
        monkeypatch.setattr(vs, "get_supadata_key", lambda: "test-key")
        monkeypatch.setattr(vs, "POLL_INTERVAL_S", 0)
        return server

    for name in (
        "VISUAL_SUPADATA_ENABLED",
        "VISUAL_SUPADATA_MAX_MINUTES_PRO",
        "VISUAL_SUPADATA_MAX_MINUTES_EXPERT",
        "VISUAL_SUPADATA_RESERVE_CREDITS",
    ):
        monkeypatch.delenv(name, raising=False)
    return _install


# ═══════════════════════════════════════════════════════════════════════════════
# 📐 Budget, crédits, réglages
# ═══════════════════════════════════════════════════════════════════════════════


class TestBudget:
    @pytest.mark.parametrize(
        ("duration_s", "plan", "expected"),
        [
            (45, "pro", 3),  # Short : minimum 3
            (300, "pro", 10),  # 5 min
            (600, "pro", 20),  # 10 min
            (1800, "pro", 40),  # 30 min : plafond Pro
            (1800, "expert", 60),  # 30 min : plafond Expert
            (3600, "pro", 40),
            (3600, "expert", 60),
            (0, "pro", 3),
        ],
    )
    def test_economy_grid(self, duration_s, plan, expected):
        assert vs.screen_text_budget(duration_s, plan) == expected

    @pytest.mark.parametrize("plan", ["pro", "starter", "plus", None, "PRO"])
    def test_non_expert_plans_use_pro_cap(self, plan):
        assert vs.screen_text_budget(7200, plan) == 40

    def test_expert_case_insensitive(self):
        assert vs.screen_text_budget(7200, " Expert ") == 60

    @pytest.mark.parametrize(
        ("duration_s", "credits"),
        [(45, 5), (60, 5), (61, 10), (600, 50), (601, 55), (0, 5)],
    )
    def test_credits_per_started_minute(self, duration_s, credits):
        assert vs.estimate_extract_credits(duration_s) == credits

    @pytest.mark.parametrize(
        ("duration_s", "timeout_s"),
        [(10, 90.0), (1200, 140.0), (3600, 300.0), (36000, 420.0)],
    )
    def test_timeout_bounds(self, duration_s, timeout_s):
        assert vs.extract_timeout_s(duration_s) == timeout_s

    def test_defaults(self, monkeypatch):
        for name in (
            "VISUAL_SUPADATA_MAX_MINUTES_PRO",
            "VISUAL_SUPADATA_MAX_MINUTES_EXPERT",
            "VISUAL_SUPADATA_RESERVE_CREDITS",
            "VISUAL_SUPADATA_ENABLED",
        ):
            monkeypatch.delenv(name, raising=False)
        assert vs.max_minutes_for_plan("pro") == 20
        assert vs.max_minutes_for_plan("expert") == 60
        assert vs.reserve_credits() == 1500
        assert vs.is_supadata_visual_enabled() is True

    def test_env_overrides(self, monkeypatch):
        monkeypatch.setenv("VISUAL_SUPADATA_MAX_MINUTES_PRO", "5")
        monkeypatch.setenv("VISUAL_SUPADATA_MAX_MINUTES_EXPERT", "90")
        monkeypatch.setenv("VISUAL_SUPADATA_RESERVE_CREDITS", "200")
        monkeypatch.setenv("VISUAL_SUPADATA_ENABLED", "false")
        assert vs.max_minutes_for_plan("pro") == 5
        assert vs.max_minutes_for_plan("expert") == 90
        assert vs.reserve_credits() == 200
        assert vs.is_supadata_visual_enabled() is False

    def test_invalid_env_falls_back_to_default(self, monkeypatch):
        monkeypatch.setenv("VISUAL_SUPADATA_RESERVE_CREDITS", "beaucoup")
        assert vs.reserve_credits() == 1500


# ═══════════════════════════════════════════════════════════════════════════════
# ⏱️ Durée depuis /v1/metadata
# ═══════════════════════════════════════════════════════════════════════════════


class TestDurationFromMetadata:
    def test_nested_media_duration(self):
        assert vs.duration_from_metadata({"media": {"type": "video", "duration": 213}}) == 213.0

    def test_top_level_duration(self):
        assert vs.duration_from_metadata({"duration": 42}) == 42.0

    @pytest.mark.parametrize(
        "payload",
        [{}, {"media": {"duration": 0}}, {"duration": "abc"}, {"duration": True}, None, []],
    )
    def test_missing_or_invalid(self, payload):
        assert vs.duration_from_metadata(payload) is None

    @pytest.mark.asyncio
    async def test_fetch_reads_supadata_metadata(self, supadata):
        server = supadata(metadata={"media": {"type": "video", "duration": 95}})
        assert await vs.fetch_duration_via_metadata(YT_URL) == 95.0
        assert server.paths() == [("GET", "/v1/metadata")]
        assert server.requests[0].headers["x-api-key"] == "test-key"

    @pytest.mark.asyncio
    async def test_fetch_without_key(self, supadata, monkeypatch):
        server = supadata()
        monkeypatch.setattr(vs, "get_supadata_key", lambda: "")
        assert await vs.fetch_duration_via_metadata(YT_URL) is None
        assert server.requests == []


# ═══════════════════════════════════════════════════════════════════════════════
# 🚀 run_supadata_extract — garde-fous et cycle du job
# ═══════════════════════════════════════════════════════════════════════════════


class TestRunSupadataExtract:
    @pytest.mark.asyncio
    async def test_happy_path(self, supadata):
        server = supadata(
            polls=[
                (200, {"status": "queued"}),
                (200, {"status": "completed", "data": COMPLETED_DATA}),
            ]
        )

        analysis, reason, credits = await vs.run_supadata_extract(YT_URL, duration_s=600, plan="pro", lang="fr")

        assert reason == "ok"
        assert credits == 50
        assert analysis["source"] == "supadata_extract"
        assert analysis["model_used"] == "supadata-extract"
        assert analysis["visual_structure"] == "slides"
        assert [e["text"] for e in analysis["screen_text"]] == ["Plan du cours", "1. Définitions"]
        assert analysis["visible_text"] == "Plan du cours | 1. Définitions"
        assert analysis["frames_analyzed"] == 2
        assert server.paths() == [
            ("GET", "/v1/me"),
            ("POST", "/v1/extract"),
            ("GET", "/v1/extract/job-1"),
            ("GET", "/v1/extract/job-1"),
        ]
        body = server.post_body()
        assert body["url"] == YT_URL
        assert "environ 20 relevés" in body["prompt"]
        assert "toutes les 30 secondes" in body["prompt"]
        assert set(body["schema"]["required"]) >= {"screen_text", "visual_hook", "summary_visual"}
        assert all(r.headers["x-api-key"] == "test-key" for r in server.requests)

    @pytest.mark.asyncio
    async def test_lang_sets_description_language(self, supadata):
        server = supadata(polls=[(200, {"status": "completed", "data": COMPLETED_DATA})])
        await vs.run_supadata_extract(YT_URL, duration_s=60, plan="pro", lang="en")
        assert "en anglais" in server.post_body()["prompt"]

    @pytest.mark.asyncio
    async def test_too_long_for_pro_makes_no_call(self, supadata):
        server = supadata()
        analysis, reason, credits = await vs.run_supadata_extract(YT_URL, duration_s=25 * 60, plan="pro")
        assert (analysis, reason, credits) == (None, "too_long", 0)
        assert server.requests == []

    @pytest.mark.asyncio
    async def test_expert_allows_one_hour(self, supadata):
        server = supadata(polls=[(200, {"status": "completed", "data": COMPLETED_DATA})])
        analysis, reason, credits = await vs.run_supadata_extract(YT_URL, duration_s=3600, plan="expert")
        assert reason == "ok"
        assert credits == 300
        assert "environ 60 relevés" in server.post_body()["prompt"]

    @pytest.mark.asyncio
    async def test_expert_refuses_beyond_one_hour(self, supadata):
        server = supadata()
        _, reason, _ = await vs.run_supadata_extract(YT_URL, duration_s=3601, plan="expert")
        assert reason == "too_long"
        assert server.requests == []

    @pytest.mark.asyncio
    async def test_supadata_three_hour_limit_applies_even_if_env_higher(self, supadata, monkeypatch):
        monkeypatch.setenv("VISUAL_SUPADATA_MAX_MINUTES_EXPERT", "400")
        server = supadata()
        _, reason, _ = await vs.run_supadata_extract(YT_URL, duration_s=181 * 60, plan="expert")
        assert reason == "too_long"
        assert server.requests == []

    @pytest.mark.asyncio
    @pytest.mark.parametrize("duration_s", [None, 0, -5])
    async def test_unknown_duration_makes_no_call(self, supadata, duration_s):
        server = supadata()
        _, reason, credits = await vs.run_supadata_extract(YT_URL, duration_s=duration_s, plan="expert")
        assert (reason, credits) == ("unknown_duration", 0)
        assert server.requests == []

    @pytest.mark.asyncio
    async def test_disabled_by_env(self, supadata, monkeypatch):
        server = supadata()
        monkeypatch.setenv("VISUAL_SUPADATA_ENABLED", "false")
        _, reason, _ = await vs.run_supadata_extract(YT_URL, duration_s=60, plan="pro")
        assert reason == "disabled"
        assert server.requests == []

    @pytest.mark.asyncio
    async def test_no_key(self, supadata, monkeypatch):
        server = supadata()
        monkeypatch.setattr(vs, "get_supadata_key", lambda: "")
        _, reason, _ = await vs.run_supadata_extract(YT_URL, duration_s=60, plan="pro")
        assert reason == "no_key"
        assert server.requests == []

    @pytest.mark.asyncio
    async def test_reserve_blocks_before_post(self, supadata):
        # 3000 - 1460 = 1540 restants ; 10 min = 50 crédits → 1490 < 1500.
        server = supadata(used_credits=1460)
        analysis, reason, credits = await vs.run_supadata_extract(YT_URL, duration_s=600, plan="pro")
        assert (analysis, reason, credits) == (None, "credit_reserve", 0)
        assert server.paths() == [("GET", "/v1/me")]

    @pytest.mark.asyncio
    async def test_reserve_reached_exactly_still_runs(self, supadata):
        # 3000 - 1450 = 1550 ; 1550 - 50 = 1500 = réserve → autorisé.
        server = supadata(used_credits=1450, polls=[(200, {"status": "completed", "data": COMPLETED_DATA})])
        _, reason, _ = await vs.run_supadata_extract(YT_URL, duration_s=600, plan="pro")
        assert reason == "ok"
        assert ("POST", "/v1/extract") in server.paths()

    @pytest.mark.asyncio
    async def test_unreadable_balance_fails_closed(self, supadata):
        server = supadata(me_status=500)
        _, reason, credits = await vs.run_supadata_extract(YT_URL, duration_s=60, plan="pro")
        assert (reason, credits) == ("balance_unavailable", 0)
        assert ("POST", "/v1/extract") not in server.paths()

    @pytest.mark.asyncio
    async def test_limit_exceeded_at_post(self, supadata):
        supadata(post_status=429)
        analysis, reason, credits = await vs.run_supadata_extract(YT_URL, duration_s=60, plan="pro")
        assert (analysis, reason, credits) == (None, "limit_exceeded", 0)

    @pytest.mark.asyncio
    async def test_bad_request_at_post(self, supadata):
        supadata(post_status=400)
        _, reason, credits = await vs.run_supadata_extract(YT_URL, duration_s=60, plan="pro")
        assert (reason, credits) == ("http_400", 0)

    @pytest.mark.asyncio
    async def test_job_failed(self, supadata):
        supadata(
            polls=[
                (
                    200,
                    {
                        "status": "failed",
                        "error": {"error": "invalid-request", "message": "Video is too long"},
                    },
                )
            ]
        )
        analysis, reason, credits = await vs.run_supadata_extract(YT_URL, duration_s=600, plan="pro")
        assert analysis is None
        assert reason == "job_failed:invalid-request"
        assert credits == 50  # job lancé : les crédits sont peut-être consommés

    @pytest.mark.asyncio
    async def test_timeout(self, supadata, monkeypatch):
        supadata(polls=[(200, {"status": "queued"})])
        monkeypatch.setattr(vs, "extract_timeout_s", lambda duration_s: 0.0)
        analysis, reason, credits = await vs.run_supadata_extract(YT_URL, duration_s=60, plan="pro")
        assert (analysis, reason, credits) == (None, "timeout", 5)

    @pytest.mark.asyncio
    async def test_completed_without_usable_data(self, supadata):
        supadata(polls=[(200, {"status": "completed", "data": {}})])
        analysis, reason, _ = await vs.run_supadata_extract(YT_URL, duration_s=60, plan="pro")
        assert (analysis, reason) == (None, "empty_result")

    @pytest.mark.asyncio
    async def test_job_not_found(self, supadata):
        supadata(polls=[(404, {"error": "not-found"})])
        _, reason, _ = await vs.run_supadata_extract(YT_URL, duration_s=60, plan="pro")
        assert reason == "job_not_found"


# ═══════════════════════════════════════════════════════════════════════════════
# 🧹 normalize_extract_data
# ═══════════════════════════════════════════════════════════════════════════════


class TestNormalize:
    def test_parses_clock_strings_and_sorts(self):
        data = {
            "visual_hook": "x",
            "screen_text": [
                {"timestamp_s": "1:05", "text": "C", "visual": ""},
                {"timestamp_s": 12.5, "text": "A", "visual": ""},
                {"timestamp_s": "42s", "text": "B", "visual": ""},
                {"timestamp_s": "01:00:03", "text": "D", "visual": ""},
                {"timestamp_s": "n/a", "text": "ignored", "visual": ""},
            ],
        }
        out = vs.normalize_extract_data(data, duration_s=4000, plan="expert")
        assert [(e["timestamp_s"], e["text"]) for e in out["screen_text"]] == [
            (12.5, "A"),
            (42.0, "B"),
            (65.0, "C"),
            (3603.0, "D"),
        ]

    def test_clamps_timestamps_to_duration(self):
        data = {"screen_text": [{"timestamp_s": 999, "text": "Fin", "visual": ""}]}
        out = vs.normalize_extract_data(data, duration_s=100, plan="pro")
        assert out["screen_text"][0]["timestamp_s"] == 100

    def test_merges_consecutive_identical_screens(self):
        data = {
            "screen_text": [
                {"timestamp_s": 0, "text": "Slide 1", "visual": "Slide"},
                {"timestamp_s": 30, "text": "slide 1", "visual": "slide"},
                {"timestamp_s": 60, "text": "Slide 2", "visual": "Slide"},
                {"timestamp_s": 90, "text": "Slide 1", "visual": "Slide"},
            ]
        }
        out = vs.normalize_extract_data(data, duration_s=120, plan="pro")
        assert [e["timestamp_s"] for e in out["screen_text"]] == [0, 60, 90]
        assert out["visible_text"] == "Slide 1 | Slide 2"

    def test_downsamples_to_plan_cap(self):
        data = {"screen_text": [{"timestamp_s": i * 10, "text": f"T{i}", "visual": ""} for i in range(100)]}
        out = vs.normalize_extract_data(data, duration_s=1000, plan="pro")
        assert len(out["screen_text"]) == 40
        assert out["frames_downsampled"] is True
        assert out["screen_text"][0]["text"] == "T0"
        assert out["screen_text"][-1]["text"] == "T99"

    def test_skips_empty_entries_and_truncates_long_text(self):
        data = {
            "screen_text": [
                {"timestamp_s": 1, "text": " ", "visual": ""},
                {"timestamp_s": 2, "text": "x" * 2000, "visual": ""},
            ]
        }
        out = vs.normalize_extract_data(data, duration_s=10, plan="pro")
        assert len(out["screen_text"]) == 1
        assert len(out["screen_text"][0]["text"]) == vs.MAX_TEXT_PER_ENTRY

    def test_key_moments_capped_sorted_and_typed(self):
        data = {
            "visual_hook": "x",
            "key_moments": [{"timestamp_s": 100 - i, "description": f"m{i}", "type": "explosion"} for i in range(12)],
        }
        out = vs.normalize_extract_data(data, duration_s=200, plan="pro")
        moments = out["key_moments"]
        assert len(moments) == 8
        assert [m["timestamp_s"] for m in moments] == sorted(m["timestamp_s"] for m in moments)
        assert {m["type"] for m in moments} == {"peak"}

    def test_invalid_structure_becomes_other(self):
        out = vs.normalize_extract_data({"visual_hook": "x", "visual_structure": "ASMR"}, duration_s=10, plan="pro")
        assert out["visual_structure"] == "other"

    def test_seo_indicators_filtered(self):
        data = {
            "visual_hook": "x",
            "visual_seo_indicators": {
                "hook_brightness": "HIGH",
                "face_visible_in_hook": True,
                "burned_in_subtitles": "yes",
                "unknown": 1,
            },
        }
        out = vs.normalize_extract_data(data, duration_s=10, plan="pro")
        assert out["visual_seo_indicators"] == {"hook_brightness": "high", "face_visible_in_hook": True}

    @pytest.mark.parametrize("data", [{}, None, [], {"screen_text": [], "visual_hook": " "}])
    def test_returns_none_when_nothing_useful(self, data):
        assert vs.normalize_extract_data(data, duration_s=10, plan="pro") is None


class TestSchemaAndPrompt:
    def test_schema_has_no_size_bounds(self):
        dumped = json.dumps(vs.build_extract_schema())
        for keyword in ("minItems", "maxItems", "minLength", "maxLength"):
            assert keyword not in dumped

    def test_prompt_is_plain_text(self):
        prompt = vs.build_extract_prompt(samples=12, interval_s=30, lang="fr")
        assert "environ 12 relevés" in prompt
        assert '"type"' not in prompt  # Supadata refuse un schéma dans le prompt

    def test_unknown_lang_defaults_to_french(self):
        assert "en français" in vs.build_extract_prompt(samples=3, interval_s=30, lang="xx")
