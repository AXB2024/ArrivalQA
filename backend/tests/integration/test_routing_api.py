"""Routing configurations and trip replay through the API, with fixture routing and a
fake Valhalla (tests never call the real engine)."""

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.enums import RouteComputationStatus, UserRole
from app.db.models import RouteComputation, Trip
from app.modules.routing.engines import EngineInfo
from tests.integration.factories import make_trip, make_user_with_password
from tests.integration.fake_routing import (
    EASTBOUND,
    FIXTURE_BODY,
    VALHALLA_BODY,
    FakeValhalla,
)
from tests.integration.site import Site, make_site, point_ewkt
from tests.integration.test_auth_api import login

CONFIGS = "/api/v1/routing/configurations"

@pytest.fixture
def site(db: Session) -> Site:
    return make_site(db)


def _headers(api: TestClient, db: Session, role: UserRole) -> dict[str, str]:
    return login(api, make_user_with_password(db, role).email)


def _config(api: TestClient, headers: dict[str, str], body: dict[str, Any]) -> str:
    response = api.post(CONFIGS, json=body, headers=headers)
    assert response.status_code == 201, response.text
    config_id: str = response.json()["id"]
    return config_id


def _trip(db: Session, site: Site) -> Trip:
    trip = make_trip(
        db,
        requested_destination_id=site.hospital.id,
        requested_point=point_ewkt(0, 0),
        origin=point_ewkt(400, -10),
    )
    db.commit()
    return trip


# ---------------------------------------------------------------- configurations


def test_qa_engineer_creates_configurations_and_repeats_are_safe(
    api: TestClient, db: Session
) -> None:
    qa = _headers(api, db, UserRole.QA_ENGINEER)
    created = api.post(CONFIGS, json=FIXTURE_BODY, headers=qa)
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["engine"] == "fixture" and body["fixture_ref"] == "sim-nav-2026.44.0.json"
    assert "2026.44.0" in body["fixture_description"]

    again = api.post(CONFIGS, json=FIXTURE_BODY, headers=qa)
    assert again.status_code == 200 and again.json()["id"] == body["id"]

    same_routing = api.post(CONFIGS, json=FIXTURE_BODY | {"version": "other"}, headers=qa)
    assert same_routing.status_code == 409
    assert same_routing.json()["error"]["code"] == "ROUTING_CONFIGURATION_EXISTS"
    same_name = api.post(
        CONFIGS, json=FIXTURE_BODY | {"fixture_ref": "sim-nav-2026.48.2.json"}, headers=qa
    )
    assert same_name.status_code == 409

    unknown = api.post(CONFIGS, json=FIXTURE_BODY | {"fixture_ref": "nope.json",
                                                     "version": "x"}, headers=qa)
    assert unknown.status_code == 422
    assert unknown.json()["error"]["code"] == "UNKNOWN_FIXTURE"

    side = api.post(CONFIGS, json=VALHALLA_BODY | {"preferred_side": "same"}, headers=qa)
    assert side.status_code == 201 and side.json()["preferred_side"] == "same"


def test_configuration_roles(api: TestClient, db: Session) -> None:
    qa = _headers(api, db, UserRole.QA_ENGINEER)
    config_id = _config(api, qa, VALHALLA_BODY)
    for role in (UserRole.NAVIGATION_ENGINEER, UserRole.ENGINEERING_MANAGER,
                 UserRole.VEHICLE_OWNER):
        headers = _headers(api, db, role)
        assert api.post(CONFIGS, json=FIXTURE_BODY, headers=headers).status_code == 403
        read = api.get(f"{CONFIGS}/{config_id}", headers=headers)
        assert read.status_code == (403 if role == UserRole.VEHICLE_OWNER else 200)
    manager = _headers(api, db, UserRole.ENGINEERING_MANAGER)
    listed = api.get(CONFIGS, params={"engine": "valhalla"}, headers=manager).json()
    assert [c["id"] for c in listed["items"]] == [config_id]
    missing = api.get(f"{CONFIGS}/00000000-0000-0000-0000-000000000000", headers=manager)
    assert missing.status_code == 404


