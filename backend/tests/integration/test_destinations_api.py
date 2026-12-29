"""Read-only destinations API: listing, search, detail with GeoJSON geometry."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.enums import DestinationCategory, UserRole
from tests.integration.factories import (
    make_arrival_point,
    make_destination,
    make_user_with_password,
)
from tests.integration.site import Site, make_site, point_ewkt
from tests.integration.test_auth_api import login

URL = "/api/v1/destinations"


@pytest.fixture
def headers(api: TestClient, db: Session) -> dict[str, str]:
    return login(api, make_user_with_password(db, UserRole.VEHICLE_OWNER).email)


def test_list_is_sorted_by_name_with_active_point_counts(
    api: TestClient, db: Session, headers: dict[str, str]
) -> None:
    site = make_site(db)
    make_arrival_point(db, site.hospital, label="Old door", is_active=False)
    db.commit()

    body = api.get(URL, headers=headers).json()

    names = [item["name"] for item in body["items"]]
    assert names == sorted(names)
    hospital = next(item for item in body["items"] if item["id"] == str(site.hospital.id))
    assert hospital["active_arrival_point_count"] == 3
    assert hospital["location"]["lat"] > 37


def test_search_and_category_filters(api: TestClient, db: Session, headers: dict[str, str]) -> None:
    make_site(db)
    make_destination(db, name="100% Transit Hub", category=DestinationCategory.TRANSIT)
    db.commit()

    assert api.get(f"{URL}?q=site hosp", headers=headers).json()["total"] == 1
    # '%' is matched literally, not as a wildcard.
    percent = api.get(f"{URL}?q=%25", headers=headers).json()
    assert [item["name"] for item in percent["items"]] == ["100% Transit Hub"]
    transit = api.get(f"{URL}?category=transit", headers=headers).json()
    assert transit["total"] == 1
    assert api.get(f"{URL}?category=airport", headers=headers).status_code == 422


def test_detail_has_footprint_points_and_frontage_lines(
    api: TestClient, db: Session, headers: dict[str, str]
) -> None:
    site: Site = make_site(db)
    make_arrival_point(
        db, site.hospital, label="Old door", is_active=False, location=point_ewkt(10, 0)
    )
    db.commit()

    body = api.get(f"{URL}/{site.hospital.id}", headers=headers).json()

    assert body["footprint"]["type"] == "MultiPolygon"
    assert len(body["footprint"]["coordinates"][0][0]) == 5  # closed ring
    points = body["arrival_points"]
    assert [p["label"] for p in points][0] == "Main entrance, Test Street"  # primary first
    main = points[0]
    assert main["is_primary"] and main["acceptance_radius_m"] == 25.0
    assert main["frontage_line"]["type"] == "LineString"
    assert len(main["frontage_line"]["coordinates"]) == 2
    dock = next(p for p in points if p["kind"] == "loading_dock")
    assert dock["is_acceptable"] is False and dock["frontage_line"] is None
    assert all(p["is_active"] for p in points) and len(points) == 3

    everything = api.get(f"{URL}/{site.hospital.id}?include_inactive=true", headers=headers)
    assert len(everything.json()["arrival_points"]) == 4
    assert everything.json()["active_arrival_point_count"] == 3


def test_unknown_destination_and_anonymous_access(api: TestClient, headers: dict[str, str]) -> None:
    missing = api.get(f"{URL}/00000000-0000-0000-0000-000000000000", headers=headers)
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "DESTINATION_NOT_FOUND"
    assert api.get(URL).status_code == 401
