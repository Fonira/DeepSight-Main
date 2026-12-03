"""
Le chat texte et l'agent vocal voient la couche visuelle de l'analyse.

`build_rich_context` alimente le chat (`format_for_chat`) et la voix
(`format_for_voice`) : la couche visuelle (`Summary.visual_analysis`, texte à
l'écran horodaté) doit y figurer, juste après l'analyse.
"""

import json
from types import SimpleNamespace

import pytest

from chat.context_builder import RichContext, _extract_visual_context, _format_context

VISUAL = {
    "source": "supadata_extract",
    "visual_hook": "Titre plein écran",
    "visual_structure": "slides",
    "summary_visual": "Slides commentées",
    "screen_text": [
        {"timestamp_s": 30.0, "text": "Rs = 2GM / c²", "visual": "Équation au tableau"},
    ],
    "visible_text": "Rs = 2GM / c²",
    "key_moments": [],
}


class TestExtractVisualContext:
    def test_dict(self):
        block = _extract_visual_context(SimpleNamespace(visual_analysis=VISUAL))
        assert "  • [00:30] « Rs = 2GM / c² » — Équation au tableau" in block
        assert "COUCHE VISUELLE" in block

    def test_json_string(self):
        block = _extract_visual_context(SimpleNamespace(visual_analysis=json.dumps(VISUAL)))
        assert "Rs = 2GM / c²" in block

    @pytest.mark.parametrize("value", [None, {}, "", "pas du json", [], 42])
    def test_absent_or_invalid(self, value):
        assert _extract_visual_context(SimpleNamespace(visual_analysis=value)) == ""

    def test_summary_without_column(self):
        assert _extract_visual_context(SimpleNamespace()) == ""


class TestFormatContext:
    def _ctx(self, **overrides):
        ctx = RichContext(
            video_title="Les trous noirs",
            channel_name="Science",
            duration_str="10min00s",
            summary_content="## Analyse\nLes trous noirs courbent l'espace-temps.",
            transcript="[00:30] Voici l'équation du rayon de Schwarzschild.",
            transcript_strategy="full",
            transcript_total_chars=50,
        )
        for key, value in overrides.items():
            setattr(ctx, key, value)
        return ctx

    @pytest.mark.parametrize("mode", ["chat", "voice"])
    def test_visual_section_follows_the_analysis(self, mode):
        block = _extract_visual_context(SimpleNamespace(visual_analysis=VISUAL))
        out = _format_context(self._ctx(visual_context=block), max_chars=50_000, language="fr", mode=mode)

        assert "## Ce qui est montré à l'écran" in out
        assert out.index("## Analyse DeepSight complète") < out.index("## Ce qui est montré à l'écran")
        assert out.index("## Ce qui est montré à l'écran") < out.index("## Transcript complet")
        assert "Rs = 2GM / c²" in out

    def test_english_header(self):
        out = _format_context(self._ctx(visual_context="bloc visuel"), max_chars=50_000, language="en")
        assert "## What the video shows on screen\nbloc visuel" in out

    def test_no_visual_no_section(self):
        out = _format_context(self._ctx(), max_chars=50_000, language="fr")
        assert "montré à l'écran" not in out
