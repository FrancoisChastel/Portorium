from __future__ import annotations

from dataclasses import dataclass

from portorium.auth.permissions import DELEGATED_PERMISSIONS, Permission, permissions_for


@dataclass(frozen=True, slots=True)
class Principal:
    """Who is calling. ``subject`` is the identity that separation of duties compares."""

    subject: str
    roles: frozenset[str]
    delegated_plugin: str | None = None
    """Set when the caller is a plugin acting with a token the user delegated to it."""
    office: str | None = None
    """The customs office the caller works at, from the token's office claim. When set, the
    caller may open, take over and write only inspections of declarations lodged there; when
    absent, there is no office restriction."""

    def has(self, permission: Permission) -> bool:
        granted = permissions_for(self.roles)
        if self.delegated_plugin is not None:
            granted &= DELEGATED_PERMISSIONS
        return permission in granted
