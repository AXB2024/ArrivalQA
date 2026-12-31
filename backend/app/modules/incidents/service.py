"""Incident reporting, investigation and lifecycle.

Owners report incidents about their own vehicles; the validation engine opens incidents for
incorrect trip arrivals; engineers move incidents through their lifecycle. Every status
change writes a history row in the same transaction, and every edit is guarded by the
incident's `lock_version` (D-2.16).
"""

import logging
import uuid
from dataclasses import replace
from datetime import UTC, datetime

from geoalchemy2 import WKBElement
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.core.enums import (
    IncidentSource,
    IncidentStatus,
    ResolutionReason,
    UserRole,
)
from app.core.errors import AppError, ConflictError, NotFoundError
from app.core.geo import Coordinate, coordinate_ewkt, coordinate_from_wkb
from app.core.pagination import Page, PageParams
from app.modules.destinations import repository as destinations_repository
from app.modules.incidents import repository
from app.modules.incidents.models import Incident
from app.modules.incidents.repository import IncidentFilters, IncidentRow
from app.modules.incidents.schemas import (
    IncidentCreate,
    IncidentDetailOut,
    IncidentHistoryOut,
    IncidentOut,
    IncidentUpdate,
)
from app.modules.trips.models import Trip
from app.modules.users import repository as users_repository
from app.modules.users.models import User
from app.modules.validation import service as validation_service
from app.modules.validation.models import ArrivalValidation
from app.modules.vehicles.models import Vehicle

logger = logging.getLogger(__name__)

# Without a destination id, the report is matched to the destination nearest the intended
# arrival, if one is this close.
DESTINATION_SEARCH_M = 150.0

ENGINEER_ROLES = frozenset({UserRole.NAVIGATION_ENGINEER, UserRole.QA_ENGINEER})

# The incident lifecycle (FR-10). Resolving is possible from any open state (duplicates and
# expected behaviour are often clear early); `fixed` additionally needs pending_validation.
ALLOWED_TRANSITIONS: dict[IncidentStatus, frozenset[IncidentStatus]] = {
    IncidentStatus.REPORTED: frozenset(
        {IncidentStatus.UNDER_INVESTIGATION, IncidentStatus.RESOLVED}
    ),
    IncidentStatus.UNDER_INVESTIGATION: frozenset(
        {IncidentStatus.CONFIRMED, IncidentStatus.RESOLVED}
    ),
    IncidentStatus.CONFIRMED: frozenset(
        {
            IncidentStatus.PENDING_VALIDATION,
            IncidentStatus.UNDER_INVESTIGATION,
            IncidentStatus.RESOLVED,
        }
    ),
    IncidentStatus.PENDING_VALIDATION: frozenset(
        {IncidentStatus.RESOLVED, IncidentStatus.UNDER_INVESTIGATION}
    ),
    IncidentStatus.RESOLVED: frozenset({IncidentStatus.UNDER_INVESTIGATION}),
}


def _not_found() -> NotFoundError:
    return NotFoundError("Incident not found.", code="INCIDENT_NOT_FOUND")


def _invalid(message: str, code: str) -> AppError:
    return AppError(message, code=code, status_code=422)


def _point(value: WKBElement) -> Coordinate:
    coordinate = coordinate_from_wkb(value)
    assert coordinate is not None
    return coordinate


def _incident_out(row: IncidentRow) -> IncidentOut:
    incident = row.incident
    return IncidentOut(
        id=incident.id,
        source=incident.source,
        status=incident.status,
        category=incident.category,
        reporter_id=incident.reporter_id,
        assigned_to=incident.assigned_to,
        trip_id=incident.trip_id,
        vehicle_id=incident.vehicle_id,
        destination_id=incident.destination_id,
        intended_destination_text=incident.intended_destination_text,
        intended_arrival=_point(incident.intended_arrival),
        actual_arrival=_point(incident.actual_arrival),
        vehicle_model=incident.vehicle_model,
        software_version=row.software_version,
        occurred_at=incident.occurred_at,
        description=incident.description,
        resolution_reason=incident.resolution_reason,
        is_simulated=incident.is_simulated,
        lock_version=incident.lock_version,
        created_at=incident.created_at,
        updated_at=incident.updated_at,
    )


