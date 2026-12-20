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
