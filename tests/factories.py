"""Builders for test data. Every argument has a sensible default."""

from __future__ import annotations

from typing import Any

from portorium.configuration.document import SettingsDocument
from portorium.decisions.policy import PolicyDocument
from portorium.declarations.models import Declaration
from portorium.outcomes.taxonomy import TaxonomyDocument
from portorium.rules.expression import parse_expression
from portorium.rules.models import EffectiveRule

SEED = b"portorium-test-seed-0123456789abcdef"
SEED_ID = "test-seed-1"


def line(line_no: int = 1, **overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "line_no": line_no,
        "hs_code": "64039900",
        "description": "Leather footwear",
        "customs_value": "10000",
        "gross_weight_kg": "500",
        "origin_country": "VN",
        "quantity": "1000",
        "unit": "pair",
    }
    return base | overrides


def document(**overrides: Any) -> dict[str, Any]:
    """An invoice attached to the declaration, with a reference to where the file is kept."""
    base: dict[str, Any] = {
        "kind": "invoice",
        "number": "INV-2026-0042",
        "date": "2026-06-10",
        "issuer": "Saigon Shoes Co",
        "reference": "https://files.example/declarations/D-2026-000001/invoice.pdf",
    }
    return base | overrides


def declaration_payload(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "declaration_id": "D-2026-000001",
        "version": 1,
        "office": "NBO",
        "flow": "import",
        "regime_code": "IM4",
        "registered_at": "2026-06-15T09:30:00+00:00",
        "importer": {"id": "IMP-1", "name": "Acme Trading", "registered_on": "2025-12-20"},
        "declarant": {"id": "DCL-1", "name": "Swift Brokers"},
        "exporter": {"name": "Saigon Shoes Co"},
        "currency": "KES",
        "fob_value": "9000",
        "cif_value": "10000",
        "container_ids": ["MSKU1234567"],
        "line_items": [line()],
    }
    return base | overrides


def declaration(**overrides: Any) -> Declaration:
    return Declaration.model_validate(declaration_payload(**overrides))


def comparison(field: str, op: str, value: Any) -> dict[str, Any]:
    return {"type": "comparison", "field": field, "op": op, "value": value}


def rule(
    rule_id: str,
    expression: dict[str, Any],
    channel: str = "orange",
    control_type: str = "documentary",
    mandatory: bool = False,
    version: int = 1,
) -> EffectiveRule:
    return EffectiveRule(
        rule_id=rule_id,
        version=version,
        title=f"Rule {rule_id}",
        expression=parse_expression(expression),
        channel=channel,
        control_type=control_type,
        mandatory=mandatory,
    )


def policy_payload(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "channels": ["green", "orange", "red"],
        "control_types": ["none", "documentary", "scanner", "physical"],
        "signal_thresholds": [
            {
                "signal": "ml-scorer.p_fraud",
                "at_least": 0.7,
                "channel": "red",
                "control_type": "physical",
            },
            {
                "signal": "ml-scorer.p_fraud",
                "at_least": 0.4,
                "channel": "orange",
                "control_type": "documentary",
            },
        ],
        "random": {"default_rate": 0.0, "channel": "orange", "control_type": "documentary"},
    }
    return base | overrides


def policy(**overrides: Any) -> PolicyDocument:
    return PolicyDocument.model_validate(policy_payload(**overrides))


def text(en: str, fr: str) -> dict[str, str]:
    """A localized text in the two languages of the test taxonomy."""
    return {"en": en, "fr": fr}


def finding_field(name: str = "comment", **overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "name": name,
        "type": "text",
        "required": False,
        "label": text("Comment", "Commentaire"),
    }
    return base | overrides


def line_field(required: bool = True) -> dict[str, Any]:
    """The one field that makes a finding type line-level."""
    return finding_field("line_no", type="line", required=required, label=text("Line", "Article"))


def correction(field: str, direction: str = "any", **prefill: str) -> dict[str, Any]:
    return {"field": field, "direction": direction, "prefill": prefill}


def finding_type(code: str = "VAL.001", **overrides: Any) -> dict[str, Any]:
    """An undervaluation on a line, proposed when an officer raises the line's value."""
    base: dict[str, Any] = {
        "code": code,
        "category": code.split(".")[0],
        "label": text("Undervaluation", "Sous-évaluation"),
        "description": text(
            "The declared value is below the value found.",
            "La valeur déclarée est inférieure à la valeur constatée.",
        ),
        "infraction": True,
        "severity": "high",
        "fields": [
            line_field(),
            finding_field(
                "declared_value",
                type="amount",
                required=True,
                label=text("Declared value", "Valeur déclarée"),
            ),
            finding_field(
                "found_value",
                type="amount",
                required=True,
                label=text("Value found", "Valeur constatée"),
                hint=text("The value you established.", "La valeur que vous avez établie."),
            ),
            finding_field(),
        ],
        "conflicts": [],
        "summary": text(
            "Line {line_no}: {declared_value} declared, {found_value} found",
            "Article {line_no} : {declared_value} déclarés, {found_value} constatés",
        ),
        "keywords": {"en": ["undervaluation", "low price"], "fr": ["sous-évaluation"]},
        "correctable_from": [
            correction(
                "line.customs_value",
                "increase",
                line_no="$line_no",
                declared_value="$declared",
                found_value="$found",
            )
        ],
        "wco_ref": {"text": "WTO Valuation Agreement, Article 1", "verified": False},
    }
    return base | overrides


