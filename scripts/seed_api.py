"""The API, called in this process as the development people, for the development seed.

Every write the seed makes goes through the API's routes: authentication with a development
token from ``POST /v1/dev/sign-in``, validation, permissions, separation of duties and the audit
log apply exactly as for a person using the console. No server runs and no port is opened.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from functools import partial
from types import MappingProxyType
from typing import Any

import httpx
from anyio.from_thread import BlockingPortal, start_blocking_portal
from fastapi import FastAPI

PEOPLE: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "admin-a": ("risk_admin",),
        "admin-b": ("risk_admin",),
        "author-c": ("rule_author",),
        "approver-d": ("rule_approver",),
        "auditor-e": ("auditor",),
        "officer-m": ("verifier",),
        "officer-n": ("verifier",),
        "connector-1": ("integrator",),
    }
)
"""The development people and the roles each signs in with: one role each, so none holds roles
that may not be held together (ADR 0014). The console's sign-in page offers the people among them
(``console/src/features/people.ts``); ``connector-1`` is the declaration system's connector."""

_BASE_URL = "http://seed.invalid"


class SeedFailed(Exception):
    """The API refused a request of the seed; the message says which and why."""


class Api:
    """Calls the API as one of ``PEOPLE``, and returns the ``data`` of each answer."""

    def __init__(self, portal: BlockingPortal, client: httpx.AsyncClient) -> None:
        self._portal = portal
        self._client = client
        self._tokens: dict[str, str] = {}

    def get(self, subject: str, path: str, **params: Any) -> Any:
        return self._call(subject, "GET", path, params=params or None)

    def post(self, subject: str, path: str, body: Any = None) -> Any:
        return self._call(subject, "POST", path, body=body)

    def _call(self, subject: str, method: str, path: str, **options: Any) -> Any:
        headers = {"Authorization": f"Bearer {self._token(subject)}"}
        return self._send(method, path, headers=headers, **options)

    def _token(self, subject: str) -> str:
        if subject not in self._tokens:
            body = {"subject": subject, "roles": list(PEOPLE[subject])}
            signed_in = self._send("POST", "/v1/dev/sign-in", body=body)
            self._tokens[subject] = signed_in["token"]
        return self._tokens[subject]

    def _send(
        self,
        method: str,
        path: str,
        *,
        body: Any = None,
        headers: Mapping[str, str] | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> Any:
        request = partial(
            self._client.request, method, path, json=body, headers=headers, params=params
        )
        response = self._portal.call(request)
        envelope = response.json()
        if response.is_error or envelope.get("error") is not None:
            error = envelope.get("error") or {}
            raise SeedFailed(
                f"{method} {path}: {response.status_code} {error.get('code')}: "
                f"{error.get('message')} {error.get('details') or ''}".rstrip()
            )
        return envelope["data"]


@contextmanager
def in_process(app: FastAPI) -> Iterator[Api]:
    """An ``Api`` on ``app``, called in this process."""
    transport = httpx.ASGITransport(app=app)
    with start_blocking_portal() as portal:
        client = httpx.AsyncClient(transport=transport, base_url=_BASE_URL)
        try:
            yield Api(portal, client)
        finally:
            portal.call(client.aclose)
