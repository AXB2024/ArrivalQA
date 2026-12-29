"""Regression tests and baseline-vs-candidate runs through the API: frozen test inputs,
the fixture builds against the real seeded hospitals, a fake Valhalla, failures and roles."""

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.enums import RegressionRunStatus, RouteComputationStatus, UserRole
from app.db.models import DestinationArrivalPoint, RegressionRun, TestResult
from app.modules.routing.engines import EngineInfo
from seed.destinations import load_destinations as load_seed
from seed.destinations import read_destinations
from seed.ids import destination_id
from simulator.scenarios import RECURRING_HOTSPOTS, REGRESSIONS, load_destinations
from tests.integration.factories import make_incident, make_trip, make_user_with_password
from tests.integration.fake_routing import (
    EASTBOUND,
    FIXTURE_48_BODY,
    FIXTURE_BODY,
    VALHALLA_BODY,
    WESTBOUND,
    FakeValhalla,
)
from tests.integration.site import Site, coord, make_site, point_ewkt
from tests.integration.test_auth_api import login

CONFIGS = "/api/v1/routing/configurations"
TESTS = "/api/v1/regression/tests"
RUNS = "/api/v1/regression/runs"


@pytest.fixture
def site(db: Session) -> Site:
    return make_site(db)


def _headers(api: TestClient, db: Session, role: UserRole) -> dict[str, str]:
    return login(api, make_user_with_password(db, role).email)


@pytest.fixture
def qa(api: TestClient, db: Session) -> dict[str, str]:
    return _headers(api, db, UserRole.QA_ENGINEER)


