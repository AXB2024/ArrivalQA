import logging
import uuid

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.enums import UserRole, VehicleModel
from app.core.errors import ConflictError, NotFoundError
from app.core.pagination import Page, PageParams
from app.modules.users.models import User
from app.modules.vehicles import repository
from app.modules.vehicles.anonymization import anonymize_vehicle_identifier
from app.modules.vehicles.models import Vehicle
from app.modules.vehicles.schemas import VehicleCreate, VehicleOut, VehicleUpdate

logger = logging.getLogger(__name__)


def _out(vehicle: Vehicle, software_version: str) -> VehicleOut:
    return VehicleOut(
        id=vehicle.id,
        anonymized_vehicle_id=vehicle.anonymized_vehicle_id,
        owner_id=vehicle.owner_id,
        model=vehicle.model,
        software_version=software_version,
        is_simulated=vehicle.is_simulated,
        created_at=vehicle.created_at,
        updated_at=vehicle.updated_at,
    )


def _not_found() -> NotFoundError:
    return NotFoundError("Vehicle not found.", code="VEHICLE_NOT_FOUND")


def register_vehicle(db: Session, owner: User, request: VehicleCreate) -> VehicleOut:
    """An owner registers their own (real) vehicle."""
    version_id = repository.get_or_create_software_version(
        db, request.software_version, is_simulated=False
    )
    vehicle = Vehicle(
        anonymized_vehicle_id=anonymize_vehicle_identifier(request.vehicle_identifier),
        owner_id=owner.id,
        model=request.model,
        software_version_id=version_id,
        is_simulated=False,
    )
    try:
        repository.add(db, vehicle)
        db.commit()
    except IntegrityError:
        # The unique anonymized id decides, so a second registration of the same VIN fails
        # even when both arrive at once.
        db.rollback()
        raise ConflictError(
            "This vehicle is already registered.", code="VEHICLE_ALREADY_REGISTERED"
        ) from None

    db.refresh(vehicle)
    logger.info("vehicle_registered", extra={"vehicle_id": str(vehicle.id)})
    return _out(vehicle, request.software_version)


def _visible_owner_filter(viewer: User) -> uuid.UUID | None:
    """Owners only ever see their own vehicles; engineers and managers see the whole fleet."""
    return viewer.id if viewer.role == UserRole.VEHICLE_OWNER else None


def list_vehicles(
    db: Session,
    viewer: User,
    *,
    model: VehicleModel | None,
    software_version: str | None,
    is_simulated: bool | None,
    params: PageParams,
) -> Page[VehicleOut]:
    rows, total = repository.list_vehicles(
        db,
        owner_id=_visible_owner_filter(viewer),
        model=model,
        software_version=software_version,
        is_simulated=is_simulated,
        offset=params.offset,
        limit=params.page_size,
    )
    return Page[VehicleOut](
        items=[_out(vehicle, version) for vehicle, version in rows],
        page=params.page,
        page_size=params.page_size,
        total=total,
    )


def get_vehicle_visible_to(db: Session, viewer: User, vehicle_id: uuid.UUID) -> VehicleOut:
    """Someone else's vehicle returns 404, not 403, so its existence isn't confirmed."""
    row = repository.get_with_version(db, vehicle_id)
    if row is None:
        raise _not_found()
    vehicle, version = row
    owner_filter = _visible_owner_filter(viewer)
    if owner_filter is not None and vehicle.owner_id != owner_filter:
        raise _not_found()
    return _out(vehicle, version)


def update_vehicle(
    db: Session, owner: User, vehicle_id: uuid.UUID, request: VehicleUpdate
) -> VehicleOut:
    """Only the owning user may change a vehicle; simulated vehicles have no owner."""
    row = repository.get_with_version(db, vehicle_id)
    if row is None or row[0].owner_id != owner.id:
        raise _not_found()
    vehicle, version = row

    if request.model is not None:
        vehicle.model = request.model
    if request.software_version is not None:
        vehicle.software_version_id = repository.get_or_create_software_version(
            db, request.software_version, is_simulated=False
        )
        version = request.software_version
    db.commit()
    db.refresh(vehicle)
    return _out(vehicle, version)
