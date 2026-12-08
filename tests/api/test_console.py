from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from httpx import Headers
from pydantic import ValidationError

from portorium.main import create_app
from portorium.settings import describe_errors
from tests.support import error, make_settings

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; font-src 'self'; "
    "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; "
    "object-src 'none'; form-action 'self'"
)
INDEX = "<!doctype html><title>Portorium</title><div id=root></div>"


@pytest.fixture
def console_dir(tmp_path: Path) -> Path:
    """A built console, with a secret beside it that must never be served."""
    build = tmp_path / "dist"
    (build / "assets").mkdir(parents=True)
    (build / "index.html").write_text(INDEX)
    (build / "assets" / "app-3f2a9c.js").write_text("console.log('console')")
    (build / "favicon.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    (tmp_path / "secret.txt").write_text("not for the browser")
    return build


@pytest.fixture
def console(console_dir: Path) -> TestClient:
    return TestClient(create_app(make_settings(console_dir=console_dir)), follow_redirects=False)


def _assert_secured(headers: Headers) -> None:
    assert headers["Content-Security-Policy"] == CSP
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Referrer-Policy"] == "no-referrer"
    assert headers["Permissions-Policy"] == "camera=(), microphone=(), geolocation=()"


def test_console_root_redirects_to_its_trailing_slash(console: TestClient) -> None:
    response = console.get("/console")

    assert response.status_code == 307
    assert response.headers["Location"] == "/console/"


def test_index_is_served_with_the_security_headers(console: TestClient) -> None:
    response = console.get("/console/")

    assert response.status_code == 200
    assert response.text == INDEX
    assert response.headers["Content-Type"].startswith("text/html")
    assert response.headers["Cache-Control"] == "no-cache"
    _assert_secured(response.headers)


def test_built_assets_are_served_and_cached_for_good(console: TestClient) -> None:
    script = console.get("/console/assets/app-3f2a9c.js")
    icon = console.get("/console/favicon.svg")

    assert (script.status_code, script.text) == (200, "console.log('console')")
    assert "javascript" in script.headers["Content-Type"]
    assert script.headers["Cache-Control"] == "public, max-age=31536000, immutable"
    _assert_secured(script.headers)
    assert (icon.status_code, icon.headers["Cache-Control"]) == (200, "no-cache")


def test_head_answers_like_get_without_a_body(console: TestClient) -> None:
    response = console.head("/console/")

    assert (response.status_code, response.content) == (200, b"")
    assert response.headers["Content-Length"] == str(len(INDEX))
    _assert_secured(response.headers)


@pytest.mark.parametrize("path", ["/console/findings", "/console/versions/2", "/console/a/b/"])
def test_unknown_pages_fall_back_to_the_index(console: TestClient, path: str) -> None:
    response = console.get(path)

    assert (response.status_code, response.text) == (200, INDEX)
    _assert_secured(response.headers)


def test_a_missing_file_is_not_answered_with_the_index(console: TestClient) -> None:
    response = console.get("/console/assets/missing-0000.js")

    assert response.status_code == 404
    assert error(response)["code"] == "not_found"
    _assert_secured(response.headers)


@pytest.mark.parametrize(
    "path",
    [
        "/console/%2e%2e/secret.txt",
        "/console/..%2fsecret.txt",
        "/console/assets/%2e%2e/%2e%2e/secret.txt",
        "/console/%00.txt",
    ],
)
def test_nothing_outside_the_console_directory_is_served(console: TestClient, path: str) -> None:
    response = console.get(path)

    assert response.status_code == 404
    assert "not for the browser" not in response.text


@pytest.mark.parametrize("name", ["a" * 300, "a" * 300 + ".js", "b/" + "c" * 5000])
def test_an_overlong_path_is_never_a_server_error(console: TestClient, name: str) -> None:
    response = console.get(f"/console/{name}")

    assert response.status_code in {200, 404}
    _assert_secured(response.headers)
    if name.endswith(".js"):
        assert (response.status_code, error(response)["code"]) == (404, "not_found")


def test_the_console_is_not_part_of_the_api_description(console_dir: Path) -> None:
    app = create_app(make_settings(console_dir=console_dir))

    assert not [path for path in app.openapi()["paths"] if path.startswith("/console")]


def test_without_a_console_directory_nothing_is_served_under_console() -> None:
    client = TestClient(create_app(make_settings()))

    response = client.get("/console/")

    assert (response.status_code, error(response)["code"]) == (404, "not_found")


def test_api_routes_keep_working_beside_the_console(console: TestClient) -> None:
    assert console.get("/health").status_code == 200
    assert console.get("/v1/taxonomies").status_code == 401


@pytest.mark.parametrize("built", [False, True], ids=["missing", "without-index"])
def test_a_console_directory_without_a_build_is_refused(tmp_path: Path, built: bool) -> None:
    directory = tmp_path / "dist"
    if built:
        directory.mkdir()

    with pytest.raises(ValidationError) as raised:
        make_settings(console_dir=directory)

    assert "PORTORIUM_CONSOLE_DIR" in describe_errors(raised.value)
