"""Build tab search: the typed query can't escape the build's own filters."""

from __future__ import annotations

from pathlib import Path

JS = (Path(__file__).resolve().parent.parent / "web" / "js" / "90-build.js").read_text()


def _fn(name: str) -> str:
    body = JS[JS.index(f"function {name}(") :]
    return body[: body.index("\n}\n")]


def test_typed_query_is_parenthesised() -> None:
    """`a OR b` joined bare to `f:commander id<=wub is:owned` lets `a` skip every filter."""
    body = _fn("_runBuildSearch")
    assert "parts.push(`(${q})`)" in body
    assert "if (q) parts.push(q);" not in body


def test_echo_shows_only_the_query_that_ran() -> None:
    assert "ramp lands only" not in JS


def test_review_waits_for_analysis_instead_of_claiming_an_empty_deck() -> None:
    """Opening Build on a saved review flashed "nothing to review" beside its hand."""
    body = _fn("_renderReviewSummary")
    assert '_buildCount() ? "" :' in body
