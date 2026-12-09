"""Build wizard asks before adding an extra copy, an off-colour or a banned card."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

BUILD = (Path(__file__).resolve().parent.parent / "web" / "js" / "90-build.js").read_text()


def _fn(name: str) -> str:
    start = BUILD.index(f"function {name}(")
    start = BUILD.rindex("\n", 0, start) + 1  # keep a leading `async`
    return BUILD[start : BUILD.index("\n}\n", start) + 3]


def _const(name: str) -> str:
    start = BUILD.index(f"const {name} ")
    return BUILD[start : BUILD.index(";\n", start) + 2]


META = {
    "junk diver": {"color_identity": [], "legalities": {"commander": "legal"}},
    "lightning bolt": {"color_identity": ["R"], "legalities": {"commander": "legal"}},
    "mana crypt": {"color_identity": [], "legalities": {"commander": "banned"}},
    "wastes": {"color_identity": [], "legalities": {"commander": "legal"}},
}


def _run(
    expr: str,
    *,
    answer: bool = False,
    deck: dict | None = None,
    partner: str = "",
    partner_ci: list[str] | None = None,
) -> object:
    node = shutil.which("node")
    if node is None:  # pragma: no cover
        pytest.skip("node not available")
    script = (
        f"let _build = {{commander: 'Karn, Legacy Reforged', partner: {json.dumps(partner)}, "
        f"deck: {json.dumps(deck or {'Junk Diver': 1})}}};\n"
        "let _buildCmdCard = {color_identity: []};\n"
        f"let _buildPartnerCard = {json.dumps({'color_identity': partner_ci} if partner_ci else None)};\n"
        f"const _cardMetaCache = {json.dumps(META)};\n"
        "const asked = [];\n"
        f"const confirm = (msg) => {{ asked.push(msg); return {json.dumps(answer)}; }};\n"
        "const _ensureCardMeta = async () => {};\n"
        "const _saveBuild = () => {}; const _scheduleBuildAnalyze = () => {};\n"
        + _const("_BASIC_FOR")
        + _const("_COLOR_OF_BASIC")
        + _const("_BASIC_NAMES")
        + _fn("_buildCmdNames")
        + _fn("_buildCI")
        + _fn("_buildMaxed")
        + _fn("_addProblems")
        + _fn("_buildAdd")
        + "const _pickBasicToRemove = () => 'Wastes';\n"
        + _fn("_buildSwapIn")
        + f"(async () => {{ const r = {expr}; console.log(JSON.stringify({{r: await r, asked, deck: _build.deck}})); }})();\n"
    )
    proc = subprocess.run([node, "-e", script], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_problems_name_each_rule_broken() -> None:
    out = _run("[_addProblems('Junk Diver'), _addProblems('Lightning Bolt'), _addProblems('Mana Crypt')]")
    assert out["r"] == [["already in the deck"], ["outside the commander's colours"], ["banned in Commander"]]


def test_extra_copy_asks_and_cancel_keeps_deck() -> None:
    out = _run("_buildAdd('Junk Diver')", answer=False)
    assert out["r"] is False
    assert out["deck"] == {"Junk Diver": 1}
    assert out["asked"] == ["Junk Diver is already in the deck. Add anyway?"]


def test_confirm_adds_anyway() -> None:
    out = _run("_buildAdd('Mana Crypt')", answer=True)
    assert out["r"] is True and out["deck"]["Mana Crypt"] == 1
    assert out["asked"] == ["Mana Crypt is banned in Commander. Add anyway?"]


def test_valid_card_and_basics_add_without_asking() -> None:
    out = _run("Promise.all([_buildAdd('Wastes'), _buildAdd('Wastes'), _buildAdd('Sol Ring')])")
    assert out["asked"] == []
    assert out["deck"] == {"Junk Diver": 1, "Wastes": 2, "Sol Ring": 1}


def test_swap_in_asks_too_and_cancel_keeps_the_basic() -> None:
    out = _run("_buildSwapIn('Lightning Bolt', '')", deck={"Wastes": 3})
    assert out["r"] is False
    assert out["deck"] == {"Wastes": 3}
    assert out["asked"] == ["Lightning Bolt is outside the commander's colours. Add anyway?"]


def test_partner_widens_the_identity_and_cannot_be_added_again() -> None:
    out = _run(
        "[_addProblems('Lightning Bolt'), _addProblems('Tymna the Weaver')]",
        partner="Tymna the Weaver",
        partner_ci=["R"],
    )
    assert out["r"][0] == []
    assert out["r"][1] == ["already in the deck"]
