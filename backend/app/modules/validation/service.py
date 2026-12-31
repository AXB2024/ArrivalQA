"""Run the arrival validation engine on a trip or an owner's report and store the verdict.

`run_for_trip` and `run_for_incident` don't commit: they run inside the caller's
transaction (ingest, incident reporting, re-validation), so a verdict and the rows it
belongs with are written together or not at all.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from app.core.enums import SimulationLabel, ValidationOutcome, ValidationSubject
from app.core.errors import NotFoundError
from app.core.geo import coordinate_from_wkb
from app.core.pagination import Page, PageParams
from app.modules.incidents.models import Incident
from app.modules.trips import service as trips_service
from app.modules.trips.models import Trip
from app.modules.users.models import User
from app.modules.validation import repository
from app.modules.validation.engine import Verdict, evaluate
from app.modules.validation.facts import ValidationInput, gather_facts
from app.modules.validation.models import ArrivalValidation
from app.modules.validation.repository import ValidationFilters, ValidationRow
from app.modules.validation.schemas import (
    AgreementCell,
    SimulationAgreementOut,
    ThresholdsOut,
    ValidationListItem,
    ValidationOut,
)
from app.modules.validation.thresholds import (
    DEFAULT_THRESHOLDS,
    ENGINE_VERSION,
    ValidationThresholds,
)

# The verdict each simulator label intends (D-4.18).
EXPECTED_OUTCOME: dict[SimulationLabel, ValidationOutcome] = {
    SimulationLabel.SUCCESS: ValidationOutcome.SUCCESS,
    SimulationLabel.ALTERNATE_ARRIVAL: ValidationOutcome.ACCEPTABLE_ALTERNATE,
    SimulationLabel.INCORRECT_ARRIVAL: ValidationOutcome.INCORRECT,
    SimulationLabel.RECURRING_FAILURE: ValidationOutcome.INCORRECT,
    SimulationLabel.REGRESSION: ValidationOutcome.INCORRECT,
    SimulationLabel.INSUFFICIENT_DATA: ValidationOutcome.UNKNOWN,
}


@dataclass(frozen=True)
class RunResult:
    validation: ArrivalValidation
    created: bool


def _not_found() -> NotFoundError:
    return NotFoundError("Validation not found.", code="VALIDATION_NOT_FOUND")


def trip_input(trip: Trip) -> ValidationInput:
    return ValidationInput(
        destination_id=trip.requested_destination_id,
        actual=coordinate_from_wkb(trip.actual_arrival),
        planned=coordinate_from_wkb(trip.planned_endpoint),
        requested=coordinate_from_wkb(trip.requested_point),
        arrival_accuracy_m=trip.arrival_accuracy_m,
        trip_status=trip.status,
    )


def incident_input(incident: Incident, trip: Trip | None) -> ValidationInput:
    """An owner's report: their stated arrival, judged against the destination. The planned
    endpoint comes from the linked trip, if there is one."""
    return ValidationInput(
        destination_id=incident.destination_id,
        actual=coordinate_from_wkb(incident.actual_arrival),
        planned=None if trip is None else coordinate_from_wkb(trip.planned_endpoint),
        requested=coordinate_from_wkb(incident.intended_arrival),
    )


def _store(
    db: Session,
    subject: ValidationSubject,
    subject_id: uuid.UUID,
    destination_id: uuid.UUID | None,
    verdict: Verdict,
    thresholds: ValidationThresholds,
    facts_hash: str,
) -> ArrivalValidation:
    values = {
        "subject_type": subject,
        "trip_id": subject_id if subject == ValidationSubject.TRIP else None,
        "incident_id": subject_id if subject == ValidationSubject.INCIDENT else None,
        "destination_id": destination_id,
        "outcome": verdict.outcome,
        "reason_code": verdict.reason.value,
        "explanation": verdict.explanation,
        "matched_arrival_point_id": verdict.matched_point.id if verdict.matched_point else None,
        "inferred_category": verdict.inferred_category,
        "attribution": verdict.attribution,
        "metrics": verdict.metrics,
        "thresholds": thresholds.model_dump(mode="json"),
        "engine_version": ENGINE_VERSION,
        "thresholds_hash": thresholds.digest(),
        "facts_hash": facts_hash,
        "is_current": False,
        "is_latest_run": False,  # make_current sets both flags
    }
    validation_id = repository.insert_run(db, subject, values)
    # The subject row is locked, so no concurrent run can have inserted the same key.
    assert validation_id is not None
    validation = repository.get(db, validation_id)
    assert validation is not None
    repository.make_current(db, validation, subject)
    return validation


def _run(
    db: Session,
    subject: ValidationSubject,
    subject_id: uuid.UUID,
    data: ValidationInput,
    thresholds: ValidationThresholds,
) -> RunResult:
    facts = gather_facts(db, data, thresholds)
    facts_hash = facts.digest()
    existing = repository.find_run(
        db,
        subject,
        subject_id,
        engine_version=ENGINE_VERSION,
        thresholds_hash=thresholds.digest(),
        facts_hash=facts_hash,
    )
    if existing is not None:
        # Same engine, thresholds and facts: the verdict is deterministic, so reuse it.
        repository.make_current(db, existing, subject)
        return RunResult(existing, created=False)
    verdict = evaluate(facts, thresholds)
    # An id that matches no destination is kept out of the foreign key.
    destination_id = data.destination_id if facts.destination_name is not None else None
    return RunResult(
        _store(db, subject, subject_id, destination_id, verdict, thresholds, facts_hash),
        created=True,
    )


def run_for_trip(
    db: Session, trip_id: uuid.UUID, thresholds: ValidationThresholds = DEFAULT_THRESHOLDS
) -> RunResult:
    trip = repository.lock_trip(db, trip_id)
    if trip is None:
        raise NotFoundError("Trip not found.", code="TRIP_NOT_FOUND")
    return _run(db, ValidationSubject.TRIP, trip.id, trip_input(trip), thresholds)


def outdated_trips(
    db: Session,
    *,
    after: tuple[datetime, uuid.UUID] | None,
    limit: int,
    thresholds: ValidationThresholds = DEFAULT_THRESHOLDS,
) -> tuple[list[uuid.UUID], tuple[datetime, uuid.UUID] | None]:
    """Look at the next `limit` trips after the cursor. Returns those without a verdict for
    this engine version, these thresholds and today's destination data, and the next cursor
    (None when there are no more trips)."""
    rows = repository.trips_with_latest_facts(
        db,
        engine_version=ENGINE_VERSION,
        thresholds_hash=thresholds.digest(),
        after=after,
        limit=limit,
    )
    outdated = [
        trip.id
        for trip, facts_hash in rows
        if facts_hash is None
        or facts_hash != gather_facts(db, trip_input(trip), thresholds).digest()
    ]
    cursor = (rows[-1][0].started_at, rows[-1][0].id) if rows else None
    return outdated, cursor


def run_for_incident(
    db: Session,
    incident: Incident,
    trip: Trip | None,
    thresholds: ValidationThresholds = DEFAULT_THRESHOLDS,
) -> RunResult:
    repository.lock_incident(db, incident.id)
    return _run(
        db, ValidationSubject.INCIDENT, incident.id, incident_input(incident, trip), thresholds
    )


def validation_out(validation: ArrivalValidation) -> ValidationOut:
    return ValidationOut.model_validate(validation, from_attributes=True)


def current_for_trip(db: Session, trip_id: uuid.UUID) -> ArrivalValidation | None:
    return repository.current(db, ValidationSubject.TRIP, trip_id)


def current_for_incident(db: Session, incident_id: uuid.UUID) -> ArrivalValidation | None:
    return repository.current(db, ValidationSubject.INCIDENT, incident_id)


def get_trip_validation(db: Session, viewer: User, trip_id: uuid.UUID) -> ValidationOut:
    trips_service.visible_trip(db, viewer, trip_id)
    validation = current_for_trip(db, trip_id)
    if validation is None:
        raise _not_found()
    return validation_out(validation)


def get_validation(db: Session, validation_id: uuid.UUID) -> ValidationOut:
    validation = repository.get(db, validation_id)
    if validation is None:
        raise _not_found()
    return validation_out(validation)


def _list_item(row: ValidationRow) -> ValidationListItem:
    return ValidationListItem.model_validate(
        validation_out(row.validation).model_dump()
        | {
            "external_trip_id": row.external_trip_id,
            "simulation_label": row.simulation_label,
            "is_simulated": row.is_simulated,
        }
    )


def list_validations(
    db: Session, filters: ValidationFilters, params: PageParams
) -> Page[ValidationListItem]:
    rows, total = repository.list_current(
        db, filters, offset=params.offset, limit=params.page_size
    )
    return Page[ValidationListItem](
        items=[_list_item(row) for row in rows],
        page=params.page,
        page_size=params.page_size,
        total=total,
    )


def default_thresholds() -> ThresholdsOut:
    return ThresholdsOut(
        engine_version=ENGINE_VERSION,
        thresholds=DEFAULT_THRESHOLDS,
        thresholds_hash=DEFAULT_THRESHOLDS.digest(),
    )


def simulation_agreement(
    db: Session, thresholds: ValidationThresholds = DEFAULT_THRESHOLDS
) -> SimulationAgreementOut:
    digest = thresholds.digest()
    rows = repository.simulation_agreement(
        db, engine_version=ENGINE_VERSION, thresholds_hash=digest
    )
    cells = [
        AgreementCell(
            simulation_label=label,
            expected_outcome=EXPECTED_OUTCOME[label],
            outcome=outcome,
            count=count,
            agrees=EXPECTED_OUTCOME[label] == outcome,
        )
        for label, outcome, count in rows
    ]
    total = sum(cell.count for cell in cells)
    agreeing = sum(cell.count for cell in cells if cell.agrees)
    return SimulationAgreementOut(
        engine_version=ENGINE_VERSION,
        thresholds_hash=digest,
        total=total,
        agreeing=agreeing,
        agreement_rate=round(agreeing / total, 4) if total else None,
        cells=cells,
    )
