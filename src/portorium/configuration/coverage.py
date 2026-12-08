"""Where the settings and the decision policy do not cover each other.

Settings are approved independently of the policy, so a policy may define a
channel or a control type that the settings do not label or configure yet, and
the settings may describe codes the policy no longer defines. Neither is an
error: the console shows the code where a label is missing, and the settings
screen points out the gap. With no policy to compare with, ``document_warnings``
points out what the settings alone show: control types labelled but not
configured, or configured but not labelled. Pure: values in, values out.
"""

from __future__ import annotations

from collections.abc import Collection, Iterator, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict

from portorium.configuration.document import SettingsDocument
from portorium.decisions.policy import PolicyDocument

Problem = Literal[
    "no_label", "label_not_in_policy", "no_configuration", "configuration_not_in_policy"
]
Kind = Literal["channel", "control_type"]


class CoverageWarning(BaseModel):
    model_config = ConfigDict(frozen=True)

    problem: Problem
    kind: Kind
    code: str
    """The channel or control-type code."""
    message: str


_NAMES: dict[Kind, str] = {"channel": "channel", "control_type": "control type"}


def coverage_warnings(settings: SettingsDocument, policy: PolicyDocument) -> list[CoverageWarning]:
    """Channels first, then control types; missing codes in the policy's order, then
    extra ones in the settings' order."""
    labels = settings.labels
    return [
        *_labels("channel", policy.channels, labels.channels),
        *_labels("control_type", policy.control_types, labels.control_types),
        *_configurations(policy.control_types, settings.control_types),
    ]


def document_warnings(settings: SettingsDocument) -> list[CoverageWarning]:
    """Control types labelled but not configured, in the labels' order, then configured but
    not labelled, in the configuration's order."""
    labelled, configured = settings.labels.control_types, settings.control_types
    unconfigured = [
        CoverageWarning(
            problem="no_configuration",
            kind="control_type",
            code=code,
            message=f"The control type '{code}' is labelled but has no sections and no checklist.",
        )
        for code in labelled
        if code not in configured
    ]
    unlabelled = [
        CoverageWarning(
            problem="no_label",
            kind="control_type",
            code=code,
            message=f"The control type '{code}' is configured but has no label.",
        )
        for code in configured
        if code not in labelled
    ]
    return unconfigured + unlabelled


def _labels(
    kind: Kind, defined: Sequence[str], labelled: Collection[str]
) -> Iterator[CoverageWarning]:
    name = _NAMES[kind]
    for code in defined:
        if code not in labelled:
            message = f"The policy's {name} '{code}' has no label."
            yield CoverageWarning(problem="no_label", kind=kind, code=code, message=message)
    for code in labelled:
        if code not in defined:
            message = f"The label for {name} '{code}' is not used: the policy does not define it."
            yield CoverageWarning(
                problem="label_not_in_policy", kind=kind, code=code, message=message
            )


def _configurations(
    defined: Sequence[str], configured: Collection[str]
) -> Iterator[CoverageWarning]:
    for code in defined:
        if code not in configured:
            message = f"The policy's control type '{code}' has no sections and no checklist."
            yield CoverageWarning(
                problem="no_configuration", kind="control_type", code=code, message=message
            )
    for code in configured:
        if code not in defined:
            message = (
                f"The configuration of control type '{code}' is not used: "
                "the policy does not define it."
            )
            yield CoverageWarning(
                problem="configuration_not_in_policy",
                kind="control_type",
                code=code,
                message=message,
            )
