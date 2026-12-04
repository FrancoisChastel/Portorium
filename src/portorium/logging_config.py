"""Structured logging: one JSON object per line.

Exceptions are logged by type and code location only. Their messages are
left out on purpose: they can quote request content, SQL parameters or
credentials, and logs are read by more people than the database is.
"""

from __future__ import annotations

import json
import logging
import traceback
from contextvars import ContextVar
from datetime import UTC, datetime
from types import TracebackType
from typing import Any

request_id_var: ContextVar[str | None] = ContextVar("portorium_request_id", default=None)
"""The id of the request being handled, for log lines written anywhere below it."""

_OMITTED = frozenset(logging.makeLogRecord({}).__dict__) | {"message", "asctime", "color_message"}
"""Standard record attributes, plus the ANSI-coloured duplicate uvicorn attaches to its messages."""


def traceback_frames(tb: TracebackType | None) -> list[str]:
    """Where an exception travelled: file, line and function, never values or messages."""
    return [
        f"{frame.filename}:{frame.lineno} in {frame.name}" for frame in traceback.extract_tb(tb)
    ]


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        request_id = request_id_var.get()
        if request_id is not None:
            line["request_id"] = request_id
        line.update({key: value for key, value in record.__dict__.items() if key not in _OMITTED})
        if record.exc_info and record.exc_info[0] is not None:
            line["exc_type"] = record.exc_info[0].__name__
            line["traceback"] = traceback_frames(record.exc_info[2])
        return json.dumps(line, default=str)


def configure_logging(level: int = logging.INFO) -> None:
    """Send every log record to stderr as JSON. Safe to call more than once."""
    root = logging.getLogger()
    root.setLevel(level)
    if any(isinstance(handler.formatter, JsonFormatter) for handler in root.handlers):
        return
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root.addHandler(handler)
