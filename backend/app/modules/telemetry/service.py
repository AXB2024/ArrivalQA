"""Telemetry ingest: store one trip and its events exactly once, however often it is sent."""

import logging
import uuid

from sqlalchemy.orm import Session

from app.core.errors import AppError, ConflictError
from app.core.geo import coordinate_ewkt
from app.modules.destinations.repository import destination_exists
from app.modules.telemetry import repository as events_repository
from app.modules.telemetry.schemas import TripIngest, TripIngestResult
from app.modules.trips import repository as trips_repository
from app.modules.validation import detection
from app.modules.vehicles import repository as vehicles_repository
from app.modules.vehicles.anonymization import anonymize_vehicle_identifier

logger = logging.getLogger(__name__)


def _replay_result(
    db: Session, payload: TripIngest, payload_hash: str, existing: tuple[uuid.UUID, str]
) -> TripIngestResult:
    trip_id, stored_hash = existing
    if stored_hash != payload_hash:
        raise ConflictError(
            "A different trip with this external_trip_id was already ingested.",
            code="TRIP_PAYLOAD_CONFLICT",
            details={"trip_id": str(trip_id)},
        )
    logger.info("trip_ingest_replayed", extra={"trip_id": str(trip_id)})
    validation, incident_id = detection.current_summary(db, trip_id)
    return TripIngestResult(
        trip_id=trip_id,
        external_trip_id=payload.external_trip_id,
        created=False,
        events_received=len(payload.events),
        events_inserted=0,
        validation_outcome=None if validation is None else validation.outcome,
        validation_reason=None if validation is None else validation.reason_code,
        incident_id=incident_id,
    )


def ingest_trip(db: Session, payload: TripIngest) -> TripIngestResult:
    payload_hash = payload.payload_hash()

    existing = trips_repository.find_existing(db, payload.external_trip_id)
    if existing is not None:
        return _replay_result(db, payload, payload_hash, existing)

    if payload.requested_destination_id is not None and not destination_exists(
        db, payload.requested_destination_id
    ):
        raise AppError(
            "requested_destination_id does not match a known destination.",
            code="UNKNOWN_DESTINATION",
            status_code=422,
        )

    version_id = vehicles_repository.get_or_create_software_version(
        db, payload.software_version, is_simulated=payload.is_simulated
    )
    vehicle = vehicles_repository.upsert_ingest_vehicle(
        db,
        anonymized_id=anonymize_vehicle_identifier(payload.vehicle.vehicle_identifier),
        model=payload.vehicle.model,
        software_version_id=version_id,
        is_simulated=payload.is_simulated,
    )
    if vehicle.model != payload.vehicle.model or vehicle.is_simulated != payload.is_simulated:
        db.rollback()
        # A simulated trip must never be attached to a real car, or the reverse (D-2.21).
        raise ConflictError(
            "The trip's vehicle model or is_simulated flag doesn't match the stored vehicle.",
            code="VEHICLE_MISMATCH",
        )

    trip_id = trips_repository.insert_if_new(
        db,
        {
            "external_trip_id": payload.external_trip_id,
            "payload_hash": payload_hash,
            "vehicle_id": vehicle.id,
            "software_version_id": version_id,
            "origin": coordinate_ewkt(payload.origin),
            "requested_destination_id": payload.requested_destination_id,
            "requested_destination_text": payload.requested_destination_text,
            "requested_point": coordinate_ewkt(payload.requested_point),
            "planned_endpoint": (
                coordinate_ewkt(payload.planned_endpoint) if payload.planned_endpoint else None
            ),
            "actual_arrival": (
                coordinate_ewkt(payload.actual_arrival) if payload.actual_arrival else None
            ),
            "arrival_accuracy_m": payload.arrival_accuracy_m,
            "started_at": payload.started_at,
            "ended_at": payload.ended_at,
            "status": payload.status,
            "is_simulated": payload.is_simulated,
            "simulation_label": payload.simulation_label,
        },
    )
    if trip_id is None:
        # Another request inserted this trip between our lookup and our insert. Its row is
        # committed by now (ON CONFLICT waited for it), so answer as for a replay.
        db.rollback()
        existing = trips_repository.find_existing(db, payload.external_trip_id)
        assert existing is not None
        return _replay_result(db, payload, payload_hash, existing)

    inserted = events_repository.insert_events(db, trip_id, payload.events)
    # Validated in the same transaction: a stored trip always has its verdict, and an
    # incorrect arrival always has its incident (automatic detection).
    detected = detection.validate_and_detect(db, trip_id)
    db.commit()

    logger.info(
        "trip_ingested",
        extra={
            "trip_id": str(trip_id),
            "events_received": len(payload.events),
            "events_inserted": inserted,
            "validation_outcome": detected.validation.outcome.value,
        },
    )
    return TripIngestResult(
        trip_id=trip_id,
        external_trip_id=payload.external_trip_id,
        created=True,
        events_received=len(payload.events),
        events_inserted=inserted,
        validation_outcome=detected.validation.outcome,
        validation_reason=detected.validation.reason_code,
        incident_id=detected.incident_id,
    )
