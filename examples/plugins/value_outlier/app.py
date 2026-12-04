"""Value outlier: a minimal Portorium signal provider.

The heuristic is a TOY, here to show the plugin contract and nothing else: the
score rises as the declared customs value per kilogram falls below one fixed
reference. A real valuation check would compare like with like (commodity,
origin, period). Everything a plugin author needs is in this file:

* ``GET /health``        liveness, no token;
* ``POST /v1/signals``   scores one declaration, called by the core with a
  short-lived token that must be verified on every request.

Run it with ``uvicorn app:create_app --factory --port 8080``.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from decimal import Decimal
from typing import Annotated, Any

import jwt
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

PLUGIN_ID = "value-outlier"  # must equal "id" in manifest.json; it is the token audience
SIGNAL = "low_value_per_kg"  # must be listed under "signals" in manifest.json
MODEL_VERSION = "value-outlier-0.1.0"  # change it whenever the scoring changes
CORE_SUBJECT = "portorium-core"  # "sub" of the tokens the core uses to call plugins


class LineItem(BaseModel):
    customs_value: Decimal
    gross_weight_kg: Decimal


class Declaration(BaseModel):
    """Only the fields this plugin reads. The core sends the whole canonical declaration."""

    declaration_id: str
    line_items: list[LineItem]


class SignalRequest(BaseModel):
    contract_version: str
    request_id: str
    declaration: Declaration


def value_per_kg(declaration: Declaration) -> float | None:
    value = sum(line.customs_value for line in declaration.line_items)
    weight = sum(line.gross_weight_kg for line in declaration.line_items)
    return float(value / weight) if weight > 0 else None


def score(per_kg: float | None, reference: float) -> float:
    """0 at or above the reference, rising linearly to 1 as the value per kg falls to zero."""
    if per_kg is None:
        return 0.0
    return round(min(1.0, max(0.0, 1.0 - per_kg / reference)), 4)


def core_token_check(core: str, public_key: Any = None) -> Callable[[str], None]:
    """A dependency that lets a request through only with a valid token from the core."""
    jwks = jwt.PyJWKClient(f"{core}/.well-known/jwks.json")

    def verify(authorization: Annotated[str, Header()] = "") -> None:
        # Signature against the core's public key, issuer, audience and expiry: all four.
        token = authorization.removeprefix("Bearer ")
        try:
            key = public_key or jwks.get_signing_key_from_jwt(token).key
            claims = jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                issuer=core,
                audience=PLUGIN_ID,
                options={"require": ["exp", "iss", "aud", "sub"]},
            )
        except jwt.PyJWTError:
            raise HTTPException(status_code=401, detail="Invalid token") from None
        if claims["sub"] != CORE_SUBJECT:
            # A token a user delegated to this plugin: valid, but not the core asking.
            raise HTTPException(status_code=403, detail="Signals are computed for the core only")

    return verify


def create_app(
    core_url: str | None = None,
    reference_value_per_kg: float | None = None,
    public_key: Any = None,
) -> FastAPI:
    """Build the plugin. ``public_key`` replaces the JWKS lookup; tests pass the core's key."""
    core = (core_url or os.environ.get("PORTORIUM_CORE_URL", "http://localhost:8000")).rstrip("/")
    reference = reference_value_per_kg
    if reference is None:
        reference = float(os.environ.get("VALUE_OUTLIER_REFERENCE_PER_KG", "5.0"))
    if reference <= 0:
        raise ValueError("The reference value per kg must be positive.")
    app = FastAPI(title="Value outlier (example Portorium plugin)")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/v1/signals", dependencies=[Depends(core_token_check(core, public_key))])
    def signals(request: SignalRequest) -> dict[str, Any]:
        per_kg = value_per_kg(request.declaration)
        declared = "unknown (no weight)" if per_kg is None else f"{per_kg:.2f}"
        signal = {
            "name": SIGNAL,
            "score": score(per_kg, reference),
            "summary": "Toy heuristic: declared value per kg compared with one fixed reference.",
            "explanations": [
                {"label": "Declared value per kg", "detail": declared},
                {"label": "Reference value per kg", "detail": f"{reference:.2f}"},
            ],
        }
        return {"contract_version": "1", "model_version": MODEL_VERSION, "signals": [signal]}

    return app