# ---------------------------------------------------------------- replay


def test_fixture_replay_is_stored_apart_from_the_track_and_reused(
    api: TestClient, db: Session, site: Site
) -> None:
    qa = _headers(api, db, UserRole.QA_ENGINEER)
    config_id = _config(api, qa, FIXTURE_BODY)
    trip = _trip(db, site)
    nav = _headers(api, db, UserRole.NAVIGATION_ENGINEER)

    first = api.post(f"/api/v1/trips/{trip.id}/replays",
                     json={"routing_configuration_id": config_id}, headers=nav)
    assert first.status_code == 201, first.text
    body = first.json()
    computation = body["computation"]
    assert body["created"] is True
    assert computation["source"] == "recomputed_route"
    assert computation["status"] == "ok"
    assert computation["routing_configuration"]["version"] == "2026.44.0"
    assert computation["route"]["type"] == "LineString"
    assert len(computation["route"]["coordinates"]) == 2  # fixture: straight line
    assert computation["engine_version"] == "fixture/1"
    assert computation["map_data_version"].startswith("sim-nav-2026.44.0.json@sha256:")
    # The site hospital isn't in the fixture, so the route ends at the requested point.
    assert computation["modelled_stop"] == computation["endpoint"]
    assert body["assessment"]["outcome"] == "success"

    again = api.post(f"/api/v1/trips/{trip.id}/replays",
                     json={"routing_configuration_id": config_id}, headers=nav)
    assert again.status_code == 200
    assert again.json()["computation"]["id"] == computation["id"]
    assert again.json()["created"] is False

    manager = _headers(api, db, UserRole.ENGINEERING_MANAGER)
    listed = api.get(f"/api/v1/trips/{trip.id}/replays", headers=manager).json()
    assert [c["id"] for c in listed["items"]] == [computation["id"]]
    detail = api.get(f"/api/v1/route-computations/{computation['id']}", headers=manager)
    assert detail.status_code == 200 and detail.json()["trip_id"] == str(trip.id)


def test_valhalla_replay_judges_the_curb_the_route_arrives_at(
    api: TestClient, db: Session, site: Site, valhalla: FakeValhalla
) -> None:
    qa = _headers(api, db, UserRole.QA_ENGINEER)
    config_id = _config(api, qa, VALHALLA_BODY)
    trip = _trip(db, site)

    right_side = api.post(f"/api/v1/trips/{trip.id}/replays",
                          json={"routing_configuration_id": config_id}, headers=qa)
    assert right_side.status_code == 201, right_side.text
    body = right_side.json()
    assert body["assessment"]["outcome"] == "success"
    assert body["computation"]["modelled_stop"] != body["computation"]["endpoint"]
    assert body["computation"]["engine_version"] == "3.9.3-test"

    # A new map version is a new request: the old route isn't reused.
    valhalla.route_xy = list(EASTBOUND)
    valhalla.info_result = EngineInfo(True, "3.9.3-test", "tileset:2")
    wrong_side = api.post(f"/api/v1/trips/{trip.id}/replays",
                          json={"routing_configuration_id": config_id}, headers=qa)
    assert wrong_side.status_code == 201
    assessment = wrong_side.json()["assessment"]
    assert assessment["outcome"] == "incorrect"
    assert assessment["reason_code"] == "WRONG_SIDE_OF_ROAD"
    assert assessment["inferred_category"] == "incorrect_side_of_road"
    assert valhalla.calls == 2


