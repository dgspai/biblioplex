"""Build drafts live per device: a stale or unlinked draft must not silently
duplicate or overwrite the saved deck another device moved on."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

BUILD = (Path(__file__).resolve().parent.parent / "web" / "js" / "90-build.js").read_text()
CORE = (Path(__file__).resolve().parent.parent / "web" / "js" / "00-core.js").read_text()


def _fn(src: str, name: str) -> str:
    start = src.index(f"function {name}(")
    return src[start : src.index("\n}\n", start) + 3]


def _drift(tmp_path: Path, build: dict, decks: dict, status: int = 404, out: str = "d && d.id") -> object:
    node = shutil.which("node")
    if node is None:  # pragma: no cover
        pytest.skip("node not available")
    js = (
        f"const _build = {json.dumps(build)};\n"
        f"const DECKS = {json.dumps(decks)}, STATUS = {status};\n"
        "const _saveBuild = () => {};\n"
        "async function api(p) {\n"
        "  if (p.startsWith('/decks?')) return { data: Object.values(DECKS) };\n"
        "  const d = DECKS[decodeURIComponent(p.split('/')[2])];\n"
        "  if (!d) throw Object.assign(new Error('gone'), { status: STATUS }); return d; }\n"
        + _fn(BUILD, "_buildCmdNames")
        + _fn(BUILD, "_unlinkBuild")
        + "async " + _fn(BUILD, "_buildDrift")
        + f"_buildDrift().then((d) => console.log(JSON.stringify({out})));"
    )
    script = tmp_path / "t.js"
    script.write_text(js)
    proc = subprocess.run([node, str(script)], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


TIVIT = {"id": "a", "name": "Tivit (built)", "version": 8, "commander": "Tivit, Seller of Secrets"}


def test_linked_draft_behind_the_saved_head_drifts(tmp_path: Path) -> None:
    b = {"commander": "Tivit, Seller of Secrets", "sourceId": "a", "sourceVersion": 4}
    assert _drift(tmp_path, b, {"a": TIVIT}) == "a"


def test_linked_draft_at_the_head_does_not_drift(tmp_path: Path) -> None:
    b = {"commander": "Tivit, Seller of Secrets", "sourceId": "a", "sourceVersion": 8}
    assert _drift(tmp_path, b, {"a": TIVIT}) is None


def test_draft_linked_before_versions_adopts_the_head_quietly(tmp_path: Path) -> None:
    b = {"commander": "Tivit, Seller of Secrets", "sourceId": "a"}
    assert _drift(tmp_path, b, {"a": TIVIT}) is None


def test_linked_draft_of_a_deleted_deck_does_not_drift(tmp_path: Path) -> None:
    b = {"commander": "Tivit, Seller of Secrets", "sourceId": "gone", "sourceVersion": 1}
    assert _drift(tmp_path, b, {"a": TIVIT}) is None


def test_unlinked_draft_matches_a_saved_deck_by_commander(tmp_path: Path) -> None:
    b = {"commander": "tivit, seller of secrets"}
    assert _drift(tmp_path, b, {"a": TIVIT}) == "a"


def test_unlinked_draft_once_dismissed_stays_quiet(tmp_path: Path) -> None:
    b = {"commander": "Tivit, Seller of Secrets", "driftSeen": "a"}
    assert _drift(tmp_path, b, {"a": TIVIT}) is None


def test_unlinked_draft_without_commander_never_drifts(tmp_path: Path) -> None:
    assert _drift(tmp_path, {"commander": ""}, {"a": TIVIT}) is None


def test_every_link_records_the_version() -> None:
    assert "_build.sourceVersion = meta.version" in _fn(BUILD, "_loadSavedDeck")
    for sel in ("#buildSaveDeck", "#buildSaveVersion"):
        handler = BUILD[BUILD.index(f'closest("{sel}")') :]
        assert "_build.sourceVersion = deck.version" in handler[: handler.index("return;\n  }")]


def test_saves_confirm_before_duplicating_or_overwriting() -> None:
    for sel in ("#buildSaveDeck", "#buildSaveVersion"):
        handler = BUILD[BUILD.index(f'closest("{sel}")') :]
        handler = handler[: handler.index("return;\n  }")]
        assert "await _buildDrift()" in handler and "window.confirm(" in handler


def test_opening_the_build_tab_checks_for_drift() -> None:
    assert "_checkBuildDrift()" in CORE[CORE.index("const _TAB_LOADERS") :][:900]
    assert 'id="buildDrift"' in _fn(BUILD, "_renderBuild")


HALDAN = {"id": "h", "name": "Haldan", "version": 1,
          "commander": "Haldan, Avid Arcanist // Pako, Arcane Retriever"}


def test_partners_match_a_saved_pair_in_either_order(tmp_path: Path) -> None:
    b = {"commander": "Pako, Arcane Retriever", "partner": "Haldan, Avid Arcanist"}
    assert _drift(tmp_path, b, {"h": HALDAN}) == "h"
    assert _drift(tmp_path, {"commander": "Pako, Arcane Retriever"}, {"h": HALDAN}) is None


@pytest.mark.parametrize(("status", "linked"), [(404, False), (502, True)])
def test_only_a_deleted_deck_unlinks_the_draft(tmp_path: Path, status: int, linked: bool) -> None:
    b = {"commander": "Tivit, Seller of Secrets", "sourceId": "deleted", "sourceVersion": 8}
    out = "[d, 'sourceId' in _build]"
    assert _drift(tmp_path, b, {"a": TIVIT}, status, out) == [None, linked]
