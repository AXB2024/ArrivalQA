"""Arrival validation through PostGIS and the API: verdicts at ingest, automatic incidents,
re-validation with other thresholds, and who may see what."""

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.enums import IncidentSource, UserRole
from app.core.geo import Coordinate
from app.db.models import ArrivalValidation, Incident
from app.modules.validation.facts import ValidationInput, gather_facts
from app.modules.validation.thresholds import DEFAULT_THRESHOLDS
from tests.integration.factories import make_trip, make_user_with_password
from tests.integration.site import Site, box_ewkt, coord, make_site, point_ewkt
from tests.integration.test_auth_api import login
from tests.telemetry_payloads import trip_payload

INGEST = "/api/v1/telemetry/trips"


@pytest.fixture
def site(db: Session) -> Site:
    return make_site(db)


def _ingest(
    api: TestClient, site: Site, stop: tuple[float, float], **overrides: Any
) -> dict[str, Any]:
    payload = trip_payload(
        requested_destination_id=str(site.hospital.id),
        requested_point=coord(0, 40),
        planned_endpoint=coord(*stop),
        actual_arrival=coord(*stop),
    ) | overrides
    response = api.post(
        INGEST,
        json=payload,
        headers={"X-Ingest-Key": get_settings().telemetry_ingest_key.get_secret_value()},
    )
    assert response.status_code in (200, 201), response.text
    body: dict[str, Any] = response.json()
    body["_payload"] = payload
    return body


def _engineer(
    api: TestClient, db: Session, role: UserRole = UserRole.QA_ENGINEER
) -> dict[str, str]:
    user = make_user_with_password(db, role)
    return login(api, user.email)


# --- Facts are measured by PostGIS -------------------------------------------------------


def test_postgis_measures_distances_sides_and_properties(db: Session, site: Site) -> None:
    across_street = Coordinate.model_validate(coord(0, -20))
    facts = gather_facts(
        db,
        ValidationInput(
            destination_id=site.hospital.id,
            actual=across_street,
            planned=Coordinate.model_validate(coord(0, 0)),
            requested=Coordinate.model_validate(coord(0, 40)),
        ),
        DEFAULT_THRESHOLDS,
    )
    main = next(p for p in facts.points if p.id == site.main.id)
    assert main.actual is not None and main.planned is not None
    assert main.actual.distance_m == pytest.approx(20.0, abs=0.3)
    assert main.actual.crosses_frontage is True
    assert main.actual.frontage_offset_m == pytest.approx(10.0, abs=0.3)
    assert main.planned.crosses_frontage is False
    assert facts.inside_own_footprint is False
    assert facts.planned_to_actual_m == pytest.approx(20.0, abs=0.3)
    assert facts.requested_to_destination_m == pytest.approx(0.0, abs=0.01)
    # The neighbour's entrance is about 231 m away, beyond the 200 m search.
    assert facts.other_point is None

    at_neighbour = gather_facts(
        db,
        ValidationInput(
            destination_id=site.hospital.id,
            actual=Coordinate.model_validate(coord(230, 30)),
            planned=None,
            requested=None,
        ),
        DEFAULT_THRESHOLDS,
    )
    assert at_neighbour.other_footprint is not None
    assert at_neighbour.other_footprint.destination_name == "Neighbour Clinic"
    assert at_neighbour.other_point is not None
    assert at_neighbour.other_point.distance_m == pytest.approx(30.0, abs=0.3)


