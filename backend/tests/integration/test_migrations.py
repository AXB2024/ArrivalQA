"""The migrations are the source of truth for the schema; these tests keep them honest."""

from alembic import command
from geoalchemy2 import Geography
from sqlalchemy import Engine, inspect, text
from sqlalchemy.orm import Session

from app.core.enums import ValidationOutcome, ValidationSubject
from app.db.models import ArrivalValidation, Base, Trip
from tests.integration.conftest import alembic_config
from tests.integration.factories import make_trip


def _expected_gist_indexes() -> set[str]:
    return {
        index.name
        for table in Base.metadata.tables.values()
        for index in table.indexes
        if index.name and index.dialect_options["postgresql"].get("using") == "gist"
    }


def _expected_geography_columns() -> set[tuple[str, str]]:
    return {
        (table.name, column.name)
        for table in Base.metadata.tables.values()
        for column in table.columns
        if isinstance(column.type, Geography)
    }


def test_models_and_migrations_are_in_sync(engine: Engine) -> None:
    # Equivalent to `alembic check`: fails if a model change has no migration.
    command.check(alembic_config())


def test_full_downgrade_and_upgrade_round_trip(engine: Engine) -> None:
    config = alembic_config()

    command.downgrade(config, "base")
    remaining = set(inspect(engine).get_table_names(schema="public"))
    assert remaining.isdisjoint(Base.metadata.tables.keys())

    command.upgrade(config, "head")
    recreated = set(inspect(engine).get_table_names(schema="public"))
    assert set(Base.metadata.tables.keys()) <= recreated


def _verdict(trip: Trip, facts_hash: str, *, latest: bool) -> ArrivalValidation:
    return ArrivalValidation(
        subject_type=ValidationSubject.TRIP,
        trip_id=trip.id,
        outcome=ValidationOutcome.SUCCESS,
        reason_code="TEST",
        explanation=facts_hash,
        metrics={},
        thresholds={},
        engine_version="1.0.0",
        thresholds_hash="t" * 64,
        facts_hash=facts_hash,
        is_current=latest,
        is_latest_run=latest,
    )


def test_facts_hash_migration_keeps_verdicts(engine: Engine) -> None:
    """Down keeps only the latest verdict per run key; up keeps it, without a fingerprint."""
    config = alembic_config()
    try:
        with Session(engine) as db:  # committed: migrations use their own connection
            trip = make_trip(db)
            db.add_all([_verdict(trip, "old", latest=False), _verdict(trip, "new", latest=True)])
            db.commit()

        command.downgrade(config, "0003")
        command.upgrade(config, "head")

        with engine.connect() as connection:
            rows = connection.execute(
                text(
                    "SELECT explanation, facts_hash, is_current, is_latest_run "
                    "FROM arrival_validations"
                )
            ).all()
        assert [tuple(row) for row in rows] == [("new", None, True, True)]
    finally:
        command.downgrade(config, "base")  # remove the committed rows
        command.upgrade(config, "head")


def test_every_geography_column_is_wgs84(engine: Engine) -> None:
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT f_table_name, f_geography_column, srid FROM geography_columns "
                "WHERE f_table_schema = 'public'"
            )
        ).all()

    found = {(table, column): srid for table, column, srid in rows}
    assert set(found) == _expected_geography_columns()
    assert set(found.values()) == {4326}


def test_spatial_indexes_use_gist(engine: Engine) -> None:
    with engine.connect() as connection:
        gist_indexes = set(
            connection.execute(
                text(
                    "SELECT indexname FROM pg_indexes "
                    "WHERE schemaname = 'public' AND indexdef ILIKE '%USING gist%'"
                )
            ).scalars()
        )

    expected = _expected_gist_indexes()
    assert expected, "models declare no GIST indexes"
    assert expected <= gist_indexes
