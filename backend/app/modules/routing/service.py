"""Routing configurations, route computation and trip replay (FR-06).

A replay recomputes a trip's route from its stored origin to its requested point with a
chosen routing configuration and stores the result as a route computation, kept apart
from the trip's recorded GPS track. Successful computations are reused for identical
requests (same configuration, engine and map version, endpoints and trip).
"""

import hashlib
import json
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import status
from sqlalchemy.orm import Session

from app.core.enums import RouteComputationStatus, RoutingEngine
from app.core.errors import AppError, ConflictError, NotFoundError, ServiceUnavailableError
from app.core.geo import Coordinate, coordinate_ewkt, coordinate_from_wkb, linestring_ewkt
from app.core.geojson import line_from_geojson
from app.core.pagination import Page, PageParams
from app.modules.routing import engines, repository
from app.modules.routing.engines import RouteRequest, RouteResult
from app.modules.routing.models import RoutingConfiguration
from app.modules.routing.repository import ComputationRow
from app.modules.routing.schemas import (
    ConfigurationRef,
    ReplayOut,
    ReplayRequest,
    RouteComputationOut,
    RoutingConfigurationCreate,
    RoutingConfigurationOut,
    StopAssessment,
)
from app.modules.routing.stops import STOP_MODEL_VERSION, modelled_stop
from app.modules.trips import service as trips_service
from app.modules.users.models import User
from app.modules.validation.engine import Verdict, evaluate
from app.modules.validation.facts import PointSource, ValidationInput, gather_facts
from app.modules.validation.thresholds import DEFAULT_THRESHOLDS, ValidationThresholds

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Computed:
    computation_id: uuid.UUID
    status: RouteComputationStatus
    created: bool
    stop: Coordinate | None
    error_detail: str | None


# ---------------------------------------------------------------- configurations


def _config_not_found() -> NotFoundError:
    return NotFoundError("Routing configuration not found.", code="ROUTING_CONFIGURATION_NOT_FOUND")


def unknown_config(field: str) -> AppError:
    return AppError(
        "Routing configuration not found.",
        code="UNKNOWN_ROUTING_CONFIGURATION",
        status_code=422,
        details={"field": field},
    )


def config_ref(config: RoutingConfiguration) -> ConfigurationRef:
    return ConfigurationRef(
        id=config.id, name=config.name, version=config.version, engine=config.engine
    )


def _config_out(config: RoutingConfiguration) -> RoutingConfigurationOut:
    description = None
    if config.fixture_ref is not None:
        try:
            description = engines.load_fixture(config.fixture_ref).description
        except (OSError, ValueError, KeyError, TypeError):
            description = None
    return RoutingConfigurationOut(
        id=config.id,
        name=config.name,
        version=config.version,
        engine=config.engine,
        costing=config.costing,
        costing_options=config.costing_options,
        preferred_side=config.preferred_side,
        fixture_ref=config.fixture_ref,
        fixture_description=description,
        map_data_version=config.map_data_version,
        engine_version=config.engine_version,
        config_hash=config.config_hash,
        created_by=config.created_by,
        created_at=config.created_at,
    )


def create_config(
    db: Session, user: User | None, body: RoutingConfigurationCreate
) -> tuple[RoutingConfigurationOut, bool]:
    """Create a configuration. Returns (configuration, created); an identical request
    (same name, version and routing) returns the existing one with created False."""
    if body.fixture_ref is not None and body.fixture_ref not in engines.available_fixtures():
        raise AppError(
            "No fixture file with that name.",
            code="UNKNOWN_FIXTURE",
            status_code=422,
            details={"available": engines.available_fixtures()},
        )
    digest = body.config_hash()
    values = body.model_dump(mode="json") | {
        "config_hash": digest,
        "created_by": None if user is None else user.id,
    }
    config_id = repository.insert_config(db, values)
    if config_id is None:
        clash = repository.find_config_clash(
            db, name=body.name, version=body.version, config_hash=digest
        )
        assert clash is not None
        if clash.config_hash == digest and (clash.name, clash.version) == (
            body.name,
            body.version,
        ):
            return _config_out(clash), False
        raise ConflictError(
            "A routing configuration with this name and version, or with the same "
            "routing settings, already exists.",
            code="ROUTING_CONFIGURATION_EXISTS",
            details={"existing_id": str(clash.id)},
        )
    db.commit()
    config = repository.get_config(db, config_id)
    assert config is not None
    logger.info("routing_configuration_created", extra={"configuration_id": str(config_id)})
    return _config_out(config), True


