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
    handler = _fn("async function _setPartner")
    assert "_buildPartnerPool.names.find" in handler
    assert "_cmdError(`" in handler


def test_new_commander_drops_the_partner() -> None:
    handler = _fn("async function _setCommander")
    assert '_build.partner = ""' in handler


def test_colour_identity_is_the_union_of_both_commanders() -> None:
    assert "_buildPartnerCard].flatMap" in _fn("function _buildCI")
    search = _fn("async function _runBuildSearch")
    assert "_buildCI()" in search


def test_save_sends_the_pair_joined_like_effective_commander() -> None:
    assert JS.count("_buildDeckBody(name)") == 3  # defined once, used by both saves
    assert JS.count('commander: _buildCmdNames().join(" // ") || null') == 1


def test_loading_a_saved_deck_keeps_the_companion_out_of_the_command_zone() -> None:
    body = _fn("async function _loadSavedDeck")
    assert "meta.companion" in body
    assert "listCmds.length < 2" in body


def test_partner_accepts_part_of_a_name_and_checks_for_a_saved_deck() -> None:
    handler = _fn("async function _setPartner")
    assert "_holdsWords(n, v)" in handler
    assert "_checkBuildDrift()" in handler
