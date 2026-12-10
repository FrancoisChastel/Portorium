"""Imports every feature's tables so ``Base.metadata`` is complete.

Migrations and ``create_all`` need the whole schema, whichever features the
calling code happens to import.
"""

from __future__ import annotations

from portorium.audit import orm as audit_orm
from portorium.configuration import orm as configuration_orm
from portorium.db import Base
from portorium.decisions import orm as decisions_orm
from portorium.decisions import policy_orm
from portorium.index import orm as index_orm
from portorium.inspections import orm as inspections_orm
from portorium.outcomes import taxonomy_orm
from portorium.plugins import orm as plugins_orm
from portorium.reports import orm as reports_orm
from portorium.rules import orm as rules_orm

__all__ = [
    "Base",
    "audit_orm",
    "configuration_orm",
    "decisions_orm",
    "index_orm",
    "inspections_orm",
    "plugins_orm",
    "policy_orm",
    "reports_orm",
    "rules_orm",
    "taxonomy_orm",
]
