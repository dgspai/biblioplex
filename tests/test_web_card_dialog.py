"""Build rows open the shared card detail in a dialog (touch has no hover preview)."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HTML = (ROOT / "web" / "index.html").read_text()
CORE = (ROOT / "web" / "js" / "00-core.js").read_text()
BUILD = (ROOT / "web" / "js" / "90-build.js").read_text()
COMBOS = (ROOT / "web" / "js" / "40-combos.js").read_text()


def _fn(src: str, name: str) -> str:
    start = src.index(f"function {name}(")
    return src[start : src.index("\n}\n", start) + 3]


def test_one_shared_card_dialog_in_the_shell() -> None:
    assert '<dialog id="cardDialog"' in HTML
    assert 'id="cardDialogBody"' in HTML
    assert "data-close-dialog" in HTML[HTML.index('<dialog id="cardDialog"') :]


def test_open_card_dialog_reuses_select_card() -> None:
    body = _fn(CORE, "openCardDialog")
    assert "selectCard(id, " in body and "showModal()" in body


def test_build_names_open_the_dialog() -> None:
    i = BUILD.index('buildPaneEl.addEventListener("click"')
    handler = BUILD[i : i + 4000]
    assert ".build-dl-name" in handler and ".cut-name" in handler and ".cut-vs-name" in handler
    assert "openCardDialog(" in handler


def test_random_card_targets_the_cards_pane_explicitly() -> None:
    # renderDetail() without a target reuses the LAST pane, which may be the dialog.
    assert "renderDetail(card);" not in COMBOS



def test_phone_split_rule_does_not_hide_the_dialogs_detail() -> None:
    css = (ROOT / "web" / "style.css").read_text()
    # A bare `:not(.detail-open) > .detail-pane` also matched #cardDialogBody.
    hide = [ln.strip() for ln in css.splitlines() if ":not(.detail-open) > :is(.detail-pane" in ln]
    assert hide == [":is(.cards-split, .decks-split):not(.detail-open) > :is(.detail-pane, .decks-detail-col),"]
