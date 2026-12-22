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


def test_search_results_page_in_twenties() -> None:
    """Only the first 20 of a wide owned search ever showed."""
    run = _fn("_runBuildSearch")
    assert "_buildSearchAll = cards;" in run and "_buildShown = _BUILD_PAGE;" in run
    assert "out.innerHTML = _searchRowsHtml();" in run
    rows = _fn("_searchRowsHtml")
    assert "_buildSearchAll.slice(0, _buildShown)" in rows and "data-build-more" in rows
    click = JS[JS.index('closest("[data-build-more]")') :][:500]
    assert "_buildShown += _BUILD_PAGE" in click
    # Past the first server page (175 cards), More fetches the next one.
    assert "_buildSearchNext()" in click and "res.has_more" in run
    assert "_runBuildSearch(_TOP_LIMITS[1])" in click


def test_a_slow_search_never_overwrites_a_newer_one() -> None:
    assert _fn("_runBuildSearch").count("mine !== _buildSearchSeq") == 3
