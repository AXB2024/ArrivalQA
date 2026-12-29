"""Regression testing (FR-07): navigation test cases, and baseline-vs-candidate runs.

A test freezes everything it checks against when it is created: origin, intended point,
the destination's arrival points (with frontage lines) and the validation thresholds. A
run routes every test with the baseline and the candidate configuration, judges where a
car following each route would stop with the arrival validation engine, and stores one
result per test and side, with the inputs needed to reproduce it. Whether a test newly
fails, was fixed or didn't change is derived from the two stored results.
"""

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy.orm import Session

from app.core.enums import (
    RegressionChange,
    RegressionRunStatus,
    ResultSide,
    RouteComputationStatus,
    ValidationOutcome,
)
from app.core.errors import AppError, ConflictError, NotFoundError, ServiceUnavailableError
from app.core.geo import Coordinate, coordinate_ewkt, coordinate_from_wkb
from app.core.geojson import line_from_geojson
from app.core.pagination import Page, PageParams
from app.modules.destinations import repository as destinations_repository
from app.modules.incidents.models import Incident
from app.modules.regression import repository
from app.modules.regression.models import RegressionTestArrivalPoint
from app.modules.regression.repository import ResultRow, RunRow, TestRow
from app.modules.regression.schemas import (
    ComparisonOut,
    RegressionRunCreate,
    RegressionRunOut,
    RegressionTestCreate,
    RegressionTestDetailOut,
    RegressionTestOut,
    RegressionTestUpdate,
    RunSummary,
    SideResult,
    TestArrivalPointOut,
)
from app.modules.routing import repository as routing_repository
from app.modules.routing import service as routing_service
from app.modules.routing.engines import RouteRequest
from app.modules.routing.models import RoutingConfiguration
from app.modules.trips.models import Trip
from app.modules.users.models import User
from app.modules.validation.facts import PointSource
from app.modules.validation.thresholds import ENGINE_VERSION, ValidationThresholds

logger = logging.getLogger(__name__)

NO_ROUTE_REASON = "NO_ROUTE"


def _invalid(message: str, code: str, **details: Any) -> AppError:
    return AppError(
        message, code=code, status_code=422, details=details
    )


def _test_not_found() -> NotFoundError:
    return NotFoundError("Regression test not found.", code="REGRESSION_TEST_NOT_FOUND")


def _run_not_found() -> NotFoundError:
    return NotFoundError("Regression run not found.", code="REGRESSION_RUN_NOT_FOUND")


def _point(element: Any) -> Coordinate:
    coordinate = coordinate_from_wkb(element)
    assert coordinate is not None  # NOT NULL columns
    return coordinate


# ---------------------------------------------------------------- tests


def _test_out(row: TestRow) -> RegressionTestOut:
    test = row.test
    return RegressionTestOut(
        id=test.id,
        name=test.name,
        description=test.description,
        origin=_point(test.origin),
        destination_id=test.destination_id,
        destination_name=row.destination_name,
        intended_point=_point(test.intended_point),
        expected_outcome=test.expected_outcome,
        default_routing_configuration_id=test.default_routing_configuration_id,
        incident_id=test.incident_id,
        is_active=test.is_active,
        created_by=test.created_by,
        created_at=test.created_at,
        updated_at=test.updated_at,
    )


def _test_detail(db: Session, test_id: uuid.UUID) -> RegressionTestDetailOut:
    row = repository.get_test(db, test_id)
    if row is None:
        raise _test_not_found()
    points = [
        TestArrivalPointOut(
            id=snap.point.id,
            source_arrival_point_id=snap.point.source_arrival_point_id,
            label=snap.point.label,
            kind=snap.point.kind,
            location=_point(snap.point.location),
            is_primary=snap.point.is_primary,
            is_acceptable=snap.point.is_acceptable,
            acceptance_radius_m=snap.point.acceptance_radius_m,
            frontage_line=line_from_geojson(snap.frontage_geojson),
        )
        for snap in repository.snapshot_points(db, test_id)
    ]
    return RegressionTestDetailOut.model_validate(
        _test_out(row).model_dump()
        | {"thresholds": row.test.thresholds, "arrival_points": points}
    )


def _origin_and_destination(
    db: Session, body: RegressionTestCreate
) -> tuple[Coordinate, uuid.UUID]:
    origin, destination_id = body.origin, body.destination_id
    if body.incident_id is not None:
        incident = db.get(Incident, body.incident_id)
        if incident is None:
            raise _invalid("Incident not found.", "UNKNOWN_INCIDENT", field="incident_id")
        if destination_id is None:
            destination_id = incident.destination_id
        elif incident.destination_id not in (None, destination_id):
            raise _invalid(
                "destination_id differs from the incident's destination.",
                "DESTINATION_MISMATCH",
                incident_destination_id=str(incident.destination_id),
            )
        if origin is None and incident.trip_id is not None:
            trip = db.get(Trip, incident.trip_id)
            origin = None if trip is None else coordinate_from_wkb(trip.origin)
    if destination_id is None:
        raise _invalid(
            "The incident has no destination; give destination_id.", "DESTINATION_REQUIRED"
        )
    if origin is None:
        raise _invalid("The incident has no linked trip; give origin.", "ORIGIN_REQUIRED")
    return origin, destination_id