def _optional_validation(validation: ArrivalValidation | None) -> dict[str, object] | None:
    if validation is None:
        return None
    return validation_service.validation_out(validation).model_dump()


def _detail(db: Session, incident_id: uuid.UUID) -> IncidentDetailOut:
    row = repository.get_incident(db, incident_id)
    if row is None:
        raise _not_found()
    incident = row.incident
    history = [
        IncidentHistoryOut.model_validate(entry, from_attributes=True)
        for entry in repository.list_history(db, incident_id)
    ]
    validation = validation_service.current_for_incident(db, incident_id)
    trip_validation = (
        None
        if incident.trip_id is None
        else validation_service.current_for_trip(db, incident.trip_id)
    )
    return IncidentDetailOut.model_validate(
        _incident_out(row).model_dump()
        | {
            "history": history,
            "validation": _optional_validation(validation),
            "trip_validation": _optional_validation(trip_validation),
        }
    )


# --- Owner reports -----------------------------------------------------------------------


def _replay(existing: tuple[uuid.UUID, str | None], request_hash: str) -> uuid.UUID:
    incident_id, stored_hash = existing
    if stored_hash != request_hash:
        raise ConflictError(
            "This Idempotency-Key was already used for a different report.",
            code="IDEMPOTENCY_KEY_REUSED",
            details={"incident_id": str(incident_id)},
        )
    return incident_id


def _owned_vehicle(db: Session, owner: User, vehicle_id: uuid.UUID) -> Vehicle:
    vehicle = db.get(Vehicle, vehicle_id)
    if vehicle is None or vehicle.owner_id != owner.id:
        raise NotFoundError("Vehicle not found.", code="VEHICLE_NOT_FOUND")
    return vehicle


def _report_trip(db: Session, vehicle: Vehicle, trip_id: uuid.UUID | None) -> Trip | None:
    if trip_id is None:
        return None
    trip = db.get(Trip, trip_id)
    if trip is None or trip.vehicle_id != vehicle.id:
        raise NotFoundError("Trip not found.", code="TRIP_NOT_FOUND")
    return trip


def _report_destination(
    db: Session, payload: IncidentCreate, trip: Trip | None
) -> uuid.UUID | None:
    if payload.destination_id is not None:
        if not destinations_repository.destination_exists(db, payload.destination_id):
            raise _invalid(
                "destination_id does not match a known destination.", "UNKNOWN_DESTINATION"
            )
        return payload.destination_id
    if trip is not None and trip.requested_destination_id is not None:
        return trip.requested_destination_id
    return destinations_repository.nearest_destination(
        db, payload.intended_arrival, DESTINATION_SEARCH_M
    )


def report_incident(
    db: Session, owner: User, payload: IncidentCreate, idempotency_key: str | None
) -> tuple[IncidentDetailOut, bool]:
    """Returns the incident and whether it was created (False for a replayed request)."""
    request_hash = payload.request_hash()
    if idempotency_key is not None:
        existing = repository.find_by_request(db, owner.id, idempotency_key)
        if existing is not None:
            return _detail(db, _replay(existing, request_hash)), False

    vehicle = _owned_vehicle(db, owner, payload.vehicle_id)
    trip = _report_trip(db, vehicle, payload.trip_id)
    incident_id = repository.insert_report(
        db,
        {
            "source": IncidentSource.OWNER_REPORT,
            "reporter_id": owner.id,
            "client_request_id": idempotency_key,
            "request_hash": request_hash if idempotency_key is not None else None,
            "trip_id": None if trip is None else trip.id,
            "vehicle_id": vehicle.id,
            "destination_id": _report_destination(db, payload, trip),
            "intended_destination_text": payload.intended_destination_text,
            "intended_arrival": coordinate_ewkt(payload.intended_arrival),
            "actual_arrival": coordinate_ewkt(payload.actual_arrival),
            "vehicle_model": vehicle.model,
            "software_version_id": (
                trip.software_version_id if trip is not None else vehicle.software_version_id
            ),
            "occurred_at": payload.occurred_at,
            "description": payload.description,
            "category": payload.category,
            "is_simulated": vehicle.is_simulated,
        },
    )
    if incident_id is None:
        # A concurrent request with the same key won; answer as for a replay.
        db.rollback()
        assert idempotency_key is not None
        existing = repository.find_by_request(db, owner.id, idempotency_key)
        assert existing is not None
        return _detail(db, _replay(existing, request_hash)), False

    repository.add_history(
        db,
        incident_id,
        from_status=None,
        to_status=IncidentStatus.REPORTED,
        changed_by=owner.id,
        note="Reported by the vehicle owner.",
    )
    incident = repository.get_model(db, incident_id)
    assert incident is not None
    validation = validation_service.run_for_incident(db, incident, trip).validation
    db.commit()
    logger.info(
        "incident_reported",
        extra={"incident_id": str(incident_id), "validation_outcome": validation.outcome.value},
    )
    return _detail(db, incident_id), True


