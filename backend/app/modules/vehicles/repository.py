import uuid

from sqlalchemy import Select, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.enums import VehicleModel
from app.modules.vehicles.models import SoftwareVersion, Vehicle

VehicleRow = tuple[Vehicle, str]  # (vehicle, its current software version string)


def get_or_create_software_version(db: Session, version: str, *, is_simulated: bool) -> uuid.UUID:
    """Return the id of `version`, creating it if needed, in one statement.

    The no-op DO UPDATE makes RETURNING produce the existing row's id on conflict, so two
    simultaneous requests for a new version both get the same id. An existing version keeps
    its original `is_simulated` flag.
    """
    statement = insert(SoftwareVersion).values(version=version, is_simulated=is_simulated)
    upsert = statement.on_conflict_do_update(
        index_elements=[SoftwareVersion.version],
        set_={"version": statement.excluded.version},
    ).returning(SoftwareVersion.id)
    version_id: uuid.UUID = db.execute(upsert).scalar_one()
    return version_id


def _with_version() -> Select[VehicleRow]:
    return select(Vehicle, SoftwareVersion.version).join(
        SoftwareVersion, SoftwareVersion.id == Vehicle.software_version_id
    )


def get_with_version(db: Session, vehicle_id: uuid.UUID) -> VehicleRow | None:
    row = db.execute(_with_version().where(Vehicle.id == vehicle_id)).one_or_none()
    return None if row is None else (row[0], row[1])


def get_by_anonymized_id(db: Session, anonymized_id: str) -> Vehicle | None:
    return db.scalar(select(Vehicle).where(Vehicle.anonymized_vehicle_id == anonymized_id))


def list_vehicles(
    db: Session,
    *,
    owner_id: uuid.UUID | None,
    model: VehicleModel | None,
    software_version: str | None,
    is_simulated: bool | None,
    offset: int,
    limit: int,
) -> tuple[list[VehicleRow], int]:
    query = _with_version()
    if owner_id is not None:
        query = query.where(Vehicle.owner_id == owner_id)
    if model is not None:
        query = query.where(Vehicle.model == model)
    if software_version is not None:
        query = query.where(SoftwareVersion.version == software_version)
    if is_simulated is not None:
        query = query.where(Vehicle.is_simulated == is_simulated)

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.execute(
        query.order_by(Vehicle.created_at, Vehicle.id).offset(offset).limit(limit)
    ).all()
    return [(row[0], row[1]) for row in rows], total


def add(db: Session, vehicle: Vehicle) -> Vehicle:
    db.add(vehicle)
    db.flush()
    return vehicle


def upsert_ingest_vehicle(
    db: Session,
    *,
    anonymized_id: str,
    model: VehicleModel,
    software_version_id: uuid.UUID,
    is_simulated: bool,
) -> Vehicle:
    """Create the vehicle on first sight; otherwise move its current software version on.

    Used by telemetry ingest. Returns the stored row so the caller can compare `model` and
    `is_simulated` with what the trip claimed.
    """
    statement = insert(Vehicle).values(
        anonymized_vehicle_id=anonymized_id,
        model=model,
        software_version_id=software_version_id,
        is_simulated=is_simulated,
    )
    statement = statement.on_conflict_do_update(
        index_elements=[Vehicle.anonymized_vehicle_id],
        set_={
            "software_version_id": statement.excluded.software_version_id,
            "updated_at": func.now(),
        },
        # Only a vehicle of the same kind is touched; a mismatch is reported by the caller.
        where=(Vehicle.model == statement.excluded.model)
        & (Vehicle.is_simulated == statement.excluded.is_simulated),
    )
    db.execute(statement)
    vehicle = get_by_anonymized_id(db, anonymized_id)
    assert vehicle is not None  # inserted or already present
    db.refresh(vehicle)
    return vehicle
