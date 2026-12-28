"""Build tab: basic lands (Wastes included) take any number of copies."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS = (Path(__file__).resolve().parent.parent / "web" / "js" / "90-build.js").read_text()


def _fn(name: str) -> str:
    body = JS[JS.index(f"function {name}(") :]
    return body[: body.index("\n}\n") + 2]


def _const(name: str) -> str:
    body = JS[JS.index(f"const {name} ") :]
    return body[: body.index(";\n") + 2]


def _run(setup: str, expr: str) -> object:
    node = shutil.which("node")
    if node is None:  # pragma: no cover
        pytest.skip("node not available")
    script = (
        "const escapeHtml = (s) => s;\n"
        + setup
        + _const("_BASIC_FOR")
        + _const("_COLOR_OF_BASIC")
        + _const("_BASIC_NAMES")
        + _fn("_buildCmdNames")
        + _fn("_buildCI")
        + _fn("_buildMaxed")
        + _fn("_addBtn")
        + _fn("_pipBasicAllocation")
        + _const("_LAND_MIX")
        + _fn("_buildLandTarget")
        + _fn("_buildLandsHave")
        + _const("_colourless")
        + _fn("_buildLandMix")
        + _fn("_basicsNeed")
        + f"console.log(JSON.stringify({expr}));\n"
    )
    proc = subprocess.run([node, "-e", script], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def _state(deck: dict, pips: dict | None = None, ci: list | None = None) -> str:
    return (
        f"let _build = {{commander: 'Kozilek', deck: {json.dumps(deck)}}};\n"
        f"let _buildAnalysis = {{pips: {json.dumps(pips or {})}}};\n"
        f"let _buildCmdCard = {{color_identity: {json.dumps(ci or [])}}};\n"
        "let _buildPartnerCard = null;\n"
    )


def test_basic_in_deck_is_not_maxed() -> None:
    s = _state({"Wastes": 1, "Plains": 2, "Sol Ring": 1})
    assert _run(s, "[_buildMaxed('Wastes'), _buildMaxed('Plains')]") == [False, False]


@pytest.mark.parametrize("name", ["Snow-Covered Wastes", "Snow-Covered Forest"])
def test_snow_covered_basic_is_not_maxed(name: str) -> None:
    assert _run(_state({name: 2}), f"_buildMaxed({json.dumps(name)})") is False


def test_snow_covered_basic_counts_as_its_colour() -> None:
    assert _run(_state({}), "_COLOR_OF_BASIC['Snow-Covered Island']") == "U"


def test_nonbasic_and_commander_are_maxed() -> None:
    s = _state({"Sol Ring": 1})
    assert _run(s, "[_buildMaxed('Sol Ring'), _buildMaxed('Kozilek')]") == [True, True]


def test_basic_in_deck_keeps_an_add_button_with_its_count() -> None:
    html = _run(_state({"Wastes": 3}), "_addBtn('Wastes', _buildMaxed('Wastes'), false)")
    assert "data-build-add" in html and "3" in html


def test_colorless_commander_fills_with_wastes() -> None:
    assert _run(_state({}), "_pipBasicAllocation(10)") == {"Wastes": 10}


def test_a_coloured_deck_never_fills_with_wastes() -> None:
    s = _state({}, pips={"W": 1, "C": 1}, ci=["W"])
    assert _run(s, "_pipBasicAllocation(10)") == {"Plains": 10}
    assert _run(_state({}, pips={"C": 3}), "_pipBasicAllocation(10)") == {"Wastes": 10}


def test_basics_fill_stops_at_the_mix() -> None:
    """An empty three-colour mana base was offered 40 basics under "basic 0/13"."""
    def need(basic: int, lands: int) -> object:
        a = {"land_target": 40, "counts": {"land": lands}, "lands": {"categories": {"basic": basic}}}
        return _run(
            _state({}, ci=["W", "U", "B"]) + f"_buildAnalysis = {json.dumps(a)};\n", "_basicsNeed()"
        )

    assert need(0, 0) == 13
    assert need(4, 38) == 2  # never past the land target
    assert need(13, 37) == 3  # past the mix, fill what the land total still lacks
    assert need(15, 45) == 0


def test_a_colourless_deck_has_no_land_categories_to_fill() -> None:
    s = _state({}).replace("{pips: {}}", "{pips: {}, land_target: 40}")
    assert _run(s, "_basicsNeed()") == 0
    assert _run(s, "_buildLandMix()") == {"basic": 0}
    mono = _run(_state({}, ci=["G"]), "_buildLandMix()")
    assert isinstance(mono, dict) and mono["basic"] == 27