# --- Auto-detection ----------------------------------------------------------------------


def open_auto_incident(
    db: Session, trip_id: uuid.UUID, validation: ArrivalValidation
) -> tuple[uuid.UUID, bool]:
    """Open the auto-detected incident for an incorrect trip arrival, once per trip.

    Returns (incident id, created). Doesn't commit: it runs in the caller's transaction.
    """
    existing = repository.find_auto_detected(db, trip_id)
    if existing is not None:
        return existing, False
    trip = db.get(Trip, trip_id)
    vehicle = None if trip is None else db.get(Vehicle, trip.vehicle_id)
    assert trip is not None and vehicle is not None
    assert trip.actual_arrival is not None and validation.inferred_category is not None

    intended = trip.requested_point
    if trip.requested_destination_id is not None:
        primary = destinations_repository.primary_point(db, trip.requested_destination_id)
        if primary is not None:
            intended = primary.location
    ended = trip.ended_at or trip.started_at
    values = {
        "source": IncidentSource.AUTO_DETECTED,
        "trip_id": trip.id,
        "vehicle_id": trip.vehicle_id,
        "destination_id": trip.requested_destination_id,
        "intended_destination_text": trip.requested_destination_text,
        "intended_arrival": coordinate_ewkt(_point(intended)),
        "actual_arrival": coordinate_ewkt(_point(trip.actual_arrival)),
        "vehicle_model": vehicle.model,
        "software_version_id": trip.software_version_id,
        # A device clock running ahead must not trip the occurred-not-in-future rule.
        "occurred_at": min(ended, datetime.now(UTC)),
        "description": validation.explanation[:4000],
        "category": validation.inferred_category,
        "is_simulated": trip.is_simulated,
    }
    incident_id = repository.insert_auto_detected(db, values)
    if incident_id is None:  # another transaction opened it first
        found = repository.find_auto_detected(db, trip_id)
        assert found is not None
        return found, False
    repository.add_history(
        db,
        incident_id,
        from_status=None,
        to_status=IncidentStatus.REPORTED,
        changed_by=None,
        note=(
            f"Auto-detected by arrival validation engine {validation.engine_version} "
            f"({validation.reason_code}, validation {validation.id})."
        ),
    )
    logger.info(
        "incident_auto_detected",
        extra={"incident_id": str(incident_id), "trip_id": str(trip_id)},
    )
    return incident_id, True


# --- Reading -----------------------------------------------------------------------------


def _owner_scope(viewer: User) -> uuid.UUID | None:
    """Owners see the incidents they reported and those detected on their own vehicles;
    engineers and managers see all (D-5.28)."""
    return viewer.id if viewer.role == UserRole.VEHICLE_OWNER else None


def list_incidents(
    db: Session, viewer: User, filters: IncidentFilters, params: PageParams
) -> Page[IncidentOut]:
    scoped = replace(filters, visible_to_owner=_owner_scope(viewer))
    rows, total = repository.list_incidents(
        db, scoped, offset=params.offset, limit=params.page_size
    )
    return Page[IncidentOut](
        items=[_incident_out(row) for row in rows],
        page=params.page,
        page_size=params.page_size,
        total=total,
    )


