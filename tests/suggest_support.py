"""A fake text-to-finding plugin, and helpers for the API tests of suggestions (P9).

``FakeSuggester`` plays the plugin the way the real one behaves at its door: it refuses a request
whose token is not a service token of the core for it (``401``), and otherwise answers what the
test gives it. It keeps every request, with the token's claims, for the test to check.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
import jwt
from fastapi.testclient import TestClient

from tests.conftest import FakePluginHosts
from tests.inspections_support import OFFICER
from tests.support import PUBLIC_URL, enabled_plugin

HOST = "text-to-finding.test"
SUGGESTER: dict[str, Any] = {
    "id": "text-to-finding",
    "name": "Text to finding",
    "version": "0.1.0",
    "kind": "assistant",
    "signals": [],
    "base_url": f"http://{HOST}",
    "capabilities": ["text_to_findings"],
    "timeout_ms": 1000,
}
TEXT = "Line 1 looks too cheap: invoice says 10000, we found 15000."
CANDIDATE: dict[str, Any] = {
    "type": "VAL.001",
    "confidence": 0.87,
    "matched_terms": ["too cheap"],
    "prefill": {"found_value": 15000, "comment": TEXT},
    "line_no": 1,
}
ANSWER: dict[str, Any] = {
    "contract_version": "1",
    "source": "heuristic",
    "model_version": "heuristic-2",
    "fallback_reason": "no_model_configured",
    "candidates": [CANDIDATE],
}


@dataclass
class Seen:
    claims: dict[str, Any]
    path: str
    body: dict[str, Any]
    headers: httpx.Headers


@dataclass
class FakeSuggester:
    public_key: Any
    answer: Callable[[dict[str, Any]], httpx.Response] = field(
        default=lambda body: httpx.Response(200, json=ANSWER)
    )
    seen: list[Seen] = field(default_factory=list)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        token = request.headers.get("Authorization", "").removeprefix("Bearer ")
        try:
            claims = jwt.decode(
                token,
                self.public_key,
                algorithms=["RS256"],
                audience=SUGGESTER["id"],
                issuer=PUBLIC_URL,
            )
        except jwt.InvalidTokenError:
            return httpx.Response(401, json={"error": {"code": "unauthenticated"}})
        if claims.get("sub") != "portorium-core":
            return httpx.Response(401, json={"error": {"code": "unauthenticated"}})
        body = json.loads(request.content)
        self.seen.append(Seen(claims, request.url.path, body, request.headers))
        return self.answer(body)


def suggester(client: TestClient, hosts: FakePluginHosts, **manifest: Any) -> FakeSuggester:
    """The text-to-finding plugin, registered, enabled and answering at ``HOST``."""
    enabled_plugin(client, **(SUGGESTER | manifest))
    jwk = client.get("/.well-known/jwks.json").json()["keys"][0]
    fake = FakeSuggester(jwt.PyJWK.from_dict(jwk).key)
    hosts.handlers[HOST] = fake
    return fake


def ask(
    client: TestClient,
    inspection: dict[str, Any],
    text: str = TEXT,
    headers: dict[str, str] = OFFICER,
    **body: Any,
) -> Any:
    """``POST .../suggest`` as a client that last saw ``inspection``."""
    payload = {"expected_sequence": inspection["sequence"], "text": text, "locale": "en"} | body
    return client.post(f"/v1/inspections/{inspection['id']}/suggest", json=payload, headers=headers)


def events(client: TestClient, inspection: dict[str, Any]) -> list[dict[str, Any]]:
    response = client.get(f"/v1/inspections/{inspection['id']}/events", headers=OFFICER)
    assert response.status_code == 200, response.text
    found: list[dict[str, Any]] = response.json()["data"]
    return found
