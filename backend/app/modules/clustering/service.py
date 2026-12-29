"""Geographic clustering of incidents: where do failures keep happening?

A run clusters the actual arrival points of the incidents in the chosen statuses with
PostGIS DBSCAN, separately for each (destination, failure category), and stores the
clusters as a snapshot. Same parameters over the same incidents reuse the stored run.
"""

import hashlib
import json
import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.core.enums import FailureCategory, IncidentStatus
from app.core.errors import NotFoundError
from app.core.geo import coordinate_from_wkb
from app.core.geojson import polygon_from_geojson
from app.core.pagination import Page, PageParams
from app.core.versions import version_sort_key
from app.modules.clustering import repository
from app.modules.clustering.repository import ClusterFilters, ClusterRow, RunRow
from app.modules.clustering.schemas import (
    DEFAULT_PARAMS,
    ClusterDetailOut,
    ClusteringParams,
    ClusteringRunDetailOut,
    ClusteringRunOut,
    ClusteringRunResult,
    ClusterMemberOut,
    ClusterOut,
)
from app.modules.users.models import User

logger = logging.getLogger(__name__)

# Part of every run's input hash: changing how clusters are computed must give new runs
# instead of returning old snapshots for the same incidents.
CLUSTERING_VERSION = "1"


def input_hash(incident_ids: list[uuid.UUID]) -> str:
    canonical = json.dumps(
        {"version": CLUSTERING_VERSION, "incidents": sorted(str(i) for i in incident_ids)},
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _cluster_out(row: ClusterRow) -> ClusterOut:
    cluster = row.cluster
    centroid = coordinate_from_wkb(cluster.centroid)
    assert centroid is not None  # NOT NULL column
    return ClusterOut(
        id=cluster.id,
        clustering_run_id=cluster.clustering_run_id,
        destination_id=cluster.destination_id,
        destination_name=row.destination_name,
        category=cluster.category,
        centroid=centroid,
        hull=polygon_from_geojson(row.hull_geojson),
        radius_m=round(cluster.radius_m, 1),
        incident_count=cluster.incident_count,
        simulated_incident_count=row.simulated_incident_count,
        affected_vehicle_count=cluster.affected_vehicle_count,
        affected_software_versions=cluster.affected_software_versions,
        first_occurred_at=cluster.first_occurred_at,
        last_occurred_at=cluster.last_occurred_at,
    )


def _run_out(row: RunRow) -> ClusteringRunOut:
    run = row.run
    return ClusteringRunOut(
        id=run.id,
        eps_m=run.eps_m,
        min_points=run.min_points,
        included_statuses=[IncidentStatus(status) for status in run.included_statuses],
        input_hash=run.input_hash,
        created_by=run.created_by,
        created_at=run.created_at,
        cluster_count=row.cluster_count,
        clustered_incident_count=row.clustered_incident_count,
    )


def _run_not_found() -> NotFoundError:
    return NotFoundError("Clustering run not found.", code="CLUSTERING_RUN_NOT_FOUND")


def _run_detail(db: Session, run_id: uuid.UUID) -> ClusteringRunDetailOut:
    row = repository.get_run(db, run_id)
    if row is None:
        raise _run_not_found()
    clusters, _ = repository.list_clusters(db, ClusterFilters(run_id=run_id))
    return ClusteringRunDetailOut.model_validate(
        _run_out(row).model_dump() | {"clusters": [_cluster_out(c) for c in clusters]}
    )


def run_clustering(
    db: Session, user: User | None, params: ClusteringParams = DEFAULT_PARAMS
) -> ClusteringRunResult:
    statuses = [status.value for status in params.included_statuses]
    ids = repository.incident_ids(db, params.included_statuses)
    digest = input_hash(ids)
    run_id = repository.insert_run(
        db,
        {
            "eps_m": params.eps_m,
            "min_points": params.min_points,
            "included_statuses": statuses,
            "input_hash": digest,
            "created_by": None if user is None else user.id,
            # Application clock, not now() (the transaction start): "latest run" must
            # order runs created within one transaction too.
            "created_at": datetime.now(UTC),
        },
    )
    if run_id is None:
        existing = repository.find_run(
            db,
            eps_m=params.eps_m,
            min_points=params.min_points,
            statuses=statuses,
            input_hash=digest,
        )
        assert existing is not None
        return ClusteringRunResult(
            run=_run_detail(db, existing.id), created=False, incidents_considered=len(ids)
        )

    clusters = (
        repository.compute_clusters(db, ids, eps_m=params.eps_m, min_points=params.min_points)
        if ids
        else []
    )
    for cluster in clusters:
        repository.add_cluster(
            db,
            {
                "clustering_run_id": run_id,
                "destination_id": cluster.destination_id,
                "category": cluster.category,
                "centroid": cluster.centroid_ewkt,
                "hull": cluster.hull_ewkt,
                "radius_m": cluster.radius_m,
                "incident_count": cluster.incident_count,
                "affected_vehicle_count": cluster.affected_vehicle_count,
                "affected_software_versions": sorted(
                    cluster.software_versions, key=version_sort_key
                ),
                "first_occurred_at": cluster.first_occurred_at,
                "last_occurred_at": cluster.last_occurred_at,
            },
            cluster.member_ids,
        )
    db.commit()
    logger.info(
        "clustering_run_created",
        extra={"run_id": str(run_id), "incidents": len(ids), "clusters": len(clusters)},
    )
    return ClusteringRunResult(
        run=_run_detail(db, run_id), created=True, incidents_considered=len(ids)
    )


def list_runs(db: Session, params: PageParams) -> Page[ClusteringRunOut]:
    rows, total = repository.list_runs(db, offset=params.offset, limit=params.page_size)
    return Page[ClusteringRunOut](
        items=[_run_out(row) for row in rows],
        page=params.page,
        page_size=params.page_size,
        total=total,
    )


def get_run(db: Session, run_id: uuid.UUID) -> ClusteringRunDetailOut:
    return _run_detail(db, run_id)


def _latest_default_run(db: Session) -> uuid.UUID | None:
    return repository.latest_run_id(
        db,
        eps_m=DEFAULT_PARAMS.eps_m,
        min_points=DEFAULT_PARAMS.min_points,
        statuses=[status.value for status in DEFAULT_PARAMS.included_statuses],
    )


def get_latest_run(db: Session) -> ClusteringRunDetailOut:
    run_id = _latest_default_run(db)
    if run_id is None:
        raise _run_not_found()
    return _run_detail(db, run_id)


def list_clusters(
    db: Session,
    params: PageParams,
    *,
    run_id: uuid.UUID | None,
    destination_id: uuid.UUID | None,
    category: FailureCategory | None,
    min_incidents: int | None,
) -> Page[ClusterOut]:
    """Clusters of one run (by default the latest default-parameter run), biggest first."""
    if run_id is None:
        run_id = _latest_default_run(db)
        if run_id is None:
            return Page[ClusterOut](items=[], page=params.page, page_size=params.page_size, total=0)
    elif repository.get_run(db, run_id) is None:
        raise _run_not_found()
    filters = ClusterFilters(
        run_id=run_id,
        destination_id=destination_id,
        category=category,
        min_incidents=min_incidents,
    )
    rows, total = repository.list_clusters(
        db, filters, offset=params.offset, limit=params.page_size
    )
    return Page[ClusterOut](
        items=[_cluster_out(row) for row in rows],
        page=params.page,
        page_size=params.page_size,
        total=total,
    )


def get_cluster(db: Session, cluster_id: uuid.UUID) -> ClusterDetailOut:
    row = repository.get_cluster(db, cluster_id)
    if row is None:
        raise NotFoundError("Cluster not found.", code="CLUSTER_NOT_FOUND")
    members = []
    for incident, version in repository.list_members(db, cluster_id):
        arrival = coordinate_from_wkb(incident.actual_arrival)
        assert arrival is not None
        members.append(
            ClusterMemberOut(
                incident_id=incident.id,
                source=incident.source,
                status=incident.status,
                vehicle_id=incident.vehicle_id,
                software_version=version,
                trip_id=incident.trip_id,
                occurred_at=incident.occurred_at,
                actual_arrival=arrival,
                is_simulated=incident.is_simulated,
            )
        )
    return ClusterDetailOut.model_validate(
        _cluster_out(row).model_dump() | {"members": members}
    )