def create_test(
    db: Session, user: User, body: RegressionTestCreate
) -> RegressionTestDetailOut:
    origin, destination_id = _origin_and_destination(db, body)
    if not destinations_repository.destination_exists(db, destination_id):
        raise _invalid("Destination not found.", "UNKNOWN_DESTINATION", field="destination_id")
    primary = destinations_repository.primary_point(db, destination_id)
    if primary is None:
        raise _invalid(
            "The destination has no active primary arrival point to route to.",
            "NO_PRIMARY_ARRIVAL_POINT",
        )
    config_id = body.default_routing_configuration_id
    if config_id is not None and routing_repository.get_config(db, config_id) is None:
        raise routing_service.unknown_config("default_routing_configuration_id")

    test_id = repository.insert_test(
        db,
        {
            "name": body.name,
            "description": body.description,
            "origin": coordinate_ewkt(origin),
            "destination_id": destination_id,
            "intended_point": coordinate_ewkt(_point(primary.location)),
            "expected_outcome": body.expected_outcome,
            "default_routing_configuration_id": config_id,
            "incident_id": body.incident_id,
            "thresholds": body.thresholds.model_dump(mode="json"),
            "created_by": user.id,
        },
    )
    if test_id is None:
        raise ConflictError(
            "A regression test with this name already exists.",
            code="REGRESSION_TEST_NAME_TAKEN",
        )
    repository.copy_arrival_points(db, test_id, destination_id)
    db.commit()
    logger.info("regression_test_created", extra={"regression_test_id": str(test_id)})
    return _test_detail(db, test_id)


def list_tests(
    db: Session,
    params: PageParams,
    *,
    destination_id: uuid.UUID | None,
    incident_id: uuid.UUID | None,
    is_active: bool | None,
) -> Page[RegressionTestOut]:
    rows, total = repository.list_tests(
        db,
        destination_id=destination_id,
        incident_id=incident_id,
        is_active=is_active,
        offset=params.offset,
        limit=params.page_size,
    )
    return Page[RegressionTestOut](
        items=[_test_out(row) for row in rows],
        page=params.page,
        page_size=params.page_size,
        total=total,
    )


def get_test(db: Session, test_id: uuid.UUID) -> RegressionTestDetailOut:
    return _test_detail(db, test_id)


def update_test(
    db: Session, test_id: uuid.UUID, body: RegressionTestUpdate
) -> RegressionTestDetailOut:
    if repository.get_test(db, test_id) is None:
        raise _test_not_found()
    repository.set_active(db, test_id, body.is_active)
    db.commit()
    return _test_detail(db, test_id)


# ---------------------------------------------------------------- runs


class _EngineFailureError(Exception):
    def __init__(self, computed: routing_service.Computed, side: ResultSide) -> None:
        super().__init__(computed.error_detail)
        self.computed = computed
        self.side = side


def _snapshot(row: TestRow, points: list[RegressionTestArrivalPoint]) -> dict[str, Any]:
    test = row.test
    return {
        "origin": _point(test.origin).model_dump(),
        "intended_point": _point(test.intended_point).model_dump(),
        "destination_id": str(test.destination_id),
        "expected_outcome": test.expected_outcome.value,
        "thresholds": test.thresholds,
        "validation_engine_version": ENGINE_VERSION,
        "arrival_points": [
            {
                "id": str(p.id),
                "label": p.label,
                "kind": p.kind.value,
                "location": _point(p.location).model_dump(),
                "is_primary": p.is_primary,
                "is_acceptable": p.is_acceptable,
                "acceptance_radius_m": p.acceptance_radius_m,
                "has_frontage_line": p.frontage_line is not None,
            }
            for p in points
        ],
    }