def undeclared_goods(code: str = "QTY.003", **overrides: Any) -> dict[str, Any]:
    """Goods found but not declared, proposed when an officer adds a line."""
    unit = finding_field(
        "unit",
        type="enum",
        required=True,
        label=text("Unit", "Unité"),
        options=[
            {"value": "pcs", "label": text("pieces", "pièces")},
            {"value": "kg", "label": text("kg", "kg")},
        ],
    )
    base = finding_type(
        code,
        label=text("Undeclared goods", "Marchandises non déclarées"),
        description=text("Goods found but not declared.", "Marchandises trouvées non déclarées."),
        fields=[
            line_field(required=False),
            finding_field(
                "quantity", type="number", required=True, label=text("Quantity", "Quantité")
            ),
            unit,
            finding_field(),
        ],
        summary=text("{quantity} {unit} undeclared", "{quantity} {unit} non déclarés"),
        keywords={"en": ["concealment"], "fr": ["dissimulation"]},
        correctable_from=[correction("line.added", line_no="$line_no")],
        wco_ref=None,
    )
    return base | overrides


def category(code: str = "VAL", **overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "code": code,
        "label": text(f"Category {code}", f"Catégorie {code}"),
        "description": text(f"Findings of kind {code}.", f"Constatations de type {code}."),
    }
    return base | overrides


def taxonomy_payload(**overrides: Any) -> dict[str, Any]:
    """Two categories and three types: an undervaluation and an overvaluation that
    conflict with each other, and undeclared goods."""
    overvaluation = finding_type(
        "VAL.002",
        label=text("Overvaluation", "Surévaluation"),
        conflicts=["VAL.001"],
        correctable_from=[
            correction(
                "line.customs_value", "decrease", line_no="$line_no", declared_value="$declared"
            )
        ],
    )
    base: dict[str, Any] = {
        "languages": ["en", "fr"],
        "categories": [category("VAL"), category("QTY")],
        "types": [finding_type(conflicts=["VAL.002"]), overvaluation, undeclared_goods()],
    }
    return base | overrides


def taxonomy(**overrides: Any) -> TaxonomyDocument:
    return TaxonomyDocument.model_validate(taxonomy_payload(**overrides))


def wording(name: tuple[str, str], instruction: tuple[str, str]) -> dict[str, Any]:
    """The label of a channel or control type: its name and its instruction, in English
    and French."""
    return {"name": text(*name), "instruction": text(*instruction)}


def item(item_id: str, en: str, fr: str) -> dict[str, Any]:
    """A checklist item or a physical scope."""
    return {"id": item_id, "label": text(en, fr)}


def settings_payload(**overrides: Any) -> dict[str, Any]:
    """English and French, English by default and for reports; every channel and control
    type of ``policy_payload`` labelled and configured."""
    base: dict[str, Any] = {
        "languages": {"enabled": ["en", "fr"], "default": "en"},
        "report_language": "en",
        "labels": {
            "channels": {
                "green": wording(("Green", "Vert"), ("Release", "Mainlevée")),
                "orange": wording(("Orange", "Orange"), ("Check", "Contrôlez")),
                "red": wording(("Red", "Rouge"), ("Examine", "Visitez")),
            },
            "control_types": {
                "none": wording(("No control", "Aucun contrôle"), ("Release", "Mainlevée")),
                "documentary": wording(
                    ("Documentary control", "Contrôle documentaire"),
                    ("Check the documents", "Contrôlez les documents"),
                ),
                "scanner": wording(
                    ("Scanner inspection", "Contrôle au scanner"),
                    ("Scan the goods", "Scannez les marchandises"),
                ),
                "physical": wording(
                    ("Physical examination", "Visite physique"),
                    ("Examine the goods", "Visitez les marchandises"),
                ),
            },
        },
        "control_types": {
            "none": {"sections": [], "checklist": []},
            "documentary": {
                "sections": ["documents"],
                "checklist": [item("invoice", "Check the invoice", "Vérifiez la facture")],
            },
            "scanner": {
                "sections": ["documents", "scanner_result"],
                "checklist": [item("image", "Compare the image", "Comparez l'image")],
            },
            "physical": {
                "sections": ["documents", "physical_examination", "seals"],
                "physical_scopes": [
                    item("full", "Full unloading", "Dépotage total"),
                    item("partial", "Partial unloading", "Dépotage partiel"),
                ],
                "checklist": [
                    item("packages", "Count the packages", "Comptez les colis"),
                    item("seals", "Check the seals", "Vérifiez les scellés"),
                ],
            },
        },
        "intelligence_categories": [
            item("smuggling_route", "Smuggling route", "Filière de contrebande"),
            item("document_fraud", "Document fraud", "Fraude documentaire"),
            item("other", "Other", "Autre"),
        ],
    }
    return base | overrides


def settings(**overrides: Any) -> SettingsDocument:
    return SettingsDocument.model_validate(settings_payload(**overrides))
