import uuid
from collections.abc import Sequence

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.geo import coordinate_ewkt
from app.modules.telemetry.models import TelemetryEvent
from app.modules.telemetry.schemas import TelemetryEventIn

# PostgreSQL allows at most 65,535 bind parameters per statement; 8 columns x 2,000 rows
# stays well under it.
_EVENT_BATCH_SIZE = 2_000


def insert_events(db: Session, trip_id: uuid.UUID, events: Sequence[TelemetryEventIn]) -> int:
    """Insert events, skipping any (trip_id, sequence_no) already stored.

    Returns how many rows were actually added, counted from RETURNING: the driver's
    rowcount is -1 for batched INSERT … ON CONFLICT DO NOTHING (D-2.27).
    """
    inserted = 0
    for start in range(0, len(events), _EVENT_BATCH_SIZE):
        batch = events[start : start + _EVENT_BATCH_SIZE]
        rows = [
            {
                "trip_id": trip_id,
                "sequence_no": event.sequence_no,
                "recorded_at": event.recorded_at,
                "event_type": event.event_type,
                "location": coordinate_ewkt(event.location),
                "speed_mps": event.speed_mps,
                "heading_deg": event.heading_deg,
                "accuracy_m": event.accuracy_m,
            }
            for event in batch
        ]
        statement = (
            insert(TelemetryEvent)
            .values(rows)
            .on_conflict_do_nothing(
                index_elements=[TelemetryEvent.trip_id, TelemetryEvent.sequence_no]
            )
            .returning(TelemetryEvent.id)
        )
        inserted += len(db.execute(statement).scalars().all())
    return inserted
