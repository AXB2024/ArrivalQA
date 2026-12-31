"""Incident reporting by owners, idempotent retries, visibility, and the engineer lifecycle
with optimistic locking and history."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text, update
from sqlalchemy.orm import Session

from app.core.enums import IncidentSource, IncidentStatus, UserRole, VehicleModel
from app.db.models import Incident, User, Vehicle
from app.modules.incidents import service as incidents_service
from tests.integration.factories import (
    make_incident,
    make_trip,
    make_user_with_password,
    make_vehicle,
)
from tests.integration.site import Site, coord, make_site
from tests.integration.test_auth_api import login

URL = "/api/v1/incidents"


@pytest.fixture
def site(db: Session) -> Site:
    return make_site(db)


def _owner_with_vehicle(db: Session) -> tuple[User, Vehicle]:
    owner = make_user_with_password(db, UserRole.VEHICLE_OWNER)
    vehicle = make_vehicle(db, owner_id=owner.id, is_simulated=False, model=VehicleModel.MODEL_3)
    db.commit()
    return owner, vehicle


def _report(vehicle: Vehicle, **overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "vehicle_id": str(vehicle.id),
        "intended_destination_text": "Site Hospital main entrance",
        "intended_arrival": coord(0, 0),
        "actual_arrival": coord(-40, 68),  # the private service door
        "occurred_at": (datetime.now(UTC) - timedelta(hours=2)).isoformat(),
        "description": "Navigation took me to the staff service door.",
        "category": "incorrect_entrance",
    }
    return values | overrides


def _headers(api: TestClient, user: User) -> dict[str, str]:
    return login(api, user.email)


# --- Reporting ---------------------------------------------------------------------------


def test_owner_report_is_stored_validated_and_snapshotted(
    api: TestClient, db: Session, site: Site
) -> None:
    owner, vehicle = _owner_with_vehicle(db)

    response = api.post(URL, json=_report(vehicle), headers=_headers(api, owner))

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["source"] == "owner_report" and body["status"] == "reported"
    assert body["reporter_id"] == str(owner.id)
    assert body["vehicle_model"] == "model_3"
    assert body["software_version"]  # copied from the vehicle at report time
    assert body["is_simulated"] is False and body["lock_version"] == 1
    # No destination id given: matched from the intended arrival.
    assert body["destination_id"] == str(site.hospital.id)
    assert body["validation"]["subject_type"] == "incident"
    assert body["validation"]["outcome"] == "incorrect"
    assert body["validation"]["reason_code"] == "ARRIVED_AT_WRONG_POINT"
    assert body["validation"]["attribution"] == "indeterminate"  # no trip, no planned route
    assert body["trip_validation"] is None
    [history] = body["history"]
    assert (history["from_status"], history["to_status"]) == (None, "reported")
    assert history["changed_by"] == str(owner.id)


def test_report_far_from_any_destination_is_judged_unknown(
    api: TestClient, db: Session, site: Site
) -> None:
    owner, vehicle = _owner_with_vehicle(db)
    report = _report(vehicle, intended_arrival=coord(5000, 5000), actual_arrival=coord(5000, 5010))
    body = api.post(URL, json=report, headers=_headers(api, owner)).json()
    assert body["destination_id"] is None
    assert body["validation"]["reason_code"] == "NO_DESTINATION"


def test_report_linked_to_a_trip_uses_its_version_destination_and_route(
    api: TestClient, db: Session, site: Site
) -> None:
    owner, vehicle = _owner_with_vehicle(db)
    trip = make_trip(
        db,
        vehicle_id=vehicle.id,
        software_version_id=vehicle.software_version_id,
        is_simulated=False,
        requested_destination_id=site.hospital.id,
        planned_endpoint=f"SRID=4326;POINT({coord(1, 1)['lon']} {coord(1, 1)['lat']})",
    )
    db.commit()

    body = api.post(
        URL, json=_report(vehicle, trip_id=str(trip.id)), headers=_headers(api, owner)
    ).json()

    assert body["trip_id"] == str(trip.id)
    assert body["destination_id"] == str(site.hospital.id)
    assert body["validation"]["attribution"] == "final_approach"


def test_idempotency_key_replays_and_rejects_reuse(
    api: TestClient, db: Session, site: Site
) -> None:
    owner, vehicle = _owner_with_vehicle(db)
    headers = _headers(api, owner) | {"Idempotency-Key": "report-123"}
    report = _report(vehicle)

    first = api.post(URL, json=report, headers=headers)
    retry = api.post(URL, json=report, headers=headers)
    changed = api.post(URL, json=report | {"description": "Something else"}, headers=headers)

    assert first.status_code == 201
    assert retry.status_code == 200
    assert retry.json()["id"] == first.json()["id"]
    assert changed.status_code == 409
    assert changed.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"
    # Without a key, two submissions are two reports.
    plain = _headers(api, owner)
    assert api.post(URL, json=report, headers=plain).json()["id"] != first.json()["id"]
    bad_key = api.post(URL, json=report, headers=plain | {"Idempotency-Key": "has space"})
    assert bad_key.status_code == 422


def test_report_validation_errors(api: TestClient, db: Session, site: Site) -> None:
    owner, vehicle = _owner_with_vehicle(db)
    headers = _headers(api, owner)
    stranger_vehicle = make_vehicle(db, is_simulated=False)
    other_trip = make_trip(db)
    db.commit()

    cases: list[tuple[dict[str, Any], int, str]] = [
        (_report(stranger_vehicle), 404, "VEHICLE_NOT_FOUND"),
        (_report(vehicle, trip_id=str(other_trip.id)), 404, "TRIP_NOT_FOUND"),
        (
            _report(vehicle, destination_id="00000000-0000-0000-0000-000000000000"),
            422,
            "UNKNOWN_DESTINATION",
        ),
        (
            _report(vehicle, occurred_at=(datetime.now(UTC) + timedelta(hours=1)).isoformat()),
            422,
            "VALIDATION_ERROR",
        ),
        (_report(vehicle, occurred_at="2026-11-02T10:00:00"), 422, "VALIDATION_ERROR"),
        (_report(vehicle, category="bad_weather"), 422, "VALIDATION_ERROR"),
        (_report(vehicle, description=" "), 422, "VALIDATION_ERROR"),
        (_report(vehicle, software_version="2026.1"), 422, "VALIDATION_ERROR"),
    ]
    for payload, status_code, code in cases:
        response = api.post(URL, json=payload, headers=headers)
        assert response.status_code == status_code, (payload, response.text)
        assert response.json()["error"]["code"] == code


@pytest.mark.parametrize(
    "role", [UserRole.NAVIGATION_ENGINEER, UserRole.QA_ENGINEER, UserRole.ENGINEERING_MANAGER]
)
def test_only_owners_report(api: TestClient, db: Session, role: UserRole) -> None:
    user = make_user_with_password(db, role)
    vehicle = make_vehicle(db)
    db.commit()
    response = api.post(URL, json=_report(vehicle), headers=_headers(api, user))
    assert response.status_code == 403


# --- Visibility --------------------------------------------------------------------------


def test_owners_see_only_their_own_reports(api: TestClient, db: Session, site: Site) -> None:
    alice, alice_vehicle = _owner_with_vehicle(db)
    bob, bob_vehicle = _owner_with_vehicle(db)
    alice_report = api.post(URL, json=_report(alice_vehicle), headers=_headers(api, alice)).json()
    api.post(URL, json=_report(bob_vehicle), headers=_headers(api, bob))
    make_incident(db)  # auto-detected, simulated
    db.commit()

    alice_list = api.get(URL, headers=_headers(api, alice)).json()
    assert [item["id"] for item in alice_list["items"]] == [alice_report["id"]]
    hidden = api.get(f"{URL}/{alice_report['id']}", headers=_headers(api, bob))
    assert hidden.status_code == 404
    assert hidden.json()["error"]["code"] == "INCIDENT_NOT_FOUND"

    manager = make_user_with_password(db, UserRole.ENGINEERING_MANAGER)
    everything = api.get(URL, headers=_headers(api, manager)).json()
    assert everything["total"] == 3
    owner_reports = api.get(f"{URL}?source=owner_report", headers=_headers(api, manager)).json()
    assert owner_reports["total"] == 2
    simulated = api.get(f"{URL}?is_simulated=true", headers=_headers(api, manager)).json()
    assert simulated["total"] == 1


def _detected(db: Session, vehicle: Vehicle) -> Incident:
    incident = make_incident(
        db,
        vehicle_id=vehicle.id,
        software_version_id=vehicle.software_version_id,
        is_simulated=False,
    )
    db.commit()
    return incident


def test_owners_see_incidents_detected_on_their_own_vehicles(
    api: TestClient, db: Session, site: Site
) -> None:
    alice, alice_vehicle = _owner_with_vehicle(db)
    bob, bob_vehicle = _owner_with_vehicle(db)
    detected = _detected(db, alice_vehicle)
    _detected(db, bob_vehicle)
    headers = _headers(api, alice)
    report = api.post(URL, json=_report(alice_vehicle), headers=headers).json()

    both = api.get(URL, headers=headers).json()
    assert both["total"] == 2
    assert {item["id"] for item in both["items"]} == {str(detected.id), report["id"]}
    only_detected = api.get(f"{URL}?source=auto_detected", headers=headers).json()
    assert [item["id"] for item in only_detected["items"]] == [str(detected.id)]
    # A filter can only narrow what an owner sees, never reach another owner's vehicle.
    assert api.get(f"{URL}?vehicle_id={bob_vehicle.id}", headers=headers).json()["total"] == 0

    detail = api.get(f"{URL}/{detected.id}", headers=headers)
    assert detail.status_code == 200, detail.text
    assert detail.json()["source"] == IncidentSource.AUTO_DETECTED
    assert api.get(f"{URL}/{detected.id}", headers=_headers(api, bob)).status_code == 404


def test_after_a_vehicle_changes_owner_reports_stay_with_their_reporter(
    api: TestClient, db: Session, site: Site
) -> None:
    alice, vehicle = _owner_with_vehicle(db)
    bob, _ = _owner_with_vehicle(db)
    report = api.post(URL, json=_report(vehicle), headers=_headers(api, alice)).json()
    detected = _detected(db, vehicle)
    vehicle.owner_id = bob.id
    db.commit()

    def visible(user: User) -> list[str]:
        items = api.get(URL, headers=_headers(api, user)).json()["items"]
        return [item["id"] for item in items]

    assert visible(alice) == [report["id"]]
    assert visible(bob) == [str(detected.id)]


# --- Lifecycle ---------------------------------------------------------------------------


def _patch(
    api: TestClient, headers: dict[str, str], incident: dict[str, Any], **changes: Any
) -> Any:
    return api.patch(
        f"{URL}/{incident['id']}",
        json={"lock_version": incident["lock_version"]} | changes,
        headers=headers,
    )


@pytest.fixture
def reported(api: TestClient, db: Session, site: Site) -> dict[str, Any]:
    owner, vehicle = _owner_with_vehicle(db)
    body: dict[str, Any] = api.post(URL, json=_report(vehicle), headers=_headers(api, owner)).json()
    return body


def test_full_lifecycle_writes_history_and_bumps_lock_version(
    api: TestClient, db: Session, reported: dict[str, Any]
) -> None:
    nav = make_user_with_password(db, UserRole.NAVIGATION_ENGINEER)
    qa = make_user_with_password(db, UserRole.QA_ENGINEER)
    incident = reported
    steps = [
        (nav, {"status": "under_investigation", "assigned_to": str(nav.id), "note": "Looking."}),
        (nav, {"status": "confirmed", "note": "Reproduced on the map."}),
        (qa, {"status": "pending_validation", "assigned_to": str(qa.id)}),
        (qa, {"status": "resolved", "resolution_reason": "fixed", "note": "Fixed in 2026.50."}),
    ]
    for user, changes in steps:
        response = _patch(api, _headers(api, user), incident, **changes)
        assert response.status_code == 200, response.text
        assert response.json()["lock_version"] == incident["lock_version"] + 1
        incident = response.json()

    assert incident["status"] == "resolved"
    assert incident["resolution_reason"] == "fixed"
    assert incident["assigned_to"] == str(qa.id)
    history = incident["history"]
    assert [(h["from_status"], h["to_status"]) for h in history] == [
        (None, "reported"),
        ("reported", "under_investigation"),
        ("under_investigation", "confirmed"),
        ("confirmed", "pending_validation"),
        ("pending_validation", "resolved"),
    ]
    assert [h["changed_by"] for h in history[1:]] == [str(nav.id), str(nav.id), str(qa.id),
                                                      str(qa.id)]
    assert history[4]["note"] == "Fixed in 2026.50."
    assert history[3]["note"] is None

    reopened = _patch(api, _headers(api, nav), incident, status="under_investigation")
    assert reopened.status_code == 200
    assert reopened.json()["resolution_reason"] is None


def test_stale_lock_version_is_a_conflict(
    api: TestClient, db: Session, reported: dict[str, Any]
) -> None:
    headers = _headers(api, make_user_with_password(db, UserRole.QA_ENGINEER))
    assert _patch(api, headers, reported, status="under_investigation").status_code == 200
    stale = _patch(api, headers, reported, status="resolved", resolution_reason="duplicate")
    assert stale.status_code == 409
    error = stale.json()["error"]
    assert error["code"] == "INCIDENT_VERSION_CONFLICT"
    assert error["details"] == {"current_lock_version": 2}


def test_concurrent_writer_between_read_and_write_is_a_conflict(
    api: TestClient, db: Session, reported: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both requests read version 1; the other one commits first, so ours updates no row."""
    original = incidents_service.repository.get_model
    raced = False

    def get_then_race(session: Session, incident_id: Any) -> Incident | None:
        nonlocal raced
        incident = original(session, incident_id)
        if not raced:
            raced = True
            session.execute(
                update(Incident)
                .where(Incident.id == incident_id)
                .values(lock_version=Incident.lock_version + 1)
                .execution_options(synchronize_session=False)
            )
        return incident

    monkeypatch.setattr(incidents_service.repository, "get_model", get_then_race)
    headers = _headers(api, make_user_with_password(db, UserRole.QA_ENGINEER))
    response = _patch(api, headers, reported, status="under_investigation")

    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "INCIDENT_VERSION_CONFLICT"