def get_incident(db: Session, viewer: User, incident_id: uuid.UUID) -> IncidentDetailOut:
    owner = _owner_scope(viewer)
    # Someone else's incident returns 404, not 403, so its existence isn't confirmed.
    if owner is not None and not repository.is_visible_to_owner(db, incident_id, owner):
        raise _not_found()
    return _detail(db, incident_id)


# --- Engineer updates --------------------------------------------------------------------


def _version_conflict(current: int) -> ConflictError:
    return ConflictError(
        "The incident was changed by someone else; reload it and try again.",
        code="INCIDENT_VERSION_CONFLICT",
        details={"current_lock_version": current},
    )


def _check_assignee(db: Session, user_id: uuid.UUID) -> None:
    assignee = users_repository.get_by_id(db, user_id)
    if assignee is None or not assignee.is_active or assignee.role not in ENGINEER_ROLES:
        raise _invalid(
            "assigned_to must be an active navigation or QA engineer.", "INVALID_ASSIGNEE"
        )


def _apply_status(incident: Incident, payload: IncidentUpdate) -> IncidentStatus | None:
    """Apply a requested status change; returns the previous status, or None if the
    status doesn't change."""
    target = payload.status
    if target is None:
        if payload.resolution_reason is not None:
            raise _invalid(
                "resolution_reason can only be sent when resolving.",
                "RESOLUTION_REASON_NOT_ALLOWED",
            )
        if payload.note is not None:
            raise _invalid(
                "A note is recorded with a status change; send a status too.",
                "NOTE_REQUIRES_STATUS_CHANGE",
            )
        return None

    current = incident.status
    allowed = ALLOWED_TRANSITIONS[current]
    if target not in allowed:
        raise ConflictError(
            f"An incident that is {current.value} can't move to {target.value}.",
            code="INVALID_STATUS_TRANSITION",
            details={
                "from": current.value,
                "to": target.value,
                "allowed": sorted(status.value for status in allowed),
            },
        )
    if target == IncidentStatus.RESOLVED:
        if payload.resolution_reason is None:
            raise _invalid("Resolving needs a resolution_reason.", "RESOLUTION_REASON_REQUIRED")
        if (
            payload.resolution_reason == ResolutionReason.FIXED
            and current != IncidentStatus.PENDING_VALIDATION
        ):
            raise ConflictError(
                "Only an incident pending validation can be resolved as fixed.",
                code="INVALID_STATUS_TRANSITION",
                details={"from": current.value, "to": target.value, "allowed": []},
            )
        incident.resolution_reason = payload.resolution_reason
    else:
        if payload.resolution_reason is not None:
            raise _invalid(
                "resolution_reason can only be sent when resolving.",
                "RESOLUTION_REASON_NOT_ALLOWED",
            )
        incident.resolution_reason = None  # reopening clears it (D-2.32)
    incident.status = target
    return current


def update_incident(
    db: Session, engineer: User, incident_id: uuid.UUID, payload: IncidentUpdate
) -> IncidentDetailOut:
    incident = repository.get_model(db, incident_id)
    if incident is None:
        raise _not_found()
    if payload.lock_version != incident.lock_version:
        raise _version_conflict(incident.lock_version)
    if payload.model_fields_set <= {"lock_version"}:
        raise _invalid("Send at least one change.", "NO_CHANGES")

    if "assigned_to" in payload.model_fields_set:
        if payload.assigned_to is not None:
            _check_assignee(db, payload.assigned_to)
        incident.assigned_to = payload.assigned_to
    previous = _apply_status(incident, payload)
    try:
        # The UPDATE carries "AND lock_version = <read version>"; a writer that got there
        # between our read and this flush makes it match no row.
        db.flush()
    except StaleDataError:
        db.rollback()
        current = repository.get_model(db, incident_id)
        raise _version_conflict(current.lock_version if current else 0) from None

    if previous is not None:
        repository.add_history(
            db,
            incident_id,
            from_status=previous,
            to_status=incident.status,
            changed_by=engineer.id,
            note=payload.note,
        )
    db.commit()
    logger.info(
        "incident_updated",
        extra={"incident_id": str(incident_id), "status": incident.status.value},
    )
    return _detail(db, incident_id)
