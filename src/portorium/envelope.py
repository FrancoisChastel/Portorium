"""The one response shape every JSON endpoint uses."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fastapi.responses import JSONResponse
from pydantic import BaseModel


class Envelope[T](BaseModel):
    data: T
    error: None = None
    meta: dict[str, Any] | None = None


def page_meta(total: int, limit: int, offset: int) -> dict[str, Any]:
    return {"total": total, "limit": limit, "offset": offset}


def error_response(
    status_code: int,
    code: str,
    message: str,
    details: Any = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    body = {
        "data": None,
        "error": {"code": code, "message": message, "details": details},
        "meta": None,
    }
    return JSONResponse(body, status_code=status_code, headers=dict(headers or {}))