def list_configs(
    db: Session, params: PageParams, engine: RoutingEngine | None
) -> Page[RoutingConfigurationOut]:
    rows, total = repository.list_configs(
        db, engine=engine, offset=params.offset, limit=params.page_size
    )
    return Page[RoutingConfigurationOut](
        items=[_config_out(row) for row in rows],
        page=params.page,
        page_size=params.page_size,
        total=total,
    )


def get_config(db: Session, config_id: uuid.UUID) -> RoutingConfigurationOut:
    config = repository.get_config(db, config_id)
    if config is None:
        raise _config_not_found()
    return _config_out(config)


# ---------------------------------------------------------------- computing routes


def request_hash(
    config: RoutingConfiguration,
    engine_version: str | None,
    map_data_version: str | None,
    request: RouteRequest,
    trip_id: uuid.UUID | None,
) -> str:
    inputs: dict[str, object] = {
        "config": config.config_hash,
        "engine_version": engine_version,
        "map_data_version": map_data_version,
        "origin": [request.origin.lon, request.origin.lat],
        "destination": [request.destination.lon, request.destination.lat],
        "destination_id": None
        if request.destination_id is None
        else str(request.destination_id),
        "trip_id": None if trip_id is None else str(trip_id),
    }
    if config.engine == RoutingEngine.VALHALLA:  # fixture stops don't use the model
        inputs["stop_model"] = STOP_MODEL_VERSION
    canonical = json.dumps(inputs, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def compute_route(
    db: Session,
    config: RoutingConfiguration,
    request: RouteRequest,
    *,
    trip_id: uuid.UUID | None = None,
) -> Computed:
    """Compute (or reuse) a route and store it. Doesn't commit: the caller's transaction
    decides. Failed attempts are stored too, so engine outages leave a record."""
    client = engines.client_for(config)
    info = client.info()
    digest = request_hash(config, info.engine_version, info.map_data_version, request, trip_id)
    if info.available:
        existing = repository.find_ok_computation_id(db, digest)
        if existing is not None:
            return _reused(db, existing)
        result = client.route(request)
    else:
        result = RouteResult(RouteComputationStatus.ENGINE_UNAVAILABLE, error_detail=info.error)

    ok = result.status == RouteComputationStatus.OK
    endpoint = result.endpoint
    values = {
        "trip_id": trip_id,
        "routing_configuration_id": config.id,
        "origin": coordinate_ewkt(request.origin),
        "destination": coordinate_ewkt(request.destination),
        "request_hash": digest,
        "status": result.status,
        "geometry": linestring_ewkt(result.coordinates) if ok else None,
        "endpoint": None
        if endpoint is None
        else coordinate_ewkt(Coordinate(lon=endpoint[0], lat=endpoint[1])),
        "distance_m": result.distance_m,
        "duration_s": result.duration_s,
        "map_data_version": info.map_data_version,
        "engine_version": info.engine_version,
        "error_detail": result.error_detail,
        "raw_response": result.raw_response,
        # Application clock: "newest first" must also order computations made within one
        # transaction (see D-5.20).
        "computed_at": datetime.now(UTC),
    }
    computation_id = repository.insert_computation(db, values)
    if computation_id is None:  # a concurrent identical request stored it first
        existing = repository.find_ok_computation_id(db, digest)
        assert existing is not None
        return _reused(db, existing)
    if not ok:
        logger.warning(
            "route_computation_failed",
            extra={"configuration_id": str(config.id), "status": result.status.value},
        )
    return Computed(
        computation_id=computation_id,
        status=result.status,
        created=True,
        stop=modelled_stop(
            config.engine,
            result.coordinates,
            destination=request.destination,
            one_way=engines.ends_on_one_way(result.raw_response),
        )
        if ok
        else None,
        error_detail=result.error_detail,
    )


def _reused(db: Session, computation_id: uuid.UUID) -> Computed:
    row = repository.get_computation(db, computation_id)
    assert row is not None
    return Computed(
        computation_id=computation_id,
        status=row.computation.status,
        created=False,
        stop=stop_of(row),
        error_detail=row.computation.error_detail,
    )


def _route_coordinates(row: ComputationRow) -> list[tuple[float, float]]:
    line = line_from_geojson(row.route_geojson)
    return [] if line is None else [(lon, lat) for lon, lat in line.coordinates]


def stop_of(row: ComputationRow) -> Coordinate | None:
    if row.computation.status != RouteComputationStatus.OK:
        return None
    return modelled_stop(
        row.configuration.engine,
        _route_coordinates(row),
        destination=coordinate_from_wkb(row.computation.destination),
        one_way=engines.ends_on_one_way(row.computation.raw_response),
    )


def computation_out(row: ComputationRow) -> RouteComputationOut:
    computation = row.computation
    origin = coordinate_from_wkb(computation.origin)
    destination = coordinate_from_wkb(computation.destination)
    assert origin is not None and destination is not None  # NOT NULL columns
    return RouteComputationOut(
        id=computation.id,
        trip_id=computation.trip_id,
        routing_configuration=config_ref(row.configuration),
        status=computation.status,
        origin=origin,
        destination=destination,
        endpoint=coordinate_from_wkb(computation.endpoint),
        modelled_stop=stop_of(row),
        route=line_from_geojson(row.route_geojson),
        distance_m=None if computation.distance_m is None else round(computation.distance_m, 1),
        duration_s=None if computation.duration_s is None else round(computation.duration_s, 1),
        engine_version=computation.engine_version,
        map_data_version=computation.map_data_version,
        error_detail=computation.error_detail,
        computed_at=computation.computed_at,
    )


def assess_stop(
    db: Session,
    *,
    destination_id: uuid.UUID | None,
    stop: Coordinate,
    requested: Coordinate | None,
    thresholds: ValidationThresholds = DEFAULT_THRESHOLDS,
    points: PointSource | None = None,
) -> Verdict:
    """Judge a modelled stop with the arrival validation engine. The stop is also the
    planned endpoint: a car following the route ends where the route ends."""
    data = ValidationInput(destination_id=destination_id, actual=stop, planned=stop,
                           requested=requested)
    return evaluate(gather_facts(db, data, thresholds, points), thresholds)


def assessment_out(verdict: Verdict) -> StopAssessment:
    return StopAssessment(
        outcome=verdict.outcome,
        reason_code=verdict.reason.value,
        explanation=verdict.explanation,
        inferred_category=verdict.inferred_category,
    )


def raise_for_engine_failure(computed: Computed) -> None:
    """Turn an engine outage or engine error into an API error (after the failed
    attempt has been committed)."""
    details = {"computation_id": str(computed.computation_id), "reason": computed.error_detail}
    if computed.status == RouteComputationStatus.ENGINE_UNAVAILABLE:
        raise ServiceUnavailableError(
            "The routing engine is unavailable. Try again later.",
            code="ROUTING_ENGINE_UNAVAILABLE",
            details=details,
        )
    if computed.status == RouteComputationStatus.ENGINE_ERROR:
        raise AppError(
            "The routing engine returned an error.",
            code="ROUTING_ENGINE_ERROR",
            status_code=status.HTTP_502_BAD_GATEWAY,
            details=details,
        )


# ---------------------------------------------------------------- replay


def replay_trip(db: Session, user: User, trip_id: uuid.UUID, body: ReplayRequest) -> ReplayOut:
    trip = trips_service.visible_trip(db, user, trip_id).trip
    config = repository.get_config(db, body.routing_configuration_id)
    if config is None:
        raise unknown_config("routing_configuration_id")
    origin = coordinate_from_wkb(trip.origin)
    requested = coordinate_from_wkb(trip.requested_point)
    assert origin is not None and requested is not None  # NOT NULL columns
    request = RouteRequest(
        origin=origin, destination=requested, destination_id=trip.requested_destination_id
    )
    computed = compute_route(db, config, request, trip_id=trip.id)
    db.commit()
    raise_for_engine_failure(computed)

    row = repository.get_computation(db, computed.computation_id)
    assert row is not None
    assessment = None
    if computed.stop is not None:
        assessment = assessment_out(
            assess_stop(
                db,
                destination_id=trip.requested_destination_id,
                stop=computed.stop,
                requested=requested,
            )
        )
    logger.info(
        "trip_replayed",
        extra={
            "trip_id": str(trip.id),
            "computation_id": str(computed.computation_id),
            "status": computed.status.value,
            "reused": not computed.created,
        },
    )
    return ReplayOut(computation=computation_out(row), created=computed.created,
                     assessment=assessment)


def list_trip_replays(
    db: Session, user: User, trip_id: uuid.UUID, params: PageParams
) -> Page[RouteComputationOut]:
    trips_service.visible_trip(db, user, trip_id)
    rows, total = repository.list_trip_computations(
        db, trip_id, offset=params.offset, limit=params.page_size
    )
    return Page[RouteComputationOut](
        items=[computation_out(row) for row in rows],
        page=params.page,
        page_size=params.page_size,
        total=total,
    )


def get_computation(db: Session, computation_id: uuid.UUID) -> RouteComputationOut:
    row = repository.get_computation(db, computation_id)
    if row is None:
        raise NotFoundError("Route computation not found.", code="ROUTE_COMPUTATION_NOT_FOUND")
    return computation_out(row)
