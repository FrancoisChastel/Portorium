"""The declarations of the development seed, decided, inspected and signed through the API.

- **A footwear census**: 31 declarations the footwear rule sends to a documentary check, each
  inspected as soon as it is decided and signed into a report, 12 of them irregular and one not
  performed, so the rule's precision can be shown (it needs 30 usable reports).
- **Inspections in every state**: one open with corrections, findings, an automatic proposal and
  reason checks; one paused by a second officer, for a take-over; one waiting for the importer.
- **The waiting list**: a car held at the control its first version was given (a standing), a
  footwear declaration with its documents, and phones a signal sent to the scanner.
- **Green declarations**, which nothing sends to control unless the random draw selects them.

Every decision is taken by the connector; officers open what waits with "start next".
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any

from seed_api import Api

CONNECTOR = "connector-1"
OFFICER, OTHER_OFFICER = "officer-m", "officer-n"
SEAPORT, AIRPORT = "OFF-01", "OFF-02"

ESTABLISHED = {"id": "IMP-0042", "name": "Harbour Trading Ltd", "registered_on": "2014-05-12"}
CENSUS = 31
IRREGULAR = {
    **dict.fromkeys((2, 5, 8, 11, 13, 16, 19, 22, 25, 28), "VAL.001"),
    **dict.fromkeys((4, 17), "CLA.002"),
}
"""Census positions found irregular: under-valuations (material) and apparent misclassifications
(an infraction, but of low severity)."""
NOT_PERFORMED = CENSUS - 1


def declaration_id(number: int) -> str:
    return f"DEV-2026-{number:06d}"


def line(
    line_no: int, hs_code: str, description: str, value: int, weight: int, quantity: int, unit: str
) -> dict[str, Any]:
    return {
        "line_no": line_no,
        "hs_code": hs_code,
        "description": description,
        "customs_value": str(value),
        "gross_weight_kg": str(weight),
        "origin_country": "VN" if hs_code.startswith("64") else "CN",
        "quantity": str(quantity),
        "unit": unit,
    }


def footwear(value: int = 12000, weight: int = 480) -> dict[str, Any]:
    return line(1, "64039900", "Leather footwear", value, weight, 960, "pair")


def new_importer(today: date) -> dict[str, str]:
    registered = today - timedelta(days=95)
    return {"id": "IMP-0917", "name": "Northgate Motors", "registered_on": registered.isoformat()}


def document(kind: str, number: str, reference: str) -> dict[str, str]:
    return {"kind": kind, "number": number, "date": "2026-11-20", "reference": reference}


def declaration(
    number: int,
    lines: Sequence[dict[str, Any]],
    *,
    version: int = 1,
    office: str = SEAPORT,
    flow: str = "import",
    importer: dict[str, str] = ESTABLISHED,
    documents: Sequence[dict[str, str]] = (),
) -> dict[str, Any]:
    total = sum(int(item["customs_value"]) for item in lines)
    return {
        "declaration_id": declaration_id(number),
        "version": version,
        "office": office,
        "flow": flow,
        "regime_code": "IM4" if flow == "import" else "EX1",
        "registered_at": datetime.now(UTC).isoformat(),
        "importer": importer,
        "declarant": {"id": "DCL-0007", "name": "Quayside Customs Brokers"},
        "exporter": {"name": "Pacific Export Co"},
        "currency": "USD",
        "fob_value": str(round(total * 0.92)),
        "cif_value": str(total),
        "container_ids": [f"MSCU{number:07d}"],
        "line_items": list(lines),
        "documents": list(documents),
    }


def decide(api: Api, payload: dict[str, Any]) -> dict[str, Any]:
    decided: dict[str, Any] = api.post(CONNECTOR, "/v1/decisions", payload)
    return decided


class Draft:
    """An inspection an officer writes, as a client that keeps the sequence it last saw."""

    def __init__(self, api: Api, officer: str, inspection: dict[str, Any]) -> None:
        self.api = api
        self.officer = officer
        self.state = inspection

    @classmethod
    def next_waiting(cls, api: Api, officer: str) -> Draft:
        return cls(api, officer, api.post(officer, "/v1/inspections/next"))

    def _path(self, action: str) -> str:
        return f"/v1/inspections/{self.state['id']}/{action}"

    def write(self, **event: Any) -> Draft:
        body = {"expected_sequence": self.state["sequence"], "event": event}
        self.state = self.api.post(self.officer, self._path("events"), body)
        return self

    def act(self, action: str, **body: Any) -> Draft:
        seen = {"expected_sequence": self.state["sequence"], **body}
        self.state = self.api.post(self.officer, self._path(action), seen)
        return self

    def answer_reasons(self, answer: str) -> Draft:
        for check in self.state["draft"]["reason_checks"]:
            self.write(kind="reason_checked", reason=check["reason"], answer=answer)
        return self

    def sign(self) -> dict[str, Any]:
        body = {"expected_sequence": self.state["sequence"]}
        report: dict[str, Any] = self.api.post(self.officer, self._path("sign"), body)
        return report


def _finding(code: str, value: int) -> dict[str, Any]:
    if code == "VAL.001":
        fields = {
            "declared_value": str(value),
            "estimated_correct_value": str(round(value * 1.45)),
            "basis_of_estimate": "similar_goods",
        }
        return {"type": code, "line_no": 1, "fields": fields}
    return {
        "type": code,
        "line_no": 1,
        "fields": {"declared_hs": "64039900", "correct_hs": "64039100"},
    }


def _census_report(api: Api, position: int) -> dict[str, Any]:
    """Decide a footwear declaration, then inspect it with "start next" and sign the report."""
    value = 11000 + 150 * position
    decide(api, declaration(100 + position, [footwear(value=value)]))
    draft = Draft.next_waiting(api, OFFICER if position % 2 == 0 else OTHER_OFFICER)
    if position == NOT_PERFORMED:
        draft.answer_reasons("not_checked").write(kind="details_updated", control_performed="none")
        outcome = {"result": "not_performed", "reason": "goods_unavailable"}
        draft.write(kind="outcome_declared", outcome=outcome | {"note": "Released in error."})
        return draft.sign()
    irregular = IRREGULAR.get(position)
    draft.answer_reasons("confirmed" if irregular else "not_confirmed")
    draft.write(kind="details_updated", control_performed="documentary")
    for item in ("invoice_values", "valuation_costs", "tariff_classification"):
        draft.write(kind="checklist_ticked", item=item, ticked=True)
    if irregular:
        draft.write(kind="findings_added", findings=[_finding(irregular, value)])
    return draft.sign()


def census(api: Api) -> list[dict[str, Any]]:
    return [_census_report(api, position) for position in range(CENSUS)]


def _reason(draft: Draft, kind: str) -> str:
    """The key of the first reason of ``kind`` (``rule`` or ``signal``) the officer is shown."""
    keys: list[str] = [check["reason"] for check in draft.state["draft"]["reason_checks"]]
    return next(key for key in keys if key.startswith(f"{kind}:"))


def open_with_everything(api: Api) -> Draft:
    """Under-valued footwear the rule and the signal both send to control, with its documents:
    an open inspection with a correction, findings, the plugin's proposal still undecided and
    one reason still unanswered."""
    lines = [
        footwear(value=2000, weight=600),
        line(2, "64041900", "Sports footwear, textile uppers", 6400, 320, 400, "pair"),
    ]
    documents = [
        document("invoice", "INV-77120", "https://files.example/dev/DEV-2026-000201/invoice.pdf"),
        document(
            "packing_list", "PL-77120", "https://files.example/dev/DEV-2026-000201/packing.pdf"
        ),
        document("transport_document", "MEDU4417730", "urn:example:bill-of-lading:MEDU4417730"),
    ]
    decide(api, declaration(201, lines, documents=documents))
    draft = Draft.next_waiting(api, OFFICER)
    draft.write(kind="reason_checked", reason=_reason(draft, "rule"), answer="confirmed")
    draft.write(kind="correction_recorded", path="line.quantity", line_no=2, found="380")
    correction = draft.state["draft"]["corrections"][-1]["id"]
    draft.write(
        kind="correction_resolved", correction_id=correction, resolution="confirmed", type="QTY.001"
    )
    shortfall = draft.state["draft"]["findings"][-1]["id"]
    draft.write(kind="finding_updated", finding_id=shortfall, fields={"unit": "pair"})
    marking = {"marking_observed": "No origin marking on the outer cartons of line 2."}
    draft.write(kind="findings_added", findings=[{"type": "ORG.005", "fields": marking}])
    draft.write(
        kind="details_updated",
        control_performed="physical",
        scope="partial_unloading",
        declarant_present=True,
        seals_broken=["SL-480213"],
        documents_checked=[0, 1],
        observations="Cartons of line 1 opened at the door; line 2 counted in full.",
    )
    first_item = draft.state["draft"]["checklist"][0]["item"]
    return draft.write(kind="checklist_ticked", item=first_item, ticked=True)


def paused_by_another_officer(api: Api, today: date) -> Draft:
    """A car of a new importer, opened by the second officer and paused: someone to take over."""
    car = line(1, "87032390", "Passenger car, 1,500 to 3,000 cc", 18000, 1350, 1, "pcs")
    decide(api, declaration(202, [car], importer=new_importer(today)))
    draft = Draft.next_waiting(api, OTHER_OFFICER)
    draft.write(kind="time_note_added", note="The container is not yet at the examination bay.")
    return draft.act("pause")


def waiting_for_the_importer(api: Api, today: date) -> Draft:
    decide(api, declaration(203, [footwear(value=9800, weight=460)]))
    draft = Draft.next_waiting(api, OFFICER)
    draft.write(kind="details_updated", control_performed="documentary")
    return draft.act(
        "pending",
        reason="valuation_query",
        note="Asked the importer for the sales contract and the proof of payment.",
        expected_on=(today + timedelta(days=14)).isoformat(),
    )


def waiting(api: Api, today: date) -> list[dict[str, Any]]:
    """Declarations left for officers to start: a standing, documents, a signal."""
    car = line(1, "87032390", "Passenger car, 1,500 to 3,000 cc", 21500, 1420, 1, "pcs")
    first = decide(api, declaration(301, [car], importer=new_importer(today)))
    # The connector corrects the importer: the rule no longer fires, but the control stands.
    amended = decide(api, declaration(301, [car], version=2))
    documents = [
        document("invoice", "INV-30218", "https://files.example/dev/DEV-2026-000302/invoice.pdf"),
        document(
            "packing_list", "PL-30218", "https://files.example/dev/DEV-2026-000302/packing.pdf"
        ),
    ]
    with_documents = decide(api, declaration(302, [footwear(value=12600)], documents=documents))
    phones = line(1, "85171300", "Mobile telephones", 9000, 300, 600, "pcs")
    scored = decide(api, declaration(303, [phones]))
    return [first, amended, with_documents, scored]


def green(api: Api) -> list[dict[str, Any]]:
    """Declarations nothing sends to control, unless the random draw selects them."""
    shipments = [
        (401, SEAPORT, "import", line(1, "85171300", "Mobile telephones", 60000, 300, 600, "pcs")),
        (402, AIRPORT, "import", line(1, "61091000", "T-shirts of cotton", 8000, 200, 2000, "pcs")),
        (403, SEAPORT, "export", line(1, "84798900", "Packaging machines", 30000, 900, 2, "pcs")),
        (404, SEAPORT, "import", line(1, "87032390", "Passenger car", 19000, 1380, 1, "pcs")),
    ]
    return [
        decide(api, declaration(number, [goods], office=office, flow=flow))
        for number, office, flow, goods in shipments
    ]
