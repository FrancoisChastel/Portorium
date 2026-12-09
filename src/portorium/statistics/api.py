"""Rule, threshold and control-group statistics over HTTP, for analysts only.

Every route needs ``rules:read`` and is refused to any caller holding ``decisions:instruct``:
officers, whatever other roles they hold, and the tokens they delegate (ADR 0013). Every route
takes ``as_of`` (now by default; a time with its zone) and none takes a weighting, a confidence
level or a minimum: those are deployment settings. See ``docs/statistics.md``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from pydantic import AwareDatetime

from portorium.auth.dependencies import require
from portorium.auth.permissions import Permission
from portorium.auth.principal import Principal
from portorium.context import ContextDep
from portorium.db import SessionDep, utcnow
from portorium.envelope import Envelope, page_meta
from portorium.errors import Forbidden, InvalidRequest
from portorium.schemas import MAX_INT32, PositiveId
from portorium.statistics import service
from portorium.statistics.power import half_width as half_width_of
from portorium.statistics.power import required_inspections
from portorium.statistics.quality import MIN_OFFICERS
from portorium.statistics.responses import (
    AmendmentsOut,
    ControlGroupOut,
    GroupOut,
    OfficeQualityOut,
    PowerOut,
    RandomQualityOut,
    RulesOut,
    RuleVersionPerformanceOut,
    SegmentOut,
    ThresholdsOut,
    amendment_out,
    group_fields,
    rule_out,
    threshold_out,
)
from portorium.statistics.views import basis, quality_out

router = APIRouter(tags=["statistics"])


def analyst(principal: Annotated[Principal, Depends(require(Permission.RULES_READ))]) -> Principal:
    """A caller with ``rules:read`` who is not an officer."""
    if principal.has(Permission.DECISIONS_INSTRUCT):
        raise Forbidden("Statistics are not shown to officers.")
    return principal


Analyst = Annotated[Principal, Depends(analyst)]
AsOf = Annotated[AwareDatetime | None, Query()]
Segment = Annotated[str | None, Query(min_length=1, max_length=512)]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0, le=MAX_INT32)]


@router.get("/v1/performance/rules")
def rules_performance(
    principal: Analyst,
    session: SessionDep,
    context: ContextDep,
    as_of: AsOf = None,
    rule_id: Annotated[str | None, Query(min_length=1, max_length=64)] = None,
    segment: Segment = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Envelope[RulesOut]:
    """Every rule version evaluated by ``as_of``, with its figures."""
    moment, config = as_of or utcnow(), service.config_of(context.settings)
    measured, total = service.rule_performance(
        session, moment, config, rule_id=rule_id, segment=segment, limit=limit, offset=offset
    )
    body = RulesOut(
        **basis(moment, config).model_dump(),
        segment=segment,
        rules=[rule_out(item) for item in measured],
    )
    return Envelope(data=body, meta=page_meta(total, limit, offset))


@router.get("/v1/rules/{rule_id}/versions/{version}/performance")
def rule_version_performance(
    rule_id: Annotated[str, Path(min_length=1, max_length=64)],
    version: Annotated[PositiveId, Path()],
    principal: Analyst,
    session: SessionDep,
    context: ContextDep,
    as_of: AsOf = None,
    segment: Segment = None,
) -> Envelope[RuleVersionPerformanceOut]:
    """One rule version's figures."""
    moment, config = as_of or utcnow(), service.config_of(context.settings)
    measured = service.rule_version_performance(session, moment, config, rule_id, version, segment)
    body = RuleVersionPerformanceOut(
        **basis(moment, config).model_dump(), segment=segment, rule=rule_out(measured)
    )
    return Envelope(data=body)