def _execute(
    db: Session,
    run_id: uuid.UUID,
    row: TestRow,
    points: list[RegressionTestArrivalPoint],
    side: ResultSide,
    config: RoutingConfiguration,
) -> bool:
    """Route one test with one configuration, judge it and store the result. Returns
    whether it passed; raises _EngineFailureError when the engine is down or broken."""
    test = row.test
    intended = _point(test.intended_point)
    request = RouteRequest(
        origin=_point(test.origin), destination=intended, destination_id=test.destination_id
    )
    computed = routing_service.compute_route(db, config, request)
    if computed.status in (
        RouteComputationStatus.ENGINE_UNAVAILABLE,
        RouteComputationStatus.ENGINE_ERROR,
    ):
        raise _EngineFailureError(computed, side)
    computation = routing_repository.get_computation(db, computed.computation_id)
    assert computation is not None

    snapshot = _snapshot(row, points) | {
        "routing_configuration": {
            "id": str(config.id),
            "name": config.name,
            "version": config.version,
            "config_hash": config.config_hash,
        },
        "engine_version": computation.computation.engine_version,
        "map_data_version": computation.computation.map_data_version,
        "route_endpoint": None
        if computation.computation.endpoint is None
        else _point(computation.computation.endpoint).model_dump(),
        "modelled_stop": None if computed.stop is None else computed.stop.model_dump(),
    }
    if computed.stop is None:  # no route between the two points
        outcome, reason = ValidationOutcome.UNKNOWN, NO_ROUTE_REASON
        explanation = f"No route was found ({computed.error_detail})."
        metrics: dict[str, Any] = {}
    else:
        verdict = routing_service.assess_stop(
            db,
            destination_id=test.destination_id,
            stop=computed.stop,
            requested=intended,
            thresholds=ValidationThresholds.model_validate(test.thresholds),
            points=PointSource(
                RegressionTestArrivalPoint,
                RegressionTestArrivalPoint.regression_test_id == test.id,
            ),
        )
        outcome, reason = verdict.outcome, verdict.reason.value
        explanation, metrics = verdict.explanation, verdict.metrics
    passed = outcome == test.expected_outcome
    repository.insert_result(
        db,
        {
            "regression_run_id": run_id,
            "regression_test_id": test.id,
            "side": side,
            "routing_configuration_id": config.id,
            "route_computation_id": computed.computation_id,
            "outcome": outcome,
            "reason_code": reason,
            "explanation": explanation,
            "passed": passed,
            "input_snapshot": snapshot,
            "metrics": metrics,
            "executed_at": datetime.now(UTC),
        },
    )
    return passed


def _tests_to_run(db: Session, body: RegressionRunCreate) -> list[TestRow]:
    if body.test_ids is None:
        rows, _ = repository.list_tests(
            db, destination_id=None, incident_id=None, is_active=True
        )
        if not rows:
            raise _invalid("There are no active regression tests to run.", "NO_ACTIVE_TESTS")
        return rows
    rows = repository.tests_by_ids(db, body.test_ids)
    missing = set(body.test_ids) - {row.test.id for row in rows}
    if missing:
        raise _invalid(
            "Some regression tests were not found.",
            "UNKNOWN_REGRESSION_TEST",
            test_ids=sorted(str(i) for i in missing),
        )
    inactive = [str(row.test.id) for row in rows if not row.test.is_active]
    if inactive:
        raise _invalid("Some regression tests are inactive.", "INACTIVE_REGRESSION_TEST",
                       test_ids=inactive)
    return rows


def _config(db: Session, config_id: uuid.UUID, field: str) -> RoutingConfiguration:
    config = routing_repository.get_config(db, config_id)
    if config is None:
        raise routing_service.unknown_config(field)
    return config


def classify(baseline_passed: bool, candidate_passed: bool) -> RegressionChange:
    if baseline_passed and not candidate_passed:
        return RegressionChange.NEW_FAILURE
    if candidate_passed and not baseline_passed:
        return RegressionChange.RESOLVED_FAILURE
    return RegressionChange.UNCHANGED


def summarise(pairs: list[tuple[bool, bool]]) -> RunSummary:
    changes = [classify(b, c) for b, c in pairs]
    return RunSummary(
        tests=len(pairs),
        baseline_passed=sum(b for b, _ in pairs),
        candidate_passed=sum(c for _, c in pairs),
        new_failures=changes.count(RegressionChange.NEW_FAILURE),
        resolved_failures=changes.count(RegressionChange.RESOLVED_FAILURE),
        unchanged_passing=sum(b and c for b, c in pairs),
        unchanged_failing=sum(not b and not c for b, c in pairs),
    )