@pytest.mark.parametrize(
    ("changes", "status_code", "code"),
    [
        ({"status": "confirmed"}, 409, "INVALID_STATUS_TRANSITION"),
        ({"status": "reported"}, 409, "INVALID_STATUS_TRANSITION"),
        ({"status": "resolved"}, 422, "RESOLUTION_REASON_REQUIRED"),
        ({"status": "resolved", "resolution_reason": "fixed"}, 409,
         "INVALID_STATUS_TRANSITION"),
        ({"status": "under_investigation", "resolution_reason": "duplicate"}, 422,
         "RESOLUTION_REASON_NOT_ALLOWED"),
        ({"note": "just a note"}, 422, "NOTE_REQUIRES_STATUS_CHANGE"),
        ({"resolution_reason": "duplicate"}, 422, "RESOLUTION_REASON_NOT_ALLOWED"),
        ({}, 422, "NO_CHANGES"),
        ({"status": "closed"}, 422, "VALIDATION_ERROR"),
        ({"lock_version": 0}, 422, "VALIDATION_ERROR"),
    ],
)
def test_invalid_changes_are_refused(
    api: TestClient,
    db: Session,
    reported: dict[str, Any],
    changes: dict[str, Any],
    status_code: int,
    code: str,
) -> None:
    headers = _headers(api, make_user_with_password(db, UserRole.NAVIGATION_ENGINEER))
    response = _patch(api, headers, reported, **changes)
    assert response.status_code == status_code, response.text
    assert response.json()["error"]["code"] == code
    unchanged = api.get(f"{URL}/{reported['id']}", headers=headers).json()
    assert unchanged["lock_version"] == 1 and len(unchanged["history"]) == 1


