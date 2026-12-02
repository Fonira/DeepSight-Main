"""Réactivité de l'agent vocal (2026-12-02) : réglage de tour de parole.

Le curseur de préférences (0–1, 0,5 par défaut) retombait toujours sur
« normal » : le dictionnaire de correspondance n'attendait que des libellés.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from voice.router import _turn_eagerness  # noqa: E402


def test_default_slider_answers_fast():
    assert _turn_eagerness(0.5) == "eager"
    assert _turn_eagerness(1.0) == "eager"


def test_lowered_slider_waits_longer():
    assert _turn_eagerness(0.3) == "normal"
    assert _turn_eagerness(0.1) == "patient"


def test_labels_are_kept():
    assert _turn_eagerness("normal") == "normal"
    assert _turn_eagerness("patient") == "patient"
    assert _turn_eagerness("low") == "patient"
    assert _turn_eagerness("medium") == "normal"
    assert _turn_eagerness("high") == "eager"


def test_unknown_values_default_to_eager():
    assert _turn_eagerness(None) == "eager"
    assert _turn_eagerness("bogus") == "eager"