def execute_run(db: Session, user: User, body: RegressionRunCreate) -> RegressionRunOut:
    baseline = _config(db, body.baseline_configuration_id, "baseline_configuration_id")
    candidate = _config(db, body.candidate_configuration_id, "candidate_configuration_id")
    tests = _tests_to_run(db, body)
    started_at = datetime.now(UTC)
    run_values = {
        "baseline_config_id": baseline.id,
        "candidate_config_id": candidate.id,
        "triggered_by": user.id,
        "started_at": started_at,
    }
    run_id = repository.insert_run(db, run_values | {"status": RegressionRunStatus.RUNNING})
    pairs: list[tuple[bool, bool]] = []
    try:
        for row in tests:
            points = [snap.point for snap in repository.snapshot_points(db, row.test.id)]
            pairs.append(
                (
                    _execute(db, run_id, row, points, ResultSide.BASELINE, baseline),
                    _execute(db, run_id, row, points, ResultSide.CANDIDATE, candidate),
                )
            )
    except _EngineFailureError as failure:
        # Keep a record of the failed run, without partial results.
        db.rollback()
        config = baseline if failure.side == ResultSide.BASELINE else candidate
        error = (
            f"Routing with {config.name} {config.version} failed "
            f"({failure.computed.status.value}): {failure.computed.error_detail}"
        )
        failed_id = repository.insert_run(
            db,
            run_values
            | {
                "status": RegressionRunStatus.FAILED,
                "summary": {"error": error},
                "finished_at": datetime.now(UTC),
            },
        )
        db.commit()
        logger.warning("regression_run_failed", extra={"run_id": str(failed_id)})
        details = {"run_id": str(failed_id), "reason": error}
        if failure.computed.status == RouteComputationStatus.ENGINE_UNAVAILABLE:
            raise ServiceUnavailableError(
                "The routing engine is unavailable; the run was not completed.",
                code="ROUTING_ENGINE_UNAVAILABLE",
                details=details,
            ) from None
        raise AppError(
            "The routing engine returned an error; the run was not completed.",
            code="ROUTING_ENGINE_ERROR",
            status_code=status.HTTP_502_BAD_GATEWAY,
            details=details,
        ) from None

    summary = summarise(pairs)
    repository.finish_run(
        db,
        run_id,
        {
            "status": RegressionRunStatus.COMPLETED,
            "summary": summary.model_dump(),
            "finished_at": max(datetime.now(UTC), started_at),
        },
    )
    db.commit()
    logger.info(
        "regression_run_completed",
        extra={"run_id": str(run_id)} | summary.model_dump(),
    )
    return get_run(db, run_id)


def _run_out(row: RunRow) -> RegressionRunOut:
    run = row.run
    stored = run.summary or {}
    return RegressionRunOut(
        id=run.id,
        baseline=routing_service.config_ref(row.baseline),
        candidate=routing_service.config_ref(row.candidate),
        status=run.status,
        summary=None if "error" in stored or not stored else RunSummary.model_validate(stored),
        error=stored.get("error"),
        triggered_by=run.triggered_by,
        started_at=run.started_at,
        finished_at=run.finished_at,
    )


def get_run(db: Session, run_id: uuid.UUID) -> RegressionRunOut:
    row = repository.get_run(db, run_id)
    if row is None:
        raise _run_not_found()
    return _run_out(row)


def list_runs(db: Session, params: PageParams) -> Page[RegressionRunOut]:
    rows, total = repository.list_runs(db, offset=params.offset, limit=params.page_size)
    return Page[RegressionRunOut](
        items=[_run_out(row) for row in rows],
        page=params.page,
        page_size=params.page_size,
        total=total,
    )


def _side(row: ResultRow) -> SideResult:
    result = row.result
    stop = result.input_snapshot.get("modelled_stop")
    return SideResult(
        routing_configuration_id=result.routing_configuration_id,
        route_computation_id=result.route_computation_id,
        outcome=result.outcome,
        reason_code=result.reason_code,
        explanation=result.explanation,
        passed=result.passed,
        modelled_stop=None if stop is None else Coordinate.model_validate(stop),
    )


def list_comparisons(
    db: Session, run_id: uuid.UUID, params: PageParams, change: RegressionChange | None
) -> Page[ComparisonOut]:
    """Each test's baseline and candidate results side by side, new failures first."""
    if repository.get_run(db, run_id) is None:
        raise _run_not_found()
    by_test: dict[uuid.UUID, dict[ResultSide, ResultRow]] = {}
    for row in repository.list_results(db, run_id):
        by_test.setdefault(row.result.regression_test_id, {})[row.result.side] = row
    comparisons = []
    for test_id, sides in by_test.items():
        base, cand = sides[ResultSide.BASELINE], sides[ResultSide.CANDIDATE]
        comparisons.append(
            ComparisonOut(
                regression_test_id=test_id,
                test_name=base.test_name,
                destination_name=base.destination_name,
                expected_outcome=ValidationOutcome(base.expected_outcome),
                change=classify(base.result.passed, cand.result.passed),
                baseline=_side(base),
                candidate=_side(cand),
            )
        )
    if change is not None:
        comparisons = [c for c in comparisons if c.change == change]
    order = {RegressionChange.NEW_FAILURE: 0, RegressionChange.RESOLVED_FAILURE: 1,
             RegressionChange.UNCHANGED: 2}
    comparisons.sort(key=lambda c: (order[c.change], c.test_name))
    page = comparisons[params.offset : params.offset + params.page_size]
    return Page[ComparisonOut](
        items=page, page=params.page, page_size=params.page_size, total=len(comparisons)
    )
