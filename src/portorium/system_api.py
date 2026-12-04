"""The routes that need no token: liveness, readiness and the platform's public key."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from portorium.context import ContextDep
from portorium.db import ping
from portorium.envelope import Envelope, error_response

router = APIRouter(tags=["system"])


@router.get("/health")
def health() -> Envelope[dict[str, str]]:
    """Liveness: the process answers."""
    return Envelope(data={"status": "ok"})


@router.get("/ready", response_model=Envelope[dict[str, str]])
def ready(request: Request) -> JSONResponse:
    """Readiness: the database answers too."""
    if not ping(request.app.state.engine):
        return error_response(503, "unavailable", "The database is not reachable.")
    return JSONResponse({"data": {"status": "ready"}, "error": None, "meta": None})


@router.get("/.well-known/jwks.json")
def jwks(context: ContextDep) -> JSONResponse:
    """The key plugins verify platform tokens with.

    Served as a bare JWK Set (RFC 7517), not in the envelope: standard JWT
    libraries fetch this URL and expect that exact shape.
    """
    return JSONResponse(context.keys.jwks(), headers={"Cache-Control": "public, max-age=300"})
