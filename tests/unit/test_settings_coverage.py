"""Settings are approved independently of the policy, so the gaps between them are warnings."""

from __future__ import annotations

from typing import Any

from portorium.configuration.coverage import CoverageWarning, coverage_warnings, document_warnings
from tests.factories import item, policy, settings, settings_payload, wording


def _found(warnings: list[CoverageWarning]) -> list[tuple[str, str, str]]:
    return [(warning.problem, warning.kind, warning.code) for warning in warnings]


def test_settings_that_cover_the_policy_exactly_have_no_warnings() -> None:
    assert coverage_warnings(settings(), policy()) == []


def test_channel_of_the_policy_without_a_label_is_a_warning() -> None:
    wider = policy(channels=["green", "yellow", "orange", "red"])

    (warning,) = coverage_warnings(settings(), wider)

    assert warning == CoverageWarning(
        problem="no_label",
        kind="channel",
        code="yellow",
        message="The policy's channel 'yellow' has no label.",
    )


def test_label_for_a_channel_the_policy_does_not_define_is_a_warning() -> None:
    narrower = policy(
        channels=["green", "red"],
        signal_thresholds=[],
        random={"default_rate": 0.0, "channel": "red", "control_type": "documentary"},
    )

    (warning,) = coverage_warnings(settings(), narrower)

    assert warning == CoverageWarning(
        problem="label_not_in_policy",
        kind="channel",
        code="orange",
        message="The label for channel 'orange' is not used: the policy does not define it.",
    )


def test_control_type_of_the_policy_without_a_label_or_configuration_is_two_warnings() -> None:
    wider = policy(control_types=["none", "documentary", "scanner", "physical", "laboratory"])

    warnings = coverage_warnings(settings(), wider)

    assert _found(warnings) == [
        ("no_label", "control_type", "laboratory"),
        ("no_configuration", "control_type", "laboratory"),
    ]
    assert warnings[1].message == (
        "The policy's control type 'laboratory' has no sections and no checklist."
    )


def test_label_and_configuration_for_a_control_type_the_policy_does_not_define() -> None:
    payload = settings_payload()
    payload["labels"]["control_types"]["x_ray"] = wording(("X-ray", "Rayons X"), ("A", "B"))
    payload["control_types"]["x_ray"] = {
        "sections": ["scanner_result"],
        "checklist": [item("image", "Read the image", "Lisez l'image")],
    }

    warnings = coverage_warnings(settings(**payload), policy())

    assert _found(warnings) == [
        ("label_not_in_policy", "control_type", "x_ray"),
        ("configuration_not_in_policy", "control_type", "x_ray"),
    ]
    assert warnings[1].message == (
        "The configuration of control type 'x_ray' is not used: the policy does not define it."
    )


def test_a_labelled_control_type_may_still_lack_its_configuration() -> None:
    payload = settings_payload()
    del payload["control_types"]["scanner"]

    assert _found(coverage_warnings(settings(**payload), policy())) == [
        ("no_configuration", "control_type", "scanner")
    ]


def test_warnings_come_channels_first_then_in_the_policy_and_the_settings_order() -> None:
    labels: dict[str, Any] = {
        "channels": {"blue": wording(("Blue", "Bleu"), ("A", "B"))},
        "control_types": {"x_ray": wording(("X-ray", "Rayons X"), ("A", "B"))},
    }
    sparse = settings(labels=labels, control_types={"x_ray": {}, "none": {}})

    warnings = coverage_warnings(sparse, policy())

    assert _found(warnings) == [
        ("no_label", "channel", "green"),
        ("no_label", "channel", "orange"),
        ("no_label", "channel", "red"),
        ("label_not_in_policy", "channel", "blue"),
        ("no_label", "control_type", "none"),
        ("no_label", "control_type", "documentary"),
        ("no_label", "control_type", "scanner"),
        ("no_label", "control_type", "physical"),
        ("label_not_in_policy", "control_type", "x_ray"),
        ("no_configuration", "control_type", "documentary"),
        ("no_configuration", "control_type", "scanner"),
        ("no_configuration", "control_type", "physical"),
        ("configuration_not_in_policy", "control_type", "x_ray"),
    ]


# --- without a policy ------------------------------------------------------------------


def test_settings_that_label_and_configure_the_same_control_types_have_no_warnings() -> None:
    assert document_warnings(settings()) == []


def test_without_a_policy_control_types_labelled_but_not_configured_are_warnings() -> None:
    payload = settings_payload()
    del payload["control_types"]["scanner"]
    payload["control_types"]["x_ray"] = {}

    warnings = document_warnings(settings(**payload))

    assert warnings == [
        CoverageWarning(
            problem="no_configuration",
            kind="control_type",
            code="scanner",
            message="The control type 'scanner' is labelled but has no sections and no checklist.",
        ),
        CoverageWarning(
            problem="no_label",
            kind="control_type",
            code="x_ray",
            message="The control type 'x_ray' is configured but has no label.",
        ),
    ]


def test_without_a_policy_channels_raise_no_warning() -> None:
    labels: dict[str, Any] = {
        "channels": {},
        "control_types": settings_payload()["labels"]["control_types"],
    }

    assert document_warnings(settings(labels=labels)) == []