# --- Verdicts at ingest ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("stop", "outcome", "reason"),
    [
        ((2, 1), "success", "ARRIVED_AT_PRIMARY"),
        ((40, 58), "acceptable_alternate", "ARRIVED_AT_ALTERNATE"),
        ((-40, 68), "incorrect", "ARRIVED_AT_WRONG_POINT"),
        ((0, -20), "incorrect", "WRONG_SIDE_OF_ROAD"),
        ((0, 40), "incorrect", "NOT_AT_ARRIVAL_POINT"),
        ((0, -300), "incorrect", "FAR_FROM_DESTINATION"),
        ((230, 30), "incorrect", "OTHER_PROPERTY"),
    ],
)
def test_ingest_validates_each_trip(
    api: TestClient, site: Site, stop: tuple[float, float], outcome: str, reason: str
) -> None:
    body = _ingest(api, site, stop)
    assert (body["validation_outcome"], body["validation_reason"]) == (outcome, reason)
    assert (body["incident_id"] is not None) == (outcome == "incorrect")


def test_imprecise_and_missing_arrivals_are_unknown_without_incidents(
    api: TestClient, site: Site
) -> None:
    imprecise = _ingest(api, site, (2, 1), arrival_accuracy_m=120.0)
    lost = _ingest(api, site, (2, 1), actual_arrival=None, arrival_accuracy_m=None)
    cancelled = _ingest(api, site, (2, 1), status="cancelled")
    nowhere = _ingest(api, site, (2, 1), requested_destination_id=None)

    assert [b["validation_reason"] for b in (imprecise, lost, cancelled, nowhere)] == [
        "LOW_GPS_ACCURACY",
        "NO_ARRIVAL_LOCATION",
        "TRIP_NOT_COMPLETED",
        "NO_DESTINATION",
    ]
    assert all(b["validation_outcome"] == "unknown" and b["incident_id"] is None
               for b in (imprecise, lost, cancelled, nowhere))


def test_incorrect_arrival_opens_one_auto_detected_incident(
    api: TestClient, db: Session, site: Site
) -> None:
    first = _ingest(api, site, (-40, 68))
    replay = api.post(
        INGEST,
        json=first["_payload"],
        headers={"X-Ingest-Key": get_settings().telemetry_ingest_key.get_secret_value()},
    ).json()

    assert replay["created"] is False
    assert replay["incident_id"] == first["incident_id"]
    assert replay["validation_outcome"] == "incorrect"
    count = db.scalar(
        select(func.count()).select_from(Incident).where(Incident.trip_id == first["trip_id"])
    )
    assert count == 1

    detail = api.get(f"/api/v1/incidents/{first['incident_id']}", headers=_engineer(api, db))
    assert detail.status_code == 200, detail.text
    incident = detail.json()
    assert incident["source"] == IncidentSource.AUTO_DETECTED
    assert incident["category"] == "incorrect_driveway"  # a loading dock
    assert incident["status"] == "reported"
    assert incident["reporter_id"] is None
    assert incident["destination_id"] == str(site.hospital.id)
    assert incident["intended_arrival"] == pytest.approx(coord(0, 0))  # the primary point
    assert incident["software_version"] == "2026.44.0"
    assert "Service door (access: private)" in incident["description"]
    assert incident["validation"] is None
    assert incident["trip_validation"]["reason_code"] == "ARRIVED_AT_WRONG_POINT"
    assert incident["trip_validation"]["attribution"] == "routing_endpoint"
    [history] = incident["history"]
    assert history["from_status"] is None and history["changed_by"] is None
    assert "Auto-detected" in history["note"]


def test_final_approach_failure_is_attributed_to_the_approach(
    api: TestClient, site: Site, db: Session
) -> None:
    body = _ingest(api, site, (-40, 68), planned_endpoint=coord(1, 1))
    validation = api.get(
        f"/api/v1/trips/{body['trip_id']}/validation", headers=_engineer(api, db)
    ).json()
    assert validation["attribution"] == "final_approach"
    assert validation["metrics"]["planned_endpoint_acceptable"] is True
    assert validation["matched_arrival_point_id"] == str(site.dock.id)
    assert validation["engine_version"] == "1.0.0"
    assert validation["thresholds"] == DEFAULT_THRESHOLDS.model_dump(mode="json")


# --- Reading verdicts --------------------------------------------------------------------