@router.get("/v1/performance/thresholds")
def thresholds_performance(
    principal: Analyst,
    session: SessionDep,
    context: ContextDep,
    as_of: AsOf = None,
    signal: Annotated[str | None, Query(min_length=3, max_length=127)] = None,
    segment: Segment = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Envelope[ThresholdsOut]:
    """Every signal threshold of a policy that decided something by ``as_of``, with its
    figures."""
    moment, config = as_of or utcnow(), service.config_of(context.settings)
    measured, total = service.threshold_performance(
        session, moment, config, signal=signal, segment=segment, limit=limit, offset=offset
    )
    body = ThresholdsOut(
        **basis(moment, config).model_dump(),
        segment=segment,
        thresholds=[threshold_out(item) for item in measured],
    )
    return Envelope(data=body, meta=page_meta(total, limit, offset))


@router.get("/v1/performance/control-group")
def control_group(
    principal: Analyst,
    session: SessionDep,
    context: ContextDep,
    as_of: AsOf = None,
    segment: Segment = None,
) -> Envelope[ControlGroupOut]:
    """The control group per segment and overall, with response rates, base rates and an alert
    for each segment below the minimum."""
    moment, config = as_of or utcnow(), service.config_of(context.settings)
    summary = service.control_group_figures(session, moment, config, segment)
    body = ControlGroupOut(
        **basis(moment, config).model_dump(),
        segment=segment,
        overall=GroupOut.model_validate(group_fields(summary.overall)),
        unrepresented=list(summary.unrepresented),
        segments=[
            SegmentOut.model_validate(
                {"segment": item.segment, "rates": list(item.rates), **group_fields(item.group)}
            )
            for item in summary.segments
        ],
    )
    return Envelope(data=body)


@router.get("/v1/performance/control-group/power")
def power(
    principal: Analyst,
    context: ContextDep,
    base_rate: Annotated[float, Query(ge=0.0, le=1.0)],
    half_width: Annotated[float | None, Query(gt=0.0, lt=0.5)] = None,
    inspections: Annotated[int | None, Query(ge=1, le=MAX_INT32)] = None,
) -> Envelope[PowerOut]:
    """How many random inspections measure ``base_rate`` to within ``half_width``, or how
    precisely ``inspections`` measure it: give exactly one of the two."""
    config = service.config_of(context.settings)
    try:
        if half_width is not None and inspections is None:
            width, needed = (
                half_width,
                required_inspections(base_rate, half_width, config.confidence),
            )
        elif inspections is not None and half_width is None:
            width, needed = half_width_of(base_rate, inspections, config.confidence), inspections
        else:
            raise ValueError("Give exactly one of half_width and inspections.")
    except ValueError as problem:
        message = str(problem)
        raise InvalidRequest(
            message, details=[{"path": "half_width", "message": message}]
        ) from None
    body = PowerOut(
        confidence=config.confidence,
        settings=basis(utcnow(), config).settings,
        base_rate=base_rate,
        half_width=width,
        inspections=needed,
    )
    return Envelope(data=body)


def _month(month: str) -> tuple[datetime, datetime]:
    """The start and end (UTC) of a calendar month that has ended."""
    message = "month must be a calendar month that has ended."
    refused = InvalidRequest(message, details=[{"path": "month", "message": message}])
    year, number = (int(part) for part in month.split("-"))
    try:
        start = datetime(year, number, 1, tzinfo=UTC)
        end = datetime(year + number // 12, number % 12 + 1, 1, tzinfo=UTC)
    except ValueError:
        raise refused from None
    if end > utcnow():
        raise refused
    return start, end


@router.get("/v1/performance/random-quality")
def random_quality(
    principal: Analyst,
    session: SessionDep,
    context: ContextDep,
    month: Annotated[str, Query(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")],
) -> Envelope[RandomQualityOut]:
    """Random checks against targeted inspections, within each control type, for the network
    and for each office that can be shown, from the first reports signed in ``month`` (UTC),
    a month that has ended. Each month is answered on its own, so that no two answers differ by
    a few inspections."""
    config = service.config_of(context.settings)
    start, end = _month(month)
    result = service.random_quality(session, start, end, config)
    body = RandomQualityOut(
        **basis(end, config).model_dump(),
        month=month,
        min_officers=MIN_OFFICERS,
        officers=result.officers,
        network=None if result.network is None else quality_out(result.network),
        offices=[
            OfficeQualityOut.model_validate(
                {"office": item.office, **quality_out(item.figures).model_dump()}
            )
            for item in result.offices
        ],
        folded_offices=list(result.folded),
    )
    return Envelope(data=body)


@router.get("/v1/performance/amendments")
def amendments(
    principal: Analyst,
    session: SessionDep,
    context: ContextDep,
    as_of: AsOf = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Envelope[AmendmentsOut]:
    """The declarations amended after a control channel, by declaration id."""
    moment, config = as_of or utcnow(), service.config_of(context.settings)
    found, total = service.amendments(session, moment, limit, offset)
    body = AmendmentsOut(
        **basis(moment, config).model_dump(), amendments=[amendment_out(item) for item in found]
    )
    return Envelope(data=body, meta=page_meta(total, limit, offset))