def test_invalid_transition_lists_the_allowed_moves(
    api: TestClient, db: Session, reported: dict[str, Any]
) -> None:
    headers = _headers(api, make_user_with_password(db, UserRole.QA_ENGINEER))
    details = _patch(api, headers, reported, status="pending_validation").json()["error"]["details"]
    assert details == {
        "from": "reported",
        "to": "pending_validation",
        "allowed": ["resolved", "under_investigation"],
    }


def test_assignment_must_name_an_active_engineer(
    api: TestClient, db: Session, reported: dict[str, Any]
) -> None:
    engineer = make_user_with_password(db, UserRole.QA_ENGINEER)
    manager = make_user_with_password(db, UserRole.ENGINEERING_MANAGER)
    inactive = make_user_with_password(db, UserRole.QA_ENGINEER, is_active=False)
    headers = _headers(api, engineer)

    for assignee in (manager.id, inactive.id, "00000000-0000-0000-0000-000000000000"):
        refused = _patch(api, headers, reported, assigned_to=str(assignee))
        assert refused.status_code == 422
        assert refused.json()["error"]["code"] == "INVALID_ASSIGNEE"

    assigned = _patch(api, headers, reported, assigned_to=str(engineer.id))
    assert assigned.status_code == 200 and assigned.json()["assigned_to"] == str(engineer.id)
    unassigned = _patch(api, headers, assigned.json(), assigned_to=None)
    assert unassigned.status_code == 200 and unassigned.json()["assigned_to"] is None
    # Assignment is not a status change, so it adds no history row.
    assert len(unassigned.json()["history"]) == 1


