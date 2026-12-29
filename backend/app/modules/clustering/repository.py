import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Select, bindparam, func, select, text
from sqlalchemy.dialects.postgresql import ARRAY, UUID, insert
from sqlalchemy.orm import Session

from app.core.enums import FailureCategory, IncidentStatus
from app.modules.clustering.models import ClusteringRun, IncidentCluster, IncidentClusterMember
from app.modules.destinations.models import Destination
from app.modules.incidents.models import Incident
from app.modules.vehicles.models import SoftwareVersion


@dataclass(frozen=True)
class ComputedCluster:
    destination_id: uuid.UUID | None
    category: FailureCategory
    member_ids: list[uuid.UUID]
    incident_count: int
    affected_vehicle_count: int
    software_versions: list[str]
    first_occurred_at: datetime
    last_occurred_at: datetime
    centroid_ewkt: str
    hull_ewkt: str | None
    radius_m: float


@dataclass(frozen=True)
class ClusterRow:
    cluster: IncidentCluster
    destination_name: str | None
    simulated_incident_count: int
    hull_geojson: str | None


@dataclass(frozen=True)
class RunRow:
    run: ClusteringRun
    cluster_count: int
    clustered_incident_count: int


@dataclass(frozen=True)
class ClusterFilters:
    run_id: uuid.UUID
    destination_id: uuid.UUID | None = None
    category: FailureCategory | None = None
    min_incidents: int | None = None


def incident_ids(db: Session, statuses: list[IncidentStatus]) -> list[uuid.UUID]:
    """Ids of the incidents a run with these statuses clusters, sorted."""
    return list(
        db.scalars(
            select(Incident.id).where(Incident.status.in_(statuses)).order_by(Incident.id)
        ).all()
    )


def insert_run(db: Session, values: dict[str, Any]) -> uuid.UUID | None:
    """Insert a run unless one with the same parameters and input already exists; None
    means it did (the unique constraint decides, so concurrent identical runs store one)."""
    statement = (
        insert(ClusteringRun)
        .values(**values)
        .on_conflict_do_nothing(
            index_elements=[
                ClusteringRun.eps_m,
                ClusteringRun.min_points,
                ClusteringRun.included_statuses,
                ClusteringRun.input_hash,
            ]
        )
        .returning(ClusteringRun.id)
    )
    return db.execute(statement).scalar_one_or_none()


def find_run(
    db: Session, *, eps_m: float, min_points: int, statuses: list[str], input_hash: str
) -> ClusteringRun | None:
    return db.scalar(
        select(ClusteringRun).where(
            ClusteringRun.eps_m == eps_m,
            ClusteringRun.min_points == min_points,
            ClusteringRun.included_statuses == statuses,
            ClusteringRun.input_hash == input_hash,
        )
    )


# PostGIS DBSCAN works on planar geometry, so each (destination, category) partition is
# projected into the UTM zone of its own mean position, where eps is in true metres.
_CLUSTER_SQL = text(
    """
    WITH inc AS (
        SELECT i.id, i.destination_id, i.category, i.vehicle_id, i.occurred_at,
               sv.version, i.actual_arrival::geometry AS g
        FROM incidents i
        JOIN software_versions sv ON sv.id = i.software_version_id
        WHERE i.id = ANY(:ids)
    ),
    zoned AS (
        SELECT inc.*,
               (CASE WHEN avg(ST_Y(g)) OVER w >= 0 THEN 32600 ELSE 32700 END)
               + LEAST(60, floor((avg(ST_X(g)) OVER w + 180) / 6)::int + 1) AS srid
        FROM inc
        WINDOW w AS (PARTITION BY destination_id, category)
    ),
    projected AS (
        SELECT zoned.*, ST_Transform(g, srid) AS p FROM zoned
    ),
    labelled AS (
        SELECT projected.*,
               ST_ClusterDBSCAN(p, eps => :eps, minpoints => :min_points)
                   OVER (PARTITION BY destination_id, category ORDER BY id) AS cid
        FROM projected
    ),
    grouped AS (
        SELECT destination_id, category, cid, min(srid) AS srid,
               array_agg(id ORDER BY occurred_at, id) AS member_ids,
               count(*) AS incident_count,
               count(DISTINCT vehicle_id) AS vehicle_count,
               array_agg(DISTINCT version) AS versions,
               min(occurred_at) AS first_occurred_at,
               max(occurred_at) AS last_occurred_at,
               ST_Centroid(ST_Collect(p)) AS centre,
               ST_ConvexHull(ST_Collect(p)) AS hull
        FROM labelled
        WHERE cid IS NOT NULL
        GROUP BY destination_id, category, cid
    )
    SELECT g.destination_id, g.category, g.member_ids, g.incident_count, g.vehicle_count,
           g.versions, g.first_occurred_at, g.last_occurred_at,
           ST_AsEWKT(ST_Transform(g.centre, 4326)) AS centroid,
           CASE WHEN GeometryType(g.hull) = 'POLYGON'
                THEN ST_AsEWKT(ST_Transform(g.hull, 4326)) END AS hull,
           (SELECT max(ST_Distance(l.p, g.centre))
              FROM labelled l
             WHERE l.destination_id IS NOT DISTINCT FROM g.destination_id
               AND l.category = g.category AND l.cid = g.cid) AS radius_m
    FROM grouped g
    ORDER BY g.incident_count DESC, g.destination_id, g.category
    """
).bindparams(bindparam("ids", type_=ARRAY(UUID(as_uuid=True))))


