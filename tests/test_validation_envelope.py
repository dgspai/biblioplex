"""FastAPI request-validation 422s use the same Scryfall envelope as other errors."""

from __future__ import annotations

from biblioplex.main import create_app

from ._search_helpers import client, settings


async def test_bad_path_param_is_scryfall_envelope() -> None:
    app = create_app(settings=settings())
    async for c in client(app):
        resp = await c.get("/cards/not-a-uuid")
    assert resp.status_code == 422
    body = resp.json()
    assert "detail" not in body
    assert body["object"] == "error"
    assert body["status"] == 422
    assert body["code"] == "bad_request"
    # Field info is kept: human string + structured per-field list.
    assert "path.card_id" in body["details"]
    assert body["warnings"][0].startswith("path.card_id: ")


async def test_missing_body_field_names_the_field() -> None:
    app = create_app(settings=settings())
    async for c in client(app):
        resp = await c.post("/decks/analyze", json={})
    assert resp.status_code == 422
    body = resp.json()
    assert (body["object"], body["status"], body["code"]) == ("error", 422, "bad_request")
    assert any(w.startswith("body.") for w in body["warnings"])


async def _raise_from_route(exc: Exception) -> dict:
    from httpx import ASGITransport, AsyncClient

    app = create_app(settings=settings())

    @app.get("/boom")
    async def boom() -> None:
        raise exc

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://t") as c:
        resp = await c.get("/boom")
    return {"status": resp.status_code, **resp.json()}


async def test_statement_timeout_is_a_503_envelope() -> None:
    import psycopg
    from sqlalchemy.exc import OperationalError

    exc = OperationalError("SELECT 1", {}, psycopg.errors.QueryCanceled("canceling statement"))
    body = await _raise_from_route(exc)
    assert (body["status"], body["object"], body["code"]) == (503, "error", "timeout")
    assert "too long" in body["details"]


async def test_unhandled_error_is_a_500_envelope() -> None:
    body = await _raise_from_route(RuntimeError("secret internals"))
    assert (body["status"], body["object"], body["code"]) == (500, "error", "internal_error")
    assert "secret" not in body["details"]