@pytest.mark.parametrize("role", [UserRole.VEHICLE_OWNER, UserRole.ENGINEERING_MANAGER])
def test_owners_and_managers_cannot_change_incidents(
    api: TestClient, db: Session, reported: dict[str, Any], role: UserRole
) -> None:
    headers = _headers(api, make_user_with_password(db, role))
    assert _patch(api, headers, reported, status="under_investigation").status_code == 403


def test_unknown_incident_is_404(api: TestClient, db: Session) -> None:
    headers = _headers(api, make_user_with_password(db, UserRole.QA_ENGINEER))
    missing = {"id": "00000000-0000-0000-0000-000000000000", "lock_version": 1}
    assert _patch(api, headers, missing, status="confirmed").status_code == 404
    assert api.get(f"{URL}/{missing['id']}", headers=headers).status_code == 404


def test_history_survives_in_order_in_the_database(
    api: TestClient, db: Session, reported: dict[str, Any]
) -> None:
    headers = _headers(api, make_user_with_password(db, UserRole.QA_ENGINEER))
    _patch(api, headers, reported, status=IncidentStatus.RESOLVED.value,
           resolution_reason="duplicate")
    rows = db.execute(
        text("SELECT to_status FROM incident_history WHERE incident_id = :id ORDER BY changed_at"),
        {"id": reported["id"]},
    ).scalars().all()
    assert rows == ["reported", "resolved"]
