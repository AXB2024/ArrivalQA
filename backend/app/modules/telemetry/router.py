from fastapi import APIRouter, Depends, Response, status

from app.api.deps import DbSession, require_ingest_key
from app.modules.telemetry import service
from app.modules.telemetry.schemas import TripIngest, TripIngestResult

router = APIRouter(prefix="/telemetry", tags=["telemetry"])


@router.post(
    "/trips",
    response_model=TripIngestResult,
    status_code=status.HTTP_201_CREATED,
    summary="Ingest one trip with all its telemetry events (X-Ingest-Key)",
    description=(
        "Safe to retry. Re-sending a trip with the same `external_trip_id` and the same "
        "content returns 200 with `created: false` and stores nothing new. The same id with "
        "different content returns 409 `TRIP_PAYLOAD_CONFLICT` and changes nothing."
    ),
    dependencies=[Depends(require_ingest_key)],
    responses={
        200: {"model": TripIngestResult, "description": "Already ingested; nothing changed"},
        401: {"description": "Missing or invalid ingest key"},
        409: {"description": "Different payload for this external_trip_id, or vehicle mismatch"},
        422: {"description": "Invalid payload or unknown destination"},
    },
)
def ingest_trip(payload: TripIngest, db: DbSession, response: Response) -> TripIngestResult:
    result = service.ingest_trip(db, payload)
    if not result.created:
        response.status_code = status.HTTP_200_OK
    return result
