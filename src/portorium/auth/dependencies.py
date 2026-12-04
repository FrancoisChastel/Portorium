"""FastAPI dependencies that authenticate the caller and enforce a permission."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from portorium.auth.permissions import Permission
from portorium.auth.principal import Principal
from portorium.auth.tokens import TokenVerifier
from portorium.db import SessionDep
from portorium.errors import Forbidden, Unauthenticated
from portorium.plugins.orm import Plugin
from portorium.plugins.service import is_enabled_assistant

_BEARER = "bearer"


def _bearer_token(request: Request) -> str:
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != _BEARER or not token.strip():
        raise Unauthenticated()
    return token.strip()


def _accepts_delegated_tokens(session: Session, plugin_id: str) -> bool:
    return is_enabled_assistant(session.get(Plugin, plugin_id))


def current_principal(request: Request, session: SessionDep) -> Principal:
    verifier: TokenVerifier = request.app.state.token_verifier
    token = _bearer_token(request)
    principal = verifier.authenticate(
        token, lambda plugin_id: _accepts_delegated_tokens(session, plugin_id)
    )
    # Kept for the access log: a refusal names who was refused.
    request.state.subject = principal.subject
    return principal


def require(permission: Permission) -> Callable[[Principal], Principal]:
    """Dependency for a route: the authenticated caller, who must hold ``permission``."""

    def dependency(
        principal: Annotated[Principal, Depends(current_principal)],
    ) -> Principal:
        if not principal.has(permission):
            raise Forbidden()
        return principal

    return dependency