def _post(api: TestClient, url: str, body: dict[str, Any], headers: dict[str, str]) -> Any:
    response = api.post(url, json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _site_test(api: TestClient, site: Site, qa: dict[str, str], name: str = "site") -> Any:
    return _post(
        api,
        TESTS,
        {"name": name, "origin": coord(400, -10), "destination_id": str(site.hospital.id)},
        qa,
    )


# ---------------------------------------------------------------- tests


def test_test_from_incident_takes_its_trip_origin_and_freezes_the_points(
    api: TestClient, db: Session, site: Site, qa: dict[str, str]
) -> None:
    trip = make_trip(db, requested_destination_id=site.hospital.id, origin=point_ewkt(300, -10))
    incident = make_incident(
        db, trip_id=trip.id, vehicle_id=trip.vehicle_id,
        software_version_id=trip.software_version_id, destination_id=site.hospital.id,
    )
    db.commit()

    body = _post(api, TESTS, {"name": "From incident", "incident_id": str(incident.id)}, qa)
    assert body["incident_id"] == str(incident.id)
    assert body["destination_id"] == str(site.hospital.id)
    assert body["origin"] == pytest.approx(coord(300, -10))
    assert body["intended_point"] == pytest.approx(coord(0, 0))  # the primary entrance
    assert body["expected_outcome"] == "success"
    assert body["thresholds"]["default_acceptance_radius_m"] == 30.0
    points = {p["label"]: p for p in body["arrival_points"]}
    assert set(points) == {site.main.label, site.parking.label, site.dock.label}
    assert points[site.main.label]["frontage_line"]["type"] == "LineString"
    assert points[site.dock.label]["is_acceptable"] is False

    # Later changes to the destination don't change the frozen test.
    db.execute(update(DestinationArrivalPoint)
               .where(DestinationArrivalPoint.id == site.parking.id).values(is_active=False))
    db.commit()
    detail = api.get(f"{TESTS}/{body['id']}", headers=qa).json()
    assert len(detail["arrival_points"]) == 3

    duplicate = api.post(TESTS, json={"name": "From incident", "incident_id": str(incident.id)},
                         headers=qa)
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "REGRESSION_TEST_NAME_TAKEN"


def test_invalid_test_sources_are_refused(
    api: TestClient, db: Session, site: Site, qa: dict[str, str]
) -> None:
    no_trip = make_incident(db, destination_id=site.hospital.id)
    db.commit()
    cases = [
        ({"name": "a", "incident_id": str(no_trip.id)}, "ORIGIN_REQUIRED"),
        ({"name": "b", "incident_id": "00000000-0000-0000-0000-000000000000"},
         "UNKNOWN_INCIDENT"),
        ({"name": "c", "incident_id": str(no_trip.id), "origin": coord(1, 1),
          "destination_id": str(site.neighbour.id)}, "DESTINATION_MISMATCH"),
        ({"name": "d", "origin": coord(1, 1),
          "destination_id": "00000000-0000-0000-0000-000000000000"}, "UNKNOWN_DESTINATION"),
        ({"name": "e", "origin": coord(1, 1), "destination_id": str(site.hospital.id),
          "default_routing_configuration_id": "00000000-0000-0000-0000-000000000000"},
         "UNKNOWN_ROUTING_CONFIGURATION"),
    ]
    for body, code in cases:
        response = api.post(TESTS, json=body, headers=qa)
        assert response.status_code == 422, body
        assert response.json()["error"]["code"] == code


def test_tests_can_be_retired_and_filtered(
    api: TestClient, db: Session, site: Site, qa: dict[str, str]
) -> None:
    first = _site_test(api, site, qa, "first")
    _site_test(api, site, qa, "second")
    retired = api.patch(f"{TESTS}/{first['id']}", json={"is_active": False}, headers=qa)
    assert retired.status_code == 200 and retired.json()["is_active"] is False
    assert api.patch(f"{TESTS}/{first['id']}", json={"name": "x"}, headers=qa).status_code == 422

    manager = _headers(api, db, UserRole.ENGINEERING_MANAGER)
    active = api.get(TESTS, params={"is_active": True}, headers=manager).json()
    assert [t["name"] for t in active["items"]] == ["second"]
    at_site = api.get(TESTS, params={"destination_id": str(site.hospital.id)}, headers=manager)
    assert at_site.json()["total"] == 2


# ---------------------------------------------------------------- runs


def test_fixture_builds_give_the_designed_new_and_resolved_failures(
    api: TestClient, db: Session, qa: dict[str, str]
) -> None:
    """Against the real seeded hospitals: 2026.48.2 breaks Kaiser Geary and CPMC Van Ness,
    2026.50.0 fixes them and Chinese Hospital, other hotspots fail throughout."""
    load_seed(db, read_destinations())
    db.commit()
    keys = sorted(set(RECURRING_HOTSPOTS) | set(REGRESSIONS))
    clean = next(d.key for d in load_destinations() if d.key not in keys)
    names = {}
    for key in [*keys, clean]:
        body = _post(api, TESTS, {
            "name": key, "origin": coord(-2000, -2000), "destination_id": str(destination_id(key))
        }, qa)
        names[body["id"]] = key
    config = {}
    for build in ("2026.44.0", "2026.48.2", "2026.50.0"):
        body = FIXTURE_BODY | {"version": build, "fixture_ref": f"sim-nav-{build}.json"}
        config[build] = _post(api, CONFIGS, body, qa)["id"]

    def changes(base: str, cand: str) -> tuple[dict[str, Any], dict[str, str]]:
        run = _post(api, RUNS, {"baseline_configuration_id": config[base],
                                "candidate_configuration_id": config[cand]}, qa)
        assert run["status"] == "completed"
        items = api.get(f"{RUNS}/{run['id']}/comparisons", headers=qa).json()["items"]
        return run["summary"], {names[i["regression_test_id"]]: i["change"] for i in items}

    summary, by_key = changes("2026.44.0", "2026.48.2")
    assert summary == {"tests": 6, "baseline_passed": 3, "candidate_passed": 1,
                       "new_failures": 2, "resolved_failures": 0,
                       "unchanged_passing": 1, "unchanged_failing": 3}
    assert {k for k, c in by_key.items() if c == "new_failure"} == set(REGRESSIONS)

    summary, by_key = changes("2026.48.2", "2026.50.0")
    assert {k for k, c in by_key.items() if c == "resolved_failure"} == {
        *REGRESSIONS, "osm-way-160703804"  # Chinese Hospital
    }
    assert summary["unchanged_failing"] == 2


def test_valhalla_run_compares_where_each_route_stops(
    api: TestClient, db: Session, site: Site, qa: dict[str, str], valhalla: FakeValhalla
) -> None:
    test = _site_test(api, site, qa)
    baseline = _post(api, CONFIGS, FIXTURE_BODY, qa)["id"]  # ends at the entrance: passes
    candidate = _post(api, CONFIGS, VALHALLA_BODY, qa)["id"]
    valhalla.route_xy = list(EASTBOUND)  # arrives with the entrance across the street

    run = _post(api, RUNS, {"baseline_configuration_id": baseline,
                            "candidate_configuration_id": candidate}, qa)
    assert run["summary"]["new_failures"] == 1
    assert run["baseline"]["engine"] == "fixture" and run["candidate"]["engine"] == "valhalla"

    page = api.get(f"{RUNS}/{run['id']}/comparisons", params={"change": "new_failure"},
                   headers=qa).json()
    assert page["total"] == 1
    item = page["items"][0]
    assert item["regression_test_id"] == test["id"]
    assert item["baseline"]["outcome"] == "success" and item["baseline"]["passed"] is True
    assert item["candidate"]["reason_code"] == "WRONG_SIDE_OF_ROAD"
    assert item["candidate"]["modelled_stop"] is not None
    assert api.get(f"{RUNS}/{run['id']}/comparisons", params={"change": "unchanged"},
                   headers=qa).json()["total"] == 0

    stored = db.scalars(select(TestResult).where(TestResult.regression_run_id == run["id"],
                                                 TestResult.side == "candidate")).one()
    snapshot = stored.input_snapshot
    assert snapshot["engine_version"] == "3.9.3-test"
    assert snapshot["routing_configuration"]["config_hash"]
    assert len(snapshot["arrival_points"]) == 3
    assert stored.metrics["points"]  # every measured distance is kept

    valhalla.route_xy = list(WESTBOUND)
    valhalla.info_result = EngineInfo(True, "3.9.3-test", "tileset:2")
    fixed = _post(api, RUNS, {"baseline_configuration_id": candidate,
                              "candidate_configuration_id": baseline}, qa)
    assert fixed["summary"]["unchanged_passing"] == 1  # new map: right side, both pass


def test_no_route_fails_the_test_without_failing_the_run(
    api: TestClient, db: Session, site: Site, qa: dict[str, str], valhalla: FakeValhalla
) -> None:
    _site_test(api, site, qa)
    baseline = _post(api, CONFIGS, FIXTURE_BODY, qa)["id"]
    candidate = _post(api, CONFIGS, VALHALLA_BODY, qa)["id"]
    valhalla.status = RouteComputationStatus.NO_ROUTE
    run = _post(api, RUNS, {"baseline_configuration_id": baseline,
                            "candidate_configuration_id": candidate}, qa)
    item = api.get(f"{RUNS}/{run['id']}/comparisons", headers=qa).json()["items"][0]
    assert item["change"] == "new_failure"
    assert item["candidate"]["outcome"] == "unknown"
    assert item["candidate"]["reason_code"] == "NO_ROUTE"


def test_engine_outage_records_a_failed_run_without_results(
    api: TestClient, db: Session, site: Site, qa: dict[str, str], valhalla: FakeValhalla
) -> None:
    _site_test(api, site, qa)
    baseline = _post(api, CONFIGS, FIXTURE_BODY, qa)["id"]
    candidate = _post(api, CONFIGS, VALHALLA_BODY, qa)["id"]
    valhalla.info_result = EngineInfo(available=False, error="connection refused")

    response = api.post(RUNS, json={"baseline_configuration_id": baseline,
                                    "candidate_configuration_id": candidate}, headers=qa)
    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "ROUTING_ENGINE_UNAVAILABLE"
    run = db.get(RegressionRun, error["details"]["run_id"])
    assert run is not None and run.status == RegressionRunStatus.FAILED
    assert db.scalars(select(TestResult)).all() == []

    listed = api.get(RUNS, headers=qa).json()["items"]
    assert listed[0]["status"] == "failed"
    assert listed[0]["summary"] is None
    assert "valhalla-test" in listed[0]["error"]


def test_run_requests_are_validated(
    api: TestClient, db: Session, site: Site, qa: dict[str, str]
) -> None:
    baseline = _post(api, CONFIGS, FIXTURE_BODY, qa)["id"]
    candidate = _post(api, CONFIGS, FIXTURE_48_BODY, qa)["id"]
    pair = {"baseline_configuration_id": baseline, "candidate_configuration_id": candidate}

    def code(body: dict[str, Any]) -> str:
        response = api.post(RUNS, json=body, headers=qa)
        assert response.status_code == 422, response.text
        return str(response.json()["error"]["code"])

    assert code(pair) == "NO_ACTIVE_TESTS"
    test = _site_test(api, site, qa)
    assert code(pair | {"candidate_configuration_id": baseline}) == "VALIDATION_ERROR"
    assert code(pair | {"test_ids": ["00000000-0000-0000-0000-000000000000"]}) == (
        "UNKNOWN_REGRESSION_TEST"
    )
    assert code(pair | {"baseline_configuration_id": "00000000-0000-0000-0000-000000000000"}) == (
        "UNKNOWN_ROUTING_CONFIGURATION"
    )
    api.patch(f"{TESTS}/{test['id']}", json={"is_active": False}, headers=qa)
    assert code(pair | {"test_ids": [test["id"]]}) == "INACTIVE_REGRESSION_TEST"


def test_regression_roles(
    api: TestClient, db: Session, site: Site, qa: dict[str, str]
) -> None:
    test = _site_test(api, site, qa)
    baseline = _post(api, CONFIGS, FIXTURE_BODY, qa)["id"]
    candidate = _post(api, CONFIGS, FIXTURE_48_BODY, qa)["id"]
    run = _post(api, RUNS, {"baseline_configuration_id": baseline,
                            "candidate_configuration_id": candidate}, qa)

    for role in (UserRole.NAVIGATION_ENGINEER, UserRole.ENGINEERING_MANAGER):
        headers = _headers(api, db, role)
        assert api.post(TESTS, json={"name": "x", "origin": coord(1, 1),
                                     "destination_id": str(site.hospital.id)},
                        headers=headers).status_code == 403
        assert api.post(RUNS, json={"baseline_configuration_id": baseline,
                                    "candidate_configuration_id": candidate},
                        headers=headers).status_code == 403
        assert api.patch(f"{TESTS}/{test['id']}", json={"is_active": False},
                         headers=headers).status_code == 403
        for url in (TESTS, f"{TESTS}/{test['id']}", RUNS, f"{RUNS}/{run['id']}",
                    f"{RUNS}/{run['id']}/comparisons"):
            assert api.get(url, headers=headers).status_code == 200, url
    owner = _headers(api, db, UserRole.VEHICLE_OWNER)
    for url in (TESTS, RUNS, f"{RUNS}/{run['id']}"):
        assert api.get(url, headers=owner).status_code == 403
    missing = "00000000-0000-0000-0000-000000000000"
    assert api.get(f"{TESTS}/{missing}", headers=qa).status_code == 404
    assert api.get(f"{RUNS}/{missing}", headers=qa).status_code == 404
    assert api.get(f"{RUNS}/{missing}/comparisons", headers=qa).status_code == 404