def compute_clusters(
    db: Session, ids: list[uuid.UUID], *, eps_m: float, min_points: int
) -> list[ComputedCluster]:
    rows = db.execute(_CLUSTER_SQL, {"ids": ids, "eps": eps_m, "min_points": min_points})
    return [
        ComputedCluster(
            destination_id=row.destination_id,
            category=FailureCategory(row.category),
            member_ids=list(row.member_ids),
            incident_count=row.incident_count,
            affected_vehicle_count=row.vehicle_count,
            software_versions=list(row.versions),
            first_occurred_at=row.first_occurred_at,
            last_occurred_at=row.last_occurred_at,
            centroid_ewkt=row.centroid,
            hull_ewkt=row.hull,
            radius_m=float(row.radius_m or 0.0),
        )
        for row in rows
    ]


def add_cluster(db: Session, values: dict[str, Any], member_ids: list[uuid.UUID]) -> uuid.UUID:
    cluster_id: uuid.UUID = db.execute(
        insert(IncidentCluster).values(**values).returning(IncidentCluster.id)
    ).scalar_one()
    db.execute(
        insert(IncidentClusterMember),
        [{"cluster_id": cluster_id, "incident_id": member} for member in member_ids],
    )
    return cluster_id


def _cluster_rows() -> Select[tuple[IncidentCluster, str | None, int, str | None]]:
    simulated = (
        select(func.count())
        .select_from(IncidentClusterMember)
        .join(Incident, Incident.id == IncidentClusterMember.incident_id)
        .where(IncidentClusterMember.cluster_id == IncidentCluster.id, Incident.is_simulated)
        .scalar_subquery()
    )
    destination_name: Any = Destination.name  # NULL when the cluster has no destination
    hull: Any = func.ST_AsGeoJSON(IncidentCluster.hull)
    return (
        select(
            IncidentCluster,
            destination_name,
            simulated,
            hull,
        )
        .outerjoin(Destination, Destination.id == IncidentCluster.destination_id)
    )


def _cluster_row(row: Any) -> ClusterRow:
    return ClusterRow(row[0], row[1], row[2], row[3])


def list_clusters(
    db: Session, filters: ClusterFilters, *, offset: int | None = None, limit: int | None = None
) -> tuple[list[ClusterRow], int]:
    query = _cluster_rows().where(IncidentCluster.clustering_run_id == filters.run_id)
    if filters.destination_id is not None:
        query = query.where(IncidentCluster.destination_id == filters.destination_id)
    if filters.category is not None:
        query = query.where(IncidentCluster.category == filters.category)
    if filters.min_incidents is not None:
        query = query.where(IncidentCluster.incident_count >= filters.min_incidents)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    query = query.order_by(
        IncidentCluster.incident_count.desc(),
        IncidentCluster.last_occurred_at.desc(),
        IncidentCluster.id,
    )
    if offset is not None:
        query = query.offset(offset)
    if limit is not None:
        query = query.limit(limit)
    return [_cluster_row(row) for row in db.execute(query)], total


def get_cluster(db: Session, cluster_id: uuid.UUID) -> ClusterRow | None:
    row = db.execute(_cluster_rows().where(IncidentCluster.id == cluster_id)).one_or_none()
    return None if row is None else _cluster_row(row)


def list_members(db: Session, cluster_id: uuid.UUID) -> list[tuple[Incident, str]]:
    rows = db.execute(
        select(Incident, SoftwareVersion.version)
        .join(IncidentClusterMember, IncidentClusterMember.incident_id == Incident.id)
        .join(SoftwareVersion, SoftwareVersion.id == Incident.software_version_id)
        .where(IncidentClusterMember.cluster_id == cluster_id)
        .order_by(Incident.occurred_at, Incident.id)
    ).all()
    return [(row[0], row[1]) for row in rows]


def _run_rows() -> Select[tuple[ClusteringRun, int, int]]:
    cluster_count = (
        select(func.count())
        .select_from(IncidentCluster)
        .where(IncidentCluster.clustering_run_id == ClusteringRun.id)
        .scalar_subquery()
    )
    clustered = (
        select(func.coalesce(func.sum(IncidentCluster.incident_count), 0))
        .where(IncidentCluster.clustering_run_id == ClusteringRun.id)
        .scalar_subquery()
    )
    return select(ClusteringRun, cluster_count, clustered)


def get_run(db: Session, run_id: uuid.UUID) -> RunRow | None:
    row = db.execute(_run_rows().where(ClusteringRun.id == run_id)).one_or_none()
    return None if row is None else RunRow(row[0], row[1], row[2])


def latest_run_id(
    db: Session, *, eps_m: float, min_points: int, statuses: list[str]
) -> uuid.UUID | None:
    """The most recently created run with these parameters."""
    return db.scalar(
        select(ClusteringRun.id)
        .where(
            ClusteringRun.eps_m == eps_m,
            ClusteringRun.min_points == min_points,
            ClusteringRun.included_statuses == statuses,
        )
        .order_by(ClusteringRun.created_at.desc(), ClusteringRun.id)
        .limit(1)
    )


def list_runs(db: Session, *, offset: int, limit: int) -> tuple[list[RunRow], int]:
    total = db.scalar(select(func.count()).select_from(ClusteringRun)) or 0
    rows = db.execute(
        _run_rows()
        .order_by(ClusteringRun.created_at.desc(), ClusteringRun.id)
        .offset(offset)
        .limit(limit)
    ).all()
    return [RunRow(row[0], row[1], row[2]) for row in rows], total
