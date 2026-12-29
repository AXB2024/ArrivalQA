"""The migrations are the source of truth for the schema; these tests keep them honest."""

from alembic import command
from geoalchemy2 import Geography
from sqlalchemy import Engine, inspect, text

from app.db.models import Base
from tests.integration.conftest import alembic_config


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
