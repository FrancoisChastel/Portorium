"""Errors the API reports to clients.

Each carries a stable ``code`` and a message written for the client. Nothing
from an underlying exception is ever copied into them.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


class ApiError(Exception):
    status_code = 500
    code = "internal_error"

    def __init__(
        self,
        message: str,
        *,
        details: Any = None,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.details = details
        self.headers = dict(headers or {})

    def log_fields(self) -> dict[str, Any]:
        """What the access log records about this refusal beyond its code: never a token, a
        secret or request content."""
        return {}


class InternalError(ApiError):
    """Something the service relies on is broken. The log says what; the client learns nothing."""

    def __init__(self, message: str = "An unexpected error occurred.") -> None:
        super().__init__(message)


class Unauthenticated(ApiError):
    status_code = 401
    code = "unauthenticated"

    def __init__(self, message: str = "A valid bearer token is required.") -> None:
        super().__init__(message, headers={"WWW-Authenticate": "Bearer"})


class Forbidden(ApiError):
    status_code = 403
    code = "forbidden"

    def __init__(self, message: str = "You do not have permission to do this.") -> None:
        super().__init__(message)


class SeparationOfDuties(ApiError):
    status_code = 403
    code = "separation_of_duties"


class RoleConflict(ApiError):
    """The token's roles may not be held together, so it is refused on every route until an
    operator splits them between accounts. ``details`` names the roles and permissions, and the
    access log records them with the subject the token verified as."""

    status_code = 403
    code = "role_conflict"

    def __init__(
        self,
        message: str,
        *,
        subject: str,
        roles: list[str],
        permissions: list[str],
        delegated_plugin: str | None,
    ) -> None:
        super().__init__(message, details={"roles": roles, "permissions": permissions})
        self.subject = subject
        self._logged: dict[str, Any] = {
            "roles": roles,
            "permissions": permissions,
            "delegated_plugin": delegated_plugin,
        }

    def log_fields(self) -> dict[str, Any]:
        return dict(self._logged)


class NotFound(ApiError):
    status_code = 404
    code = "not_found"


class Conflict(ApiError):
    status_code = 409
    code = "conflict"


class DeclarationConflict(Conflict):
    code = "declaration_conflict"


class VersionOutOfOrder(Conflict):
    """A higher version of the declaration is already decided: versions are decided in order, so
    that what a version stands on never changes after it is decided (ADR 0015)."""

    code = "version_out_of_order"


class NoActivePolicy(Conflict):
    code = "no_active_policy"


class StoredDecisionUnreadable(Conflict):
    """The decision stored for a declaration version no longer reads back through the model.

    Like a missing policy, it is a state of the deployment that an operator has to resolve.
    """

    code = "stored_decision_unreadable"


class PayloadTooLarge(ApiError):
    status_code = 413
    code = "payload_too_large"


class InvalidRequest(ApiError):
    status_code = 422
    code = "invalid_request"


class NoActiveTaxonomy(Conflict):
    code = "no_active_taxonomy"


class NoActiveSettings(Conflict):
    code = "no_active_settings"


class NotOwner(ApiError):
    """Only the officer who owns an inspection writes to it; another may take it over."""

    status_code = 403
    code = "not_owner"


class OutsideOffice(ApiError):
    """The caller's token is scoped to another office than the declaration's."""

    status_code = 403
    code = "outside_office"


class InspectionExists(Conflict):
    code = "inspection_exists"


class InspectionChanged(Conflict):
    """The inspection has events the client has not seen: it must reload before writing."""

    code = "inspection_changed"


class InspectionNotOpen(Conflict):
    code = "inspection_not_open"


class CorrectionExists(Conflict):
    """The place is already corrected; the officer removes that correction to record another."""

    code = "correction_exists"


class InspectionUnreadable(Conflict):
    """An inspection's stored events do not verify or do not fold, so it cannot be shown or
    written. Like an unreadable decision, it is for an operator to examine."""

    code = "inspection_unreadable"


class NothingWaiting(NotFound):
    code = "nothing_waiting"


class TextToFindingUnavailable(Conflict):
    """No enabled plugin serves text to finding, so no suggestion can be asked for."""

    code = "text_to_finding_unavailable"


class TextToFindingAmbiguous(Conflict):
    """More than one enabled plugin serves text to finding; none is called until one is left."""

    code = "text_to_finding_ambiguous"


class TooManySuggestions(ApiError):
    """The officer asked for more suggestions this minute than the deployment allows."""

    status_code = 429
    code = "too_many_suggestions"

    def __init__(self, retry_after: float) -> None:
        super().__init__(
            "You have asked for too many suggestions this minute. Try again shortly.",
            headers={"Retry-After": str(max(1, int(retry_after + 0.999)))},
        )


class InspectionBlocked(Conflict):
    """The draft still has problems that stand in the way of signing; ``details`` lists them."""

    code = "inspection_blocked"


class ReportExists(Conflict):
    """The declaration's inspection is signed: a correction is a revision of its report."""

    code = "report_exists"


class ReportSuperseded(Conflict):
    """Only the latest revision of a declaration's report can be revised."""

    code = "report_superseded"


class ReportUnreadable(Conflict):
    """A signed report's frozen inputs no longer give the report that was signed. Like an
    unreadable inspection, it is for an operator to examine; verification says what differs."""

    code = "report_unreadable"
