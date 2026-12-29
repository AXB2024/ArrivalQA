"""Incident clustering through PostGIS and the API: partitions, distances, snapshots and
who may run or read clusters."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.enums import FailureCategory, IncidentStatus, UserRole
from app.db.models import Incident, SoftwareVersion
from tests.integration.factories import (
    make_incident,
    make_software_version,
    make_user_with_password,
    make_vehicle,
)
from tests.integration.site import Site, lonlat, make_site, point_ewkt
from tests.integration.test_auth_api import login

RUNS = "/api/v1/clustering/runs"
CLUSTERS = "/api/v1/clusters"
T0 = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
def site(db: Session) -> Site:
    return make_site(db)


def _incident(
    db: Session,
    site: Site,
    x: float,
    y: float,
    category: FailureCategory,
    *,
    version: SoftwareVersion | None = None,
    hours: int = 0,
    **overrides: Any,
) -> Incident:
    vehicle = make_vehicle(db, **({"software_version_id": version.id} if version else {}))
    values: dict[str, Any] = {
        "vehicle_id": vehicle.id,
        "software_version_id": vehicle.software_version_id,
        "destination_id": site.hospital.id,
        "actual_arrival": point_ewkt(x, y),
        "category": category,
        "occurred_at": T0 + timedelta(hours=hours),
    }
    return make_incident(db, **(values | overrides))


def _headers(
    api: TestClient, db: Session, role: UserRole = UserRole.NAVIGATION_ENGINEER
) -> dict[str, str]:
    return login(api, make_user_with_password(db, role).email)


DOCK = FailureCategory.INCORRECT_DRIVEWAY
SIDE = FailureCategory.INCORRECT_SIDE_OF_ROAD


@pytest.fixture
def hotspot(db: Session, site: Site) -> list[Incident]:
    """Four driveway failures at the service door, three versions, over three days."""
    old = make_software_version(db, version="2026.9.1")
    new = make_software_version(db, version="2026.10.0")
    incidents = [
        _incident(db, site, -40, 70, DOCK, version=old, hours=0),
        _incident(db, site, -38, 71, DOCK, version=new, hours=24),
        _incident(db, site, -41, 67, DOCK, version=new, hours=48),
        _incident(db, site, -39, 72, DOCK, hours=12),
    ]
    db.commit()
    return incidents


def test_run_finds_the_hotspot_with_its_facts(
    api: TestClient, db: Session, site: Site, hotspot: list[Incident]
) -> None:
    _incident(db, site, 0, -20, SIDE)  # a lone failure elsewhere: noise
    db.commit()

    response = api.post(RUNS, headers=_headers(api, db))

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["created"] is True and body["incidents_considered"] == 5
    run = body["run"]
    assert (run["eps_m"], run["min_points"]) == (25.0, 3)
    assert run["included_statuses"] == sorted(
        ["reported", "under_investigation", "confirmed", "pending_validation"]
    )
    assert (run["cluster_count"], run["clustered_incident_count"]) == (1, 4)
    [cluster] = run["clusters"]
    assert cluster["destination_name"] == "Site Hospital"
    assert cluster["category"] == "incorrect_driveway"
    assert cluster["incident_count"] == 4 and cluster["affected_vehicle_count"] == 4
    assert cluster["simulated_incident_count"] == 4
    versions = cluster["affected_software_versions"]
    assert len(versions) == 3
    assert versions.index("2026.9.1") < versions.index("2026.10.0")  # numeric, not text order
    assert cluster["first_occurred_at"].startswith("2026-11-01T12:00")
    assert cluster["last_occurred_at"].startswith("2026-11-03T12:00")
    assert 1.0 < cluster["radius_m"] < 5.0
    assert cluster["hull"]["type"] == "Polygon"
    # The centroid sits among the members, near the service door at (-40, 70).
    lon, lat = lonlat(-39.5, 70)
    assert cluster["centroid"]["lon"] == pytest.approx(lon, abs=2e-5)
    assert cluster["centroid"]["lat"] == pytest.approx(lat, abs=2e-5)


def test_cluster_detail_lists_members_in_time_order(
    api: TestClient, db: Session, hotspot: list[Incident]
) -> None:
    headers = _headers(api, db)
    run = api.post(RUNS, headers=headers).json()["run"]
    detail = api.get(f"{CLUSTERS}/{run['clusters'][0]['id']}", headers=headers).json()

    members = detail["members"]
    assert [m["incident_id"] for m in members] == [
        str(hotspot[i].id) for i in (0, 3, 1, 2)  # by occurred_at
    ]
    assert members[0]["software_version"] == "2026.9.1"
    assert members[0]["status"] == "reported" and members[0]["is_simulated"] is True


def test_clusters_are_split_by_category_and_destination(
    api: TestClient, db: Session, site: Site
) -> None:
    # Three failures of each of two categories at the same spot...
    for dx in (0, 1, 2):
        _incident(db, site, -40 + dx, 70, DOCK)
        _incident(db, site, -40 + dx, 70, SIDE)
    # ...and three at the neighbour's entrance that sit 15 m from three of ours.
    for dx in (0, 1, 2):
        _incident(db, site, 230 + dx, 0, DOCK, destination_id=site.neighbour.id)
        _incident(db, site, 230 + dx, -15, DOCK)
    db.commit()

    clusters = api.post(RUNS, headers=_headers(api, db)).json()["run"]["clusters"]

    keys = sorted((c["destination_name"], c["category"], c["incident_count"]) for c in clusters)
    assert keys == [
        ("Neighbour Clinic", "incorrect_driveway", 3),
        ("Site Hospital", "incorrect_driveway", 3),
        ("Site Hospital", "incorrect_driveway", 3),
        ("Site Hospital", "incorrect_side_of_road", 3),
    ]


def test_two_incident_cluster_has_no_hull(api: TestClient, db: Session, site: Site) -> None:
    _incident(db, site, -40, 70, DOCK)
    _incident(db, site, -38, 70, DOCK)
    db.commit()
    run = api.post(RUNS, json={"min_points": 2}, headers=_headers(api, db)).json()["run"]
    [cluster] = run["clusters"]
    assert cluster["incident_count"] == 2
    assert cluster["hull"] is None
    assert cluster["radius_m"] == pytest.approx(1.0, abs=0.2)


def test_clustering_distance_is_configurable(api: TestClient, db: Session, site: Site) -> None:
    for x in (0, 2, 4):  # two groups 40 m apart
        _incident(db, site, x, 40, DOCK)
        _incident(db, site, x + 40, 40, DOCK)
    db.commit()
    headers = _headers(api, db)

    tight = api.post(RUNS, json={"eps_m": 25}, headers=headers).json()["run"]
    loose = api.post(RUNS, json={"eps_m": 50}, headers=headers).json()["run"]
    pairs = api.post(RUNS, json={"eps_m": 25, "min_points": 7}, headers=headers).json()["run"]

    assert [c["incident_count"] for c in tight["clusters"]] == [3, 3]
    assert [c["incident_count"] for c in loose["clusters"]] == [6]
    assert loose["clusters"][0]["radius_m"] == pytest.approx(22.0, abs=1.0)
    assert pairs["cluster_count"] == 0


def test_resolved_incidents_are_left_out_unless_asked_for(
    api: TestClient, db: Session, site: Site
) -> None:
    for dx in (0, 1, 2):
        _incident(
            db, site, -40 + dx, 70, DOCK,
            status=IncidentStatus.RESOLVED, resolution_reason="fixed",
        )
    db.commit()
    headers = _headers(api, db)

    default = api.post(RUNS, headers=headers).json()
    everything = api.post(
        RUNS,
        json={"included_statuses": ["reported", "resolved"]},
        headers=headers,
    ).json()

    assert default["incidents_considered"] == 0 and default["run"]["cluster_count"] == 0
    assert everything["run"]["cluster_count"] == 1
    assert everything["run"]["included_statuses"] == ["reported", "resolved"]


def test_same_input_reuses_the_run_and_new_incidents_make_a_new_one(
    api: TestClient, db: Session, site: Site, hotspot: list[Incident]
) -> None:
    headers = _headers(api, db, UserRole.QA_ENGINEER)
    first = api.post(RUNS, headers=headers)
    reordered = ["reported", "under_investigation", "pending_validation", "confirmed"]
    again = api.post(RUNS, json={"included_statuses": reordered}, headers=headers)
    assert first.status_code == 201
    assert again.status_code == 200
    assert again.json()["created"] is False
    assert again.json()["run"]["id"] == first.json()["run"]["id"]

    _incident(db, site, -40, 69, DOCK)
    db.commit()
    newer = api.post(RUNS, headers=headers).json()
    assert newer["created"] is True
    assert newer["run"]["clusters"][0]["incident_count"] == 5
    # The first snapshot is unchanged.
    old = api.get(f"{RUNS}/{first.json()['run']['id']}", headers=headers).json()
    assert old["clusters"][0]["incident_count"] == 4


def test_latest_and_cluster_list_follow_default_runs_only(
    api: TestClient, db: Session, site: Site, hotspot: list[Incident]
) -> None:
    headers = _headers(api, db)
    assert api.get(CLUSTERS, headers=headers).json() == {
        "items": [], "page": 1, "page_size": 25, "total": 0
    }
    assert api.get(f"{RUNS}/latest", headers=headers).status_code == 404

    default = api.post(RUNS, headers=headers).json()["run"]
    custom = api.post(RUNS, json={"eps_m": 100, "min_points": 2}, headers=headers).json()["run"]

    assert api.get(f"{RUNS}/latest", headers=headers).json()["id"] == default["id"]
    listed = api.get(CLUSTERS, headers=headers).json()
    assert [c["clustering_run_id"] for c in listed["items"]] == [default["id"]]
    chosen = api.get(f"{CLUSTERS}?run_id={custom['id']}", headers=headers).json()
    assert chosen["items"][0]["clustering_run_id"] == custom["id"]
    runs = api.get(RUNS, headers=headers).json()
    assert [r["id"] for r in runs["items"]] == [custom["id"], default["id"]]  # newest first


def test_cluster_filters(api: TestClient, db: Session, site: Site, hotspot: list[Incident]) -> None:
    for dx in (0, 1, 2):
        _incident(db, site, dx, -20, SIDE)
    db.commit()
    headers = _headers(api, db)
    api.post(RUNS, headers=headers)

    def total(query: str) -> int:
        result: int = api.get(f"{CLUSTERS}?{query}", headers=headers).json()["total"]
        return result

    assert total("") == 2
    assert total("category=incorrect_side_of_road") == 1
    assert total(f"destination_id={site.hospital.id}") == 2
    assert total(f"destination_id={site.neighbour.id}") == 0
    assert total("min_incidents=4") == 1
    assert api.get(f"{CLUSTERS}?min_incidents=1", headers=headers).status_code == 422


def test_roles_and_missing_records(api: TestClient, db: Session, hotspot: list[Incident]) -> None:
    owner = _headers(api, db, UserRole.VEHICLE_OWNER)
    manager = _headers(api, db, UserRole.ENGINEERING_MANAGER)
    engineer = _headers(api, db)

    assert api.post(RUNS, headers=owner).status_code == 403
    assert api.post(RUNS, headers=manager).status_code == 403
    assert api.get(CLUSTERS, headers=owner).status_code == 403
    assert api.get(RUNS, headers=owner).status_code == 403
    run = api.post(RUNS, headers=engineer).json()["run"]
    assert api.get(f"{RUNS}/{run['id']}", headers=manager).status_code == 200
    assert api.get(f"{CLUSTERS}/{run['clusters'][0]['id']}", headers=manager).status_code == 200

    missing = "00000000-0000-0000-0000-000000000000"
    for url in (f"{RUNS}/{missing}", f"{CLUSTERS}/{missing}", f"{CLUSTERS}?run_id={missing}"):
        response = api.get(url, headers=engineer)
        assert response.status_code == 404, url
    assert api.post(RUNS, json={"eps_m": 1}, headers=engineer).status_code == 422