def test_a_one_way_street_allows_the_left_curb_but_a_divided_road_does_not(
    api: TestClient, db: Session, site: Site, valhalla: FakeValhalla
) -> None:
    qa = _headers(api, db, UserRole.QA_ENGINEER)
    config_id = _config(api, qa, VALHALLA_BODY)
    trip = _trip(db, site)
    url = f"/api/v1/trips/{trip.id}/replays"
    body = {"routing_configuration_id": config_id}

    valhalla.one_way = True
    valhalla.route_xy = list(EASTBOUND)  # the entrance is on the left
    one_way = api.post(url, json=body, headers=qa).json()
    assert one_way["assessment"]["outcome"] == "success"
    # The stop is worked out again from the stored route, and must be the same one.
    reused = api.post(url, json=body, headers=qa).json()
    assert reused["created"] is False
    assert reused["computation"]["modelled_stop"] == one_way["computation"]["modelled_stop"]
    assert reused["assessment"] == one_way["assessment"]

    # The far half of a divided road is one-way too, but its left curb is the median.
    valhalla.route_xy = [(-60.0, -22.0), (0.0, -22.0)]
    valhalla.info_result = EngineInfo(True, "3.9.3-test", "tileset:2")
    divided = api.post(url, json=body, headers=qa).json()
    assert divided["assessment"]["outcome"] == "incorrect"
    assert divided["assessment"]["reason_code"] == "WRONG_SIDE_OF_ROAD"


def test_engine_outages_are_recorded_and_reported(
    api: TestClient, db: Session, site: Site, valhalla: FakeValhalla
) -> None:
    qa = _headers(api, db, UserRole.QA_ENGINEER)
    config_id = _config(api, qa, VALHALLA_BODY)
    trip = _trip(db, site)
    url = f"/api/v1/trips/{trip.id}/replays"

    valhalla.info_result = EngineInfo(available=False, error="connection refused")
    down = api.post(url, json={"routing_configuration_id": config_id}, headers=qa)
    assert down.status_code == 503
    error = down.json()["error"]
    assert error["code"] == "ROUTING_ENGINE_UNAVAILABLE"
    assert valhalla.calls == 0  # not even tried

    valhalla.info_result = EngineInfo(True, "3.9.3-test", "tileset:1")
    valhalla.status = RouteComputationStatus.ENGINE_ERROR
    broken = api.post(url, json={"routing_configuration_id": config_id}, headers=qa)
    assert broken.status_code == 502
    assert broken.json()["error"]["code"] == "ROUTING_ENGINE_ERROR"

    valhalla.status = RouteComputationStatus.NO_ROUTE
    no_route = api.post(url, json={"routing_configuration_id": config_id}, headers=qa)
    assert no_route.status_code == 201
    assert no_route.json()["computation"]["status"] == "no_route"
    assert no_route.json()["assessment"] is None

    statuses = db.scalars(
        select(RouteComputation.status)
        .where(RouteComputation.trip_id == trip.id)
        .order_by(RouteComputation.computed_at)
    ).all()
    assert statuses == ["engine_unavailable", "engine_error", "no_route"]
    assert error["details"]["computation_id"] in {
        str(i) for i in db.scalars(select(RouteComputation.id)).all()
    }


def test_replay_roles_and_missing_records(api: TestClient, db: Session, site: Site) -> None:
    qa = _headers(api, db, UserRole.QA_ENGINEER)
    config_id = _config(api, qa, FIXTURE_BODY)
    trip = _trip(db, site)
    url = f"/api/v1/trips/{trip.id}/replays"
    body = {"routing_configuration_id": config_id}

    for role in (UserRole.ENGINEERING_MANAGER, UserRole.VEHICLE_OWNER):
        assert api.post(url, json=body, headers=_headers(api, db, role)).status_code == 403
    owner = _headers(api, db, UserRole.VEHICLE_OWNER)
    assert api.get(url, headers=owner).status_code == 403

    unknown_config = api.post(
        url, json={"routing_configuration_id": "00000000-0000-0000-0000-000000000000"},
        headers=qa,
    )
    assert unknown_config.status_code == 422
    assert unknown_config.json()["error"]["code"] == "UNKNOWN_ROUTING_CONFIGURATION"
    unknown_trip = api.post(
        "/api/v1/trips/00000000-0000-0000-0000-000000000000/replays", json=body, headers=qa
    )
    assert unknown_trip.status_code == 404
    assert api.get(
        "/api/v1/route-computations/00000000-0000-0000-0000-000000000000", headers=qa
    ).status_code == 404
    assert db.scalar(select(func.count()).select_from(RouteComputation)) == 0
