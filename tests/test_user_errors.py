"""Only text we wrote ourselves reaches a client; Python's and httpx's own words do not."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from biblioplex.dsl.card_list_filter import dsl_error
from biblioplex.dsl.cards_table import CARDS
from biblioplex.dsl.compiler import compile_ast
from biblioplex.dsl.parser import parse
from biblioplex.errors import UserError
from biblioplex.inventory.deckbox import extract_deckbox_export_url

ROUTERS = Path(__file__).resolve().parent.parent / "src" / "biblioplex" / "routers"


@pytest.mark.parametrize(
    ("q", "details"),
    [
        ("cmc=abc", "not a number: abc"),
        ("cmc=", "empty numeric value"),
        ("c=zzz", "unknown color spec: zzz"),
        ("id:²", "unknown color spec: ²"),
        ("id=" + "9" * 5000, None),
        ('t:"abc', "unterminated quoted string"),
        ("t:((", "expected predicate, got EOF"),
        ("nope:x", "unsupported operator: nope"),
    ],
)
def test_a_bad_query_is_explained_in_our_words(q: str, details: str | None) -> None:
    with pytest.raises(UserError) as exc:
        compile_ast(parse(q), CARDS)
    if details:
        assert exc.value.details == details


@pytest.mark.parametrize("q", ["m:{²}", "m:{" + "9" * 5000 + "}"])
def test_an_odd_mana_symbol_matches_nothing_instead_of_failing(q: str) -> None:
    compile_ast(parse(q), CARDS)


def test_an_unclosed_quote_is_a_mistyped_filter() -> None:
    assert dsl_error('t:"abc') == "unterminated quoted string"
    assert dsl_error("Sol Ring") is None


def test_a_bad_deckbox_url_is_explained() -> None:
    with pytest.raises(UserError, match="Invalid Deckbox URL or Set ID"):
        extract_deckbox_export_url("not a set")


def test_routers_do_not_send_the_text_of_an_exception() -> None:
    leaks = [
        f"{path.name}:{n}"
        for path in ROUTERS.rglob("*.py")
        for n, line in enumerate(path.read_text().splitlines(), 1)
        if re.search(r"str\(exc\)|\{exc\b", line)
    ]
    assert leaks == []
