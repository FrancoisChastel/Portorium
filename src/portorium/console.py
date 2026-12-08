"""Serve the built web console under ``/console/``, from the API's own origin.

The console is a single-page application. A path below ``/console/`` that is not
a file of the build is answered with ``index.html``, so the console's own router
shows the page. A path whose last segment looks like a file name (it contains a
dot) is a missing file instead, and gets a 404 rather than HTML.

Every answer carries a strict content security policy: scripts, styles and fonts
from this origin only, and no inline script (ADR 0010).
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath

from fastapi import APIRouter
from fastapi.responses import FileResponse, RedirectResponse, Response
from pydantic import BaseModel

from portorium.context import ContextDep
from portorium.envelope import Envelope, error_response

PREFIX = "/console"
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; font-src 'self'; "
        "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; "
        "object-src 'none'; form-action 'self'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}
_IMMUTABLE = "public, max-age=31536000, immutable"
"""Files under ``assets/`` carry a content hash in their name, so they never change."""
_REVALIDATE = "no-cache"
_METHODS = ["GET", "HEAD"]
"""HEAD too, for link checkers and proxies."""


config_router = APIRouter(prefix="/v1/console", tags=["console"])


class ConsoleConfigOut(BaseModel):
    dev_sign_in: bool
    """Whether ``POST /v1/dev/sign-in`` is offered, so the sign-in page knows what to show."""


@config_router.get("/config")
def console_config(context: ContextDep) -> Envelope[ConsoleConfigOut]:
    """What the console needs before anyone signs in. Public: it names no secret."""
    return Envelope(data=ConsoleConfigOut(dev_sign_in=context.settings.offers_dev_sign_in))


def console_router(directory: Path) -> APIRouter:
    """The routes that serve the build in ``directory``, outside the API description."""
    root = directory.resolve()
    router = APIRouter(include_in_schema=False)

    @router.api_route(PREFIX, methods=_METHODS)
    def console_root() -> RedirectResponse:
        return RedirectResponse(f"{PREFIX}/", headers=SECURITY_HEADERS)

    @router.api_route(PREFIX + "/{path:path}", methods=_METHODS)
    def console_file(path: str) -> Response:
        return _serve(root, path)

    return router


def _serve(root: Path, path: str) -> Response:
    found = _file_in(root, path)
    if found is not None:
        return _file(root, found)
    if "." in PurePosixPath(path).name:
        return error_response(404, "not_found", "No such resource.", headers=SECURITY_HEADERS)
    return _file(root, root / "index.html")


def _file_in(root: Path, path: str) -> Path | None:
    """The file at ``path`` if it is inside ``root``, whatever ``..`` or links it uses.

    A name the file system cannot even look up (too long, a NUL byte) is no file at all.
    """
    try:
        candidate = (root / path).resolve()
        inside = candidate.is_relative_to(root) and candidate.is_file()
    except (OSError, ValueError):
        return None
    return candidate if inside else None


def _file(root: Path, file: Path) -> FileResponse:
    in_assets = file.relative_to(root).parts[0] == "assets"
    cache = _IMMUTABLE if in_assets else _REVALIDATE
    return FileResponse(file, headers={**SECURITY_HEADERS, "Cache-Control": cache})
