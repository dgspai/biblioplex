"""`-X` is the complement of `X`: a card where X is NULL (unknown) still matches."""

from __future__ import annotations

import warnings

import pytest

from biblioplex.dsl.cards_table import CARDS
from biblioplex.dsl.compiler import compile_ast
from biblioplex.dsl.parser import parse
from tests.dsl.test_compiler import render


@pytest.mark.parametrize("q", ["-pow>3", "-land:tapped", "-pred:plan", "-t:creature"])
def test_negation_treats_null_as_false(q: str) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        sql = render(compile_ast(parse(q), CARDS))
    assert "NOT coalesce(" in sql and "false)" in sql


@pytest.mark.parametrize("q", ["-otag:mill", "-is:owned", "-kw:flying"])
def test_negated_exists_stays_bare_for_the_anti_join(q: str) -> None:
    sql = render(compile_ast(parse(q), CARDS))
    assert "NOT (EXISTS" in sql and "coalesce(EXISTS" not in sql