def test_owner_cannot_see_verdicts_for_trips_of_other_vehicles(
    api: TestClient, db: Session, site: Site
) -> None:
    body = _ingest(api, site, (2, 1))
    owner = make_user_with_password(db, UserRole.VEHICLE_OWNER)
    response = api.get(
        f"/api/v1/trips/{body['trip_id']}/validation", headers=login(api, owner.email)
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "TRIP_NOT_FOUND"


def test_trip_without_verdict_returns_404(api: TestClient, db: Session) -> None:
    trip = make_trip(db)
    db.commit()
    response = api.get(f"/api/v1/trips/{trip.id}/validation", headers=_engineer(api, db))
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "VALIDATION_NOT_FOUND"


def test_list_filters_and_simulation_agreement(api: TestClient, db: Session, site: Site) -> None:
    _ingest(api, site, (2, 1), simulation_label="success")
    _ingest(api, site, (-40, 68), simulation_label="recurring_failure")
    _ingest(api, site, (40, 58), simulation_label="success")  # engine says alternate
    headers = _engineer(api, db, UserRole.ENGINEERING_MANAGER)

    incorrect = api.get("/api/v1/validations?outcome=incorrect", headers=headers).json()
    assert incorrect["total"] == 1
    [item] = incorrect["items"]
    assert item["simulation_label"] == "recurring_failure" and item["is_simulated"] is True
    assert item["external_trip_id"].startswith("test-")
    by_reason = api.get(
        "/api/v1/validations?reason_code=ARRIVED_AT_ALTERNATE", headers=headers
    ).json()
    assert by_reason["total"] == 1
    assert api.get("/api/v1/validations?reason_code=NOPE", headers=headers).status_code == 422

    agreement = api.get("/api/v1/validations/simulation-agreement", headers=headers).json()
    assert (agreement["total"], agreement["agreeing"]) == (3, 2)
    assert agreement["agreement_rate"] == pytest.approx(0.6667)
    mismatch = [cell for cell in agreement["cells"] if not cell["agrees"]]
    assert mismatch == [
        {
            "simulation_label": "success",
            "expected_outcome": "success",
            "outcome": "acceptable_alternate",
            "count": 1,
            "agrees": False,
        }
    ]


def test_owners_cannot_list_verdicts(api: TestClient, db: Session) -> None:
    owner = _engineer(api, db, UserRole.VEHICLE_OWNER)
    response = api.get("/api/v1/validations", headers=owner)
    assert response.status_code == 403


def test_thresholds_endpoint_shows_defaults(api: TestClient, db: Session) -> None:
    owner = make_user_with_password(db, UserRole.VEHICLE_OWNER)
    body = api.get("/api/v1/validations/thresholds", headers=login(api, owner.email)).json()
    assert body["engine_version"] == "1.0.0"
    assert body["thresholds"]["default_acceptance_radius_m"] == 30.0
    assert body["thresholds_hash"] == DEFAULT_THRESHOLDS.digest()


# --- Re-validation -----------------------------------------------------------------------


def test_revalidation_with_other_thresholds_becomes_current_without_new_incidents(
    api: TestClient, db: Session, site: Site
) -> None:
    body = _ingest(api, site, (0, 40))  # on the property, 40 m from the main entrance
    url = f"/api/v1/trips/{body['trip_id']}/validation"
    headers = _engineer(api, db, UserRole.NAVIGATION_ENGINEER)

    wider = api.post(url, json={"radius_scale": 2.0}, headers=headers)
    assert wider.status_code == 200, wider.text
    run = wider.json()
    assert run["created"] is True
    assert run["validation"]["outcome"] == "success"
    assert run["validation"]["thresholds"]["radius_scale"] == 2.0
    assert run["incident_id"] == body["incident_id"]  # opened by the default run; kept

    again = api.post(url, json={"radius_scale": 2.0}, headers=headers).json()
    assert again["created"] is False
    assert again["validation"]["id"] == run["validation"]["id"]

    default = api.post(url, headers=headers).json()
    assert default["created"] is False
    assert default["validation"]["outcome"] == "incorrect"
    assert api.get(url, headers=headers).json()["id"] == default["validation"]["id"]

    runs = db.scalars(
        select(ArrivalValidation).where(ArrivalValidation.trip_id == body["trip_id"])
    ).all()
    assert len(runs) == 2
    assert sum(run.is_current for run in runs) == 1
    old = api.get(f"/api/v1/validations/{run['validation']['id']}", headers=headers).json()
    assert old["is_current"] is False


def test_revalidation_rejects_bad_thresholds_and_wrong_roles(
    api: TestClient, db: Session, site: Site
) -> None:
    body = _ingest(api, site, (2, 1))
    url = f"/api/v1/trips/{body['trip_id']}/validation"
    engineer = _engineer(api, db)
    assert api.post(url, json={"radius_scale": 99}, headers=engineer).status_code == 422
    assert api.post(url, json={"unknown": 1}, headers=engineer).status_code == 422
    for role in (UserRole.VEHICLE_OWNER, UserRole.ENGINEERING_MANAGER):
        assert api.post(url, headers=_engineer(api, db, role)).status_code == 403
    missing = api.post(
        "/api/v1/trips/00000000-0000-0000-0000-000000000000/validation", headers=engineer
    )
    assert missing.status_code == 404


def test_changed_destination_data_gives_a_new_verdict(
    api: TestClient, db: Session, site: Site
) -> None:
    body = _ingest(api, site, (0, 40), simulation_label="success")  # 40 m from the main entrance
    url = f"/api/v1/trips/{body['trip_id']}/validation"
    headers = _engineer(api, db)
    assert body["validation_outcome"] == "incorrect"
    original = api.post(url, headers=headers).json()
    assert original["created"] is False

    site.main.location = point_ewkt(0, 38)  # the entrance's position is corrected
    db.commit()
    corrected = api.post(url, headers=headers).json()
    assert corrected["created"] is True
    assert corrected["validation"]["outcome"] == "success"
    assert corrected["validation"]["is_current"] is True
    assert api.post(url, headers=headers).json()["created"] is False

    # Only the newest default verdict counts.
    agreement_url = "/api/v1/validations/simulation-agreement"
    agreement = api.get(agreement_url, headers=headers).json()
    assert (agreement["total"], agreement["agreeing"]) == (1, 1)

    # Undoing the change brings the first verdict back instead of storing a third.
    site.main.location = point_ewkt(0, 0)
    db.commit()
    undone = api.post(url, headers=headers).json()
    assert undone["created"] is False
    assert undone["validation"]["id"] == original["validation"]["id"]
    agreement = api.get(agreement_url, headers=headers).json()
    assert (agreement["total"], agreement["agreeing"]) == (1, 0)


def test_changed_neighbour_gives_a_new_verdict(api: TestClient, db: Session, site: Site) -> None:
    body = _ingest(api, site, (2, 1))
    url = f"/api/v1/trips/{body['trip_id']}/validation"
    headers = _engineer(api, db)

    site.neighbour.footprint = box_ewkt(-20, -5, 20, 5)  # now covers the stop
    site.hospital.footprint = None
    db.commit()

    run = api.post(url, headers=headers).json()
    assert run["created"] is True
    assert run["validation"]["reason_code"] == "OTHER_PROPERTY"


def test_verdict_without_a_fingerprint_is_not_reused(
    api: TestClient, db: Session, site: Site
) -> None:
    body = _ingest(api, site, (2, 1))
    db.execute(update(ArrivalValidation).values(facts_hash=None))  # stored before migration 0004
    db.commit()
    url = f"/api/v1/trips/{body['trip_id']}/validation"
    headers = _engineer(api, db)

    assert api.post(url, headers=headers).json()["created"] is True
    assert api.post(url, headers=headers).json()["created"] is False
