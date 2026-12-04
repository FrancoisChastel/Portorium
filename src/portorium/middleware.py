"""Request-level concerns that apply to every route: identity of the request,
the last line of defence against unhandled errors, and the body size limit."""

from __future__ import annotations

import logging
import time
import uuid

from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from portorium.envelope import error_response
from portorium.error_handlers import INTERNAL_ERROR
from portorium.logging_config import request_id_var, traceback_frames

logger = logging.getLogger(__name__)

REQUEST_ID_HEADER = "X-Request-ID"
_PAYLOAD_TOO_LARGE = 413


class RequestContextMiddleware:
    """Give each request an id, log it, and turn any unhandled error into a bare 500.

    The id is generated here and never taken from the client, so log lines
    cannot be forged or collided from outside.
    """

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        request_id = str(uuid.uuid4())
        scope.setdefault("state", {})["request_id"] = request_id
        context_token = request_id_var.set(request_id)
        started = time.perf_counter()
        status = 500
        response_started = False

        async def send_with_request_id(message: Message) -> None:
            nonlocal status, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status = message["status"]
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            await send(message)

        try:
            await self._app(scope, receive, send_with_request_id)
        except Exception as error:
            logger.error(
                "unhandled_error",
                extra={
                    "error_type": type(error).__name__,
                    "frames": traceback_frames(error.__traceback__),
                    "request_id": request_id,
                },
            )
            if response_started:
                raise
            response = error_response(500, *INTERNAL_ERROR)
            await response(scope, receive, send_with_request_id)
        finally:
            logger.info(
                "request",
                extra={
                    "method": scope["method"],
                    "path": scope["path"],
                    "status": status,
                    "duration_ms": int((time.perf_counter() - started) * 1000),
                    "request_id": request_id,
                },
            )
            request_id_var.reset(context_token)


class BodySizeLimitMiddleware:
    """Refuse request bodies larger than ``max_bytes``.

    A declared ``Content-Length`` is refused up front. A body sent without
    one is counted as it arrives, so the limit cannot be sidestepped by
    streaming.
    """

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self._app = app
        self._max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        declared = Headers(scope=scope).get("content-length", "")
        if declared.isdigit() and int(declared) > self._max_bytes:
            response = error_response(
                _PAYLOAD_TOO_LARGE, "payload_too_large", "The request body is too large."
            )
            await response(scope, receive, send)
            return
        received = 0

        async def counting_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self._max_bytes:
                    # An HTTPException is the one error the framework lets through
                    # untouched while it is reading a body.
                    raise HTTPException(status_code=_PAYLOAD_TOO_LARGE)
            return message

        await self._app(scope, counting_receive, send)
