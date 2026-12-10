"""Development sign-in: a token for known roles, without an identity provider.

The console's development sign-in page uses it. The router is mounted only when
development sign-in is configured in a development environment (see ``main``),
so in any other configuration the route does not exist. Production settings
already refuse development sign-in. Roles that may not be held together
(ADR 0014) get no token, as with ``portorium dev-token``.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Annotated, Literal

import jwt
from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from portorium.auth.principal import Principal
from portorium.auth.tokens import issue_dev_token, refuse_conflicting_roles
from portorium.context import ContextDep
from portorium.envelope import Envelope

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/dev", tags=["development"])

DEV_SIGN_IN_TTL_SECONDS = 8 * 3600
"""A working day, so a review session does not expire halfway through."""

RoleName = Literal[
    "integrator", "verifier", "rule_author", "rule_approver", "risk_admin", "auditor"
]
"""The roles of ``ROLE_PERMISSIONS``; a test keeps the two lists equal."""

Subject = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._@-]{0,127}$")]


class DevSignIn(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    subject: Subject
    roles: list[RoleName] = Field(min_length=1, max_length=6)

    @field_validator("roles")
    @classmethod
    def _each_role_once(cls, roles: list[RoleName]) -> list[RoleName]:
        if len(set(roles)) != len(roles):
            raise ValueError("a role is listed twice")
        return roles


class DevSignInOut(BaseModel):
    token: str
    expires_at: datetime


@router.post("/sign-in")
def sign_in(body: DevSignIn, context: ContextDep) -> Envelope[DevSignInOut]:
    """Sign a development token for ``subject`` with ``roles``. Development only.

    Roles that may not be held together are refused with ``403 role_conflict``, the refusal the
    API would give the token on every route."""
    refuse_conflicting_roles(Principal(body.subject, frozenset(body.roles)))
    token = issue_dev_token(context.settings, body.subject, body.roles, DEV_SIGN_IN_TTL_SECONDS)
    expiry = jwt.decode(token, options={"verify_signature": False})["exp"]
    logger.info("dev_sign_in", extra={"subject": body.subject, "roles": body.roles})
    return Envelope(data=DevSignInOut(token=token, expires_at=datetime.fromtimestamp(expiry, UTC)))
