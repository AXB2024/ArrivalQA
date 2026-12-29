import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool, text

from app.db.models import Base  # importing models registers every table on the metadata

config = context.config
if config.config_file_name is not None:
    # Keep the app's loggers alive when migrations run in-process (tests, startup scripts).
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata

# PostGIS ships its own tables (spatial_ref_sys) and the postgis/postgis image also installs
# the tiger geocoder and topology schemas. None of them are ours, so autogenerate must ignore them.
_FOREIGN_SCHEMAS = {"tiger", "tiger_data", "topology"}
_FOREIGN_TABLES = {"spatial_ref_sys"}


def include_name(name: str | None, type_: str, parent_names: dict[str, str | None]) -> bool:
    if type_ == "schema":
        return name not in _FOREIGN_SCHEMAS
    if type_ == "table":
        return name not in _FOREIGN_TABLES
    return True


def _database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL must be set to run migrations.")
    return url


def run_migrations_offline() -> None:
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_name=include_name,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(_database_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        # The postgis image adds tiger/topology to the database search_path, which makes their
        # tables visible to reflection. Our schema lives in public only.
        connection.execute(text("SET search_path TO public"))
        connection.commit()
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_name=include_name,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
