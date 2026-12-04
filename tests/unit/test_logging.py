from __future__ import annotations

import io
import json
import logging
from typing import Any

from portorium.logging_config import JsonFormatter, configure_logging, request_id_var


def _format(record_factory: Any) -> dict[str, Any]:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("portorium.test.logging")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    try:
        record_factory(logger)
    finally:
        logger.removeHandler(handler)
    line: dict[str, Any] = json.loads(stream.getvalue())
    return line


def test_record_is_one_json_object_with_level_logger_message_and_extras() -> None:
    line = _format(lambda logger: logger.info("request", extra={"status": 201, "path": "/x"}))

    assert (line["level"], line["logger"], line["message"]) == (
        "INFO",
        "portorium.test.logging",
        "request",
    )
    assert (line["status"], line["path"]) == (201, "/x")
    assert line["ts"].endswith("+00:00")
    assert "request_id" not in line


def test_request_id_of_the_current_request_is_added() -> None:
    token = request_id_var.set("req-42")
    try:
        line = _format(lambda logger: logger.warning("something"))
    finally:
        request_id_var.reset(token)

    assert line["request_id"] == "req-42"


def test_exception_is_logged_by_type_and_location_without_its_message() -> None:
    def fail(logger: logging.Logger) -> None:
        try:
            raise RuntimeError("password=hunter2")
        except RuntimeError:
            logger.exception("failed")

    line = _format(fail)

    assert line["exc_type"] == "RuntimeError"
    assert "test_logging.py" in "".join(line["traceback"])
    assert "hunter2" not in json.dumps(line)


def test_values_that_are_not_json_are_rendered_as_text() -> None:
    line = _format(lambda logger: logger.info("x", extra={"thing": {1, 2} - {2}}))

    assert line["thing"] == "{1}"


def test_configuring_twice_installs_a_single_json_handler() -> None:
    root = logging.getLogger()
    before = list(root.handlers)

    configure_logging()
    configure_logging()

    added = [handler for handler in root.handlers if handler not in before]
    assert len(added) == 1
    assert isinstance(added[0].formatter, JsonFormatter)
    assert root.level == logging.INFO
