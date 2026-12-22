"""A combo row in a deck or build opens over the page instead of leaving it."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMBOS = (ROOT / "web" / "js" / "40-combos.js").read_text()


def _fn(name: str) -> str:
    body = COMBOS[COMBOS.index(f"function {name}(") :]
    return body[: body.index("\n}\n")]


def test_combo_opens_in_the_shared_dialog() -> None:
    body = _fn("openComboDialog")
    assert "/combos/${encodeURIComponent(id)}" in body
    assert "_renderComboDetail(" in body and "_fillComboThumbs(" in body
    assert '$("#cardDialog").showModal()' in body


def test_plain_clicks_on_combo_rows_stay_on_the_page() -> None:
    handler = COMBOS[COMBOS.index('closest("a.build-combo")') :][:400]
    assert "e.metaKey" in handler and "e.preventDefault()" in handler
    assert "openComboDialog(" in handler


def test_dialog_opened_from_build_adds_the_missing_card() -> None:
    body = _fn("_renderComboDetail")
    assert "missing(name)" in body and "data-build-detail-add" in body
    assert '"#buildPane") ? (name) => !_buildMaxed(name)' in COMBOS
