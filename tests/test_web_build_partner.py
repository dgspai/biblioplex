"""Deck builder: a second commander (Partner, Background, Doctor's companion).

Static pins over web/js/*.js (app.js has no JS unit harness).
"""

from __future__ import annotations

from tests.web_assets import app_js

JS = app_js()


def _fn(name: str) -> str:
    start = JS.index(name)
    return JS[start : JS.index("\n}\n", start)]


def test_decklist_lists_both_commanders_under_commander() -> None:
    assert '"Commander", ..._buildCmdNames()' in _fn("function _buildDecklist")


def test_partner_field_offers_only_legal_partners() -> None:
    body = _fn("async function _renderPartnerField")
    assert "/commanders/partners?name=" in body
    assert "if (!_buildPartnerPool.names.length) { el.innerHTML = \"\"; return; }" in body


def test_set_partner_rejects_names_outside_the_pool() -> None:
    start = JS.index('e.target.closest("#buildSetPartner")')
    handler = JS[start : JS.index("#buildSuggestCmd", start)]
    assert "_buildPartnerPool.names.find" in handler
    assert "state-error" in handler


def test_new_commander_drops_the_partner() -> None:
    start = JS.index('e.target.closest("#buildSetCmd")')
    handler = JS[start : JS.index("#buildSetPartner", start)]
    assert '_build.partner = ""' in handler


def test_colour_identity_is_the_union_of_both_commanders() -> None:
    assert "_buildPartnerCard].flatMap" in _fn("function _buildCI")
    search = _fn("async function _runBuildSearch")
    assert "_buildCI()" in search


def test_save_sends_the_pair_joined_like_effective_commander() -> None:
    assert JS.count('commander: _buildCmdNames().join(" // ") || null') == 2


def test_loading_a_saved_deck_keeps_the_companion_out_of_the_command_zone() -> None:
    body = _fn("async function _loadSavedDeck")
    assert "meta.companion" in body
    assert "listCmds.length < 2" in body
