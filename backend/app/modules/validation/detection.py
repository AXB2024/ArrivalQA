"""Automatic detection: validate a trip and open an incident when it arrived incorrectly.

Kept apart from validation/service.py because incident reporting itself calls the
validation service; putting this here keeps the two modules free of an import cycle.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.enums import ValidationOutcome
from app.modules.incidents import repository as incidents_repository
from app.modules.incidents import service as incidents_service
from app.modules.trips import service as trips_service
from app.modules.users.models import User
from app.modules.validation import service as validation_service
from app.modules.validation.models import ArrivalValidation
from app.modules.validation.schemas import TripValidationRun
from app.modules.validation.thresholds import (
    DEFAULT_THRESHOLDS,
    ENGINE_VERSION,
    ValidationThresholds,
)


@dataclass(frozen=True)
class Detection:
    validation: ArrivalValidation
    created: bool
    incident_id: uuid.UUID | None


def _is_detection_run(validation: ArrivalValidation) -> bool:
    """Only the default thresholds open incidents: an engineer trying other thresholds is
    experimenting, not reporting failures."""
    return (
        validation.engine_version == ENGINE_VERSION
        and validation.thresholds_hash == DEFAULT_THRESHOLDS.digest()
    )


def validate_and_detect(
    db: Session, trip_id: uuid.UUID, thresholds: ValidationThresholds = DEFAULT_THRESHOLDS
) -> Detection:
    """Doesn't commit: runs in the caller's transaction."""
    run = validation_service.run_for_trip(db, trip_id, thresholds)
    incident_id = None
    if run.validation.outcome == ValidationOutcome.INCORRECT and _is_detection_run(
        run.validation
    ):
        incident_id, _ = incidents_service.open_auto_incident(db, trip_id, run.validation)
    else:
        incident_id = incidents_repository.find_auto_detected(db, trip_id)
    return Detection(run.validation, run.created, incident_id)


def revalidate_trip(
    db: Session, viewer: User, trip_id: uuid.UUID, thresholds: ValidationThresholds
) -> TripValidationRun:
    trips_service.visible_trip(db, viewer, trip_id)
    detection = validate_and_detect(db, trip_id, thresholds)
    db.commit()
    return TripValidationRun(
        validation=validation_service.validation_out(detection.validation),
        created=detection.created,
        incident_id=detection.incident_id,
    )


def current_summary(
    db: Session, trip_id: uuid.UUID
) -> tuple[ArrivalValidation | None, uuid.UUID | None]:
    """The trip's current verdict and its auto-detected incident, if any."""
    return (
        validation_service.current_for_trip(db, trip_id),
        incidents_repository.find_auto_detected(db, trip_id),
    )
