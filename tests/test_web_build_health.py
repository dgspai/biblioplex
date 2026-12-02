"""Deck list rows carry one health signal: a rule break, else a cut reason."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

BUILD = (Path(__file__).resolve().parent.parent / "web" / "js" / "90-build.js").read_text()


def _fn(name: str) -> str:
    start = BUILD.index(f"function {name}(")
    return BUILD[start : BUILD.index("\n}\n", start) + 3]


def _const(name: str) -> str:
    start = BUILD.index(f"const {name} ")
    return BUILD[start : BUILD.index(";\n", start) + 2]


def _reason(text: str, weight: int) -> dict[str, object]:
    return {"code": "x", "text": text, "weight": weight}


CUTS = {
    "over": 3,
    "flags": [
        {"name": "Junk Diver", "reason": "over_max_copies", "detail": "", "cut": 1},
        {"name": "Lightning Bolt", "reason": "color_identity", "detail": "", "cut": 1},
    ],
    "ranked": [
        {"name": "Junk Diver", "score": 9, "reasons": [_reason("extra plan", 2)]},
        {"name": "Platinum Angel", "score": 3, "reasons": [_reason("MV 6+", 1), _reason("extra plan", 2)]},
        {"name": "Duplicant", "score": 2, "reasons": [_reason("extra plan", 2)]},
        {"name": "Sol Ring", "score": -6, "reasons": [_reason("combo piece", -5)]},
    ],
}


def _health(cuts: object) -> object:
    node = shutil.which("node")
    if node is None:  # pragma: no cover
        pytest.skip("node not available")
    script = (
        _const("_CUT_FLAG_LABEL")
        + _fn("_healthMap")
        + f"console.log(JSON.stringify(_healthMap({json.dumps(cuts)})));\n"
    )
    proc = subprocess.run([node, "-e", script], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_rule_breaks_win_over_cut_reasons() -> None:
    h = _health(CUTS)
    assert h["junk diver"] == {"kind": "bad", "text": "extra copies"}
    assert h["lightning bolt"] == {"kind": "bad", "text": "off colour"}


def test_cut_marks_only_what_free_cuts_leave_with_top_reason() -> None:
    h = _health(CUTS)  # over 3, free cuts 2 -> 1 cut candidate, skipping flagged cards
    assert h["platinum angel"] == {"kind": "cut", "text": "extra plan"}
    assert "duplicant" not in h and "sol ring" not in h


def test_at_or_under_100_only_rule_breaks_show() -> None:
    h = _health({**CUTS, "over": 0})
    assert set(h) == {"junk diver", "lightning bolt"}


def test_no_cuts_payload_means_no_signals() -> None:
    assert _health(None) == {}


def test_deck_row_renders_the_signal_visibly() -> None:
    row = _fn("_dlRow")
    assert "_buildHealth[" in row and "dl-health" in row


def test_rule_break_row_is_never_dimmed() -> None:
    assert 'h.kind === "bad" && mark === "dim"' in _fn("_dlRow")


def test_signalled_rows_and_stack_cards_get_a_health_class() -> None:
    row = _fn("_dlRow")
    assert "` health-${h.kind}`" in row
    css = (Path(__file__).resolve().parent.parent / "web" / "style.css").read_text()
    for sel in (".build-dl-row.health-bad", ".build-dl-row.health-cut",
                ".build-stack-card.health-bad", ".build-stack-card.health-cut"):
        assert sel in css, sel
