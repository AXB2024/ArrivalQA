import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, literal, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.modules.destinations.models import Destination, DestinationArrivalPoint
from app.modules.regression.models import (
    RegressionRun,
    RegressionTest,
    RegressionTestArrivalPoint,
    TestResult,
)
from app.modules.routing.models import RoutingConfiguration


@dataclass(frozen=True)
class TestRow:
    __test__ = False  # not a pytest test class

    test: RegressionTest
    destination_name: str


@dataclass(frozen=True)
class SnapshotPoint:
    point: RegressionTestArrivalPoint
    frontage_geojson: str | None


@dataclass(frozen=True)
class RunRow:
    run: RegressionRun
    baseline: RoutingConfiguration
    candidate: RoutingConfiguration


@dataclass(frozen=True)
class ResultRow:
    result: TestResult
    test_name: str
    destination_name: str
    expected_outcome: str


def insert_test(db: Session, values: dict[str, Any]) -> uuid.UUID | None:
    """None when a test with the same name exists (the unique name decides)."""
    statement = (
        insert(RegressionTest)
        .values(**values)
        .on_conflict_do_nothing(index_elements=[RegressionTest.name])
        .returning(RegressionTest.id)
    )
    return db.execute(statement).scalar_one_or_none()


def copy_arrival_points(db: Session, test_id: uuid.UUID, destination_id: uuid.UUID) -> int:
    """Freeze the destination's active arrival points into the test, in one statement."""
    source = DestinationArrivalPoint
    selected = select(
        literal(test_id),
        source.id,
        source.label,
        source.kind,
        source.location,
        source.is_primary,
        source.is_acceptable,
        source.acceptance_radius_m,
        source.frontage_line,
    ).where(source.destination_id == destination_id, source.is_active)
    statement = (
        insert(RegressionTestArrivalPoint)
        .from_select(
            [
                "regression_test_id",
                "source_arrival_point_id",
                "label",
                "kind",
                "location",
                "is_primary",
                "is_acceptable",
                "acceptance_radius_m",
                "frontage_line",
            ],
            selected,
            # Without this the Python-side uuid4 default becomes one bound value shared
            # by every copied row; the database default gives each row its own id.
            include_defaults=False,
        )
        .returning(RegressionTestArrivalPoint.id)
    )
    return len(db.execute(statement).all())


def _test_rows() -> Any:
    return select(RegressionTest, Destination.name).join(
        Destination, Destination.id == RegressionTest.destination_id
    )


def get_test(db: Session, test_id: uuid.UUID) -> TestRow | None:
    row = db.execute(_test_rows().where(RegressionTest.id == test_id)).one_or_none()
    return None if row is None else TestRow(row[0], row[1])


def list_tests(
    db: Session,
    *,
    destination_id: uuid.UUID | None,
    incident_id: uuid.UUID | None,
    is_active: bool | None,
    offset: int | None = None,
    limit: int | None = None,
) -> tuple[list[TestRow], int]:
    query = _test_rows()
    if destination_id is not None:
        query = query.where(RegressionTest.destination_id == destination_id)
    if incident_id is not None:
        query = query.where(RegressionTest.incident_id == incident_id)
    if is_active is not None:
        query = query.where(RegressionTest.is_active.is_(is_active))
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    query = query.order_by(RegressionTest.name, RegressionTest.id)
    if offset is not None:
        query = query.offset(offset)
    if limit is not None:
        query = query.limit(limit)
    return [TestRow(row[0], row[1]) for row in db.execute(query)], total


def tests_by_ids(db: Session, ids: list[uuid.UUID]) -> list[TestRow]:
    rows = db.execute(
        _test_rows().where(RegressionTest.id.in_(ids)).order_by(RegressionTest.name)
    )
    return [TestRow(row[0], row[1]) for row in rows]


def set_active(db: Session, test_id: uuid.UUID, is_active: bool) -> None:
    db.execute(
        update(RegressionTest)
        .where(RegressionTest.id == test_id)
        .values(is_active=is_active, updated_at=func.now())
    )


def snapshot_points(db: Session, test_id: uuid.UUID) -> list[SnapshotPoint]:
    frontage: Any = func.ST_AsGeoJSON(RegressionTestArrivalPoint.frontage_line)
    rows = db.execute(
        select(RegressionTestArrivalPoint, frontage)
        .where(RegressionTestArrivalPoint.regression_test_id == test_id)
        .order_by(RegressionTestArrivalPoint.label)
    )
    return [SnapshotPoint(row[0], row[1]) for row in rows]


def insert_run(db: Session, values: dict[str, Any]) -> uuid.UUID:
    run_id: uuid.UUID = db.execute(
        insert(RegressionRun).values(**values).returning(RegressionRun.id)
    ).scalar_one()
    return run_id


def finish_run(db: Session, run_id: uuid.UUID, values: dict[str, Any]) -> None:
    db.execute(update(RegressionRun).where(RegressionRun.id == run_id).values(**values))


def insert_result(db: Session, values: dict[str, Any]) -> None:
    db.execute(insert(TestResult).values(**values))


def get_run(db: Session, run_id: uuid.UUID) -> RunRow | None:
    run = db.get(RegressionRun, run_id)
    if run is None:
        return None
    baseline = db.get(RoutingConfiguration, run.baseline_config_id)
    candidate = db.get(RoutingConfiguration, run.candidate_config_id)
    assert baseline is not None and candidate is not None  # foreign keys
    return RunRow(run, baseline, candidate)


def list_runs(db: Session, *, offset: int, limit: int) -> tuple[list[RunRow], int]:
    total = db.scalar(select(func.count()).select_from(RegressionRun)) or 0
    ids = db.scalars(
        select(RegressionRun.id)
        .order_by(RegressionRun.started_at.desc(), RegressionRun.id)
        .offset(offset)
        .limit(limit)
    ).all()
    rows = [get_run(db, run_id) for run_id in ids]
    return [row for row in rows if row is not None], total


def list_results(db: Session, run_id: uuid.UUID) -> list[ResultRow]:
    rows = db.execute(
        select(TestResult, RegressionTest.name, Destination.name, RegressionTest.expected_outcome)
        .join(RegressionTest, RegressionTest.id == TestResult.regression_test_id)
        .join(Destination, Destination.id == RegressionTest.destination_id)
        .where(TestResult.regression_run_id == run_id)
        .order_by(RegressionTest.name, RegressionTest.id, TestResult.side)
    )
    return [ResultRow(row[0], row[1], row[2], row[3]) for row in rows]
