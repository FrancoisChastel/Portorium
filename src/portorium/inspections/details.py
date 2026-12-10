"""Check the inspection details an officer writes against what the inspection was opened on.

The control performed must be a control type of the policy in force when the inspection opened,
and its scope one of that control type's physical scopes in the settings then in force. Documents
checked are positions in the declaration's ``documents``. The declarant's acknowledgement is
recorded only when the declarant was present. An intelligence signal is about one of the
intelligence categories of the settings in force; without any, none is recorded.

Pure: values in, values out.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING

from portorium.errors import InvalidRequest
from portorium.inspections.checks import scopes_of
from portorium.inspections.events import DetailsUpdated
from portorium.inspections.state import Details, InspectionState

if TYPE_CHECKING:
    from portorium.inspections.commands import Context, UpdateDetails


def _problems(merged: Details, given: set[str], context: Context) -> Iterator[str]:
    """What is wrong with the details given, read with those already recorded. A scope that a
    later change of the control performed no longer fits is reported by ``checks`` instead."""
    control = merged.control_performed
    if "control_performed" in given and control not in (None, *context.policy.control_types):
        yield f"'{control}' is not a control type of the policy."
    scope = merged.scope
    if "scope" in given and scope is not None and scope not in scopes_of(context.settings, control):
        yield f"'{scope}' is not a scope of the control performed."
    documents = len(context.snapshot.documents)
    if any(index >= documents for index in merged.documents_checked):
        yield f"The declaration lists {documents} document(s), counted from 0."
    if len(set(merged.documents_checked)) != len(merged.documents_checked):
        yield "A document is checked once."
    if merged.declarant_acknowledged is not None and merged.declarant_present is not True:
        yield "An acknowledgement is recorded only when the declarant was present."
    signal = merged.intelligence
    categories = {item.id for item in context.settings.intelligence_categories}
    if "intelligence" in given and signal is not None and signal.category not in categories:
        yield f"'{signal.category}' is not an intelligence category of the settings."


def updated(state: InspectionState, command: UpdateDetails, context: Context) -> DetailsUpdated:
    given = command.model_fields_set - {"kind"}
    if not given:
        raise InvalidRequest("Give at least one detail to change.")
    changes = Details.model_validate({name: getattr(command, name) for name in given})
    merged = state.details.model_copy(update={name: getattr(changes, name) for name in given})
    problems = list(_problems(merged, given, context))
    if problems:
        raise InvalidRequest(
            "; ".join(problems), details=[{"path": "event", "message": p} for p in problems]
        )
    return DetailsUpdated(changes=changes)
