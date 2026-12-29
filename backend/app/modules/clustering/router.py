import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Query, Response, status

from app.api.deps import DbSession, require_roles
from app.core.enums import FailureCategory, UserRole
from app.core.pagination import Page, PageParams, page_params
from app.modules.clustering import service
from app.modules.clustering.schemas import (
    DEFAULT_PARAMS,
    ClusterDetailOut,
    ClusteringParams,
    ClusteringRunDetailOut,
    ClusteringRunOut,
    ClusteringRunResult,
    ClusterOut,
)
from app.modules.users.models import User

router = APIRouter(tags=["clustering"])

Engineer = Annotated[
    User, Depends(require_roles(UserRole.NAVIGATION_ENGINEER, UserRole.QA_ENGINEER))
]
Staff = Annotated[
    User,
    Depends(
        require_roles(
            UserRole.NAVIGATION_ENGINEER, UserRole.QA_ENGINEER, UserRole.ENGINEERING_MANAGER
        )
    ),
]

_AUTH: dict[int | str, dict[str, Any]] = {
    401: {"description": "Not authenticated"},
    403: {"description": "Role not allowed"},
}
_NOT_FOUND: dict[int | str, dict[str, Any]] = {404: {"description": "Not found"}}


@router.post(
    "/clustering/runs",
    response_model=ClusteringRunResult,
    status_code=status.HTTP_201_CREATED,
    summary="Cluster incidents by location, destination and category (engineers)",
    description=(
        "Clusters the actual arrival points of incidents in the chosen statuses with PostGIS "
        "DBSCAN, separately for each destination and failure category. Omitted parameters "
        "take their defaults (25 m, 3 incidents, every open status). The same parameters over "
        "the same incidents return the stored run with 200 and `created: false`."
    ),
    responses=_AUTH
    | {200: {"model": ClusteringRunResult, "description": "Identical run already stored"}},
)
def run_clustering(
    db: DbSession,
    engineer: Engineer,
    response: Response,
    params: Annotated[ClusteringParams | None, Body()] = None,
) -> ClusteringRunResult:
    result = service.run_clustering(db, engineer, params or DEFAULT_PARAMS)
    if not result.created:
        response.status_code = status.HTTP_200_OK
    return result


@router.get(
    "/clustering/runs",
    response_model=Page[ClusteringRunOut],
    summary="Clustering runs, newest first (engineers and managers)",
    responses=_AUTH,
)
def list_runs(
    db: DbSession, _: Staff, params: Annotated[PageParams, Depends(page_params)]
) -> Page[ClusteringRunOut]:
    return service.list_runs(db, params)


@router.get(
    "/clustering/runs/latest",
    response_model=ClusteringRunDetailOut,
    summary="The latest run with the default parameters, with its clusters",
    responses=_AUTH | _NOT_FOUND,
)
def get_latest_run(db: DbSession, _: Staff) -> ClusteringRunDetailOut:
    return service.get_latest_run(db)


@router.get(
    "/clustering/runs/{run_id}",
    response_model=ClusteringRunDetailOut,
    summary="One clustering run with its clusters",
    responses=_AUTH | _NOT_FOUND,
)
def get_run(run_id: uuid.UUID, db: DbSession, _: Staff) -> ClusteringRunDetailOut:
    return service.get_run(db, run_id)


@router.get(
    "/clusters",
    response_model=Page[ClusterOut],
    summary="Incident clusters, biggest first (engineers and managers)",
    description=(
        "Clusters of `run_id`, or of the latest default-parameter run when it is omitted "
        "(an empty page if there is none yet)."
    ),
    responses=_AUTH | _NOT_FOUND,
)
def list_clusters(
    db: DbSession,
    _: Staff,
    params: Annotated[PageParams, Depends(page_params)],
    run_id: uuid.UUID | None = None,
    destination_id: uuid.UUID | None = None,
    category: FailureCategory | None = None,
    min_incidents: Annotated[int | None, Query(ge=2)] = None,
) -> Page[ClusterOut]:
    return service.list_clusters(
        db,
        params,
        run_id=run_id,
        destination_id=destination_id,
        category=category,
        min_incidents=min_incidents,
    )


@router.get(
    "/clusters/{cluster_id}",
    response_model=ClusterDetailOut,
    summary="One cluster with its member incidents",
    responses=_AUTH | _NOT_FOUND,
)
def get_cluster(cluster_id: uuid.UUID, db: DbSession, _: Staff) -> ClusterDetailOut:
    return service.get_cluster(db, cluster_id)
