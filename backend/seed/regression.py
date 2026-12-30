"""Seed routing configurations and regression test scenarios from the simulated history.

    docker compose exec backend python -m seed.regression

Needs seeded destinations, simulated trips (`make simulate`) and the demo accounts
(`make seed-users`): tests are created by qa.engineer@example.com. Safe to re-run:
configurations and tests that already exist are kept.

Configurations: three fixture builds (see seed/build_routing_fixtures.py) and two Valhalla
setups that differ only in the side-of-street preference: `preferred_side: same`, which is
the baseline to compare other Valhalla setups against (D-7.19), and the engine default.

Tests (at least 30, all expecting success at the primary arrival point):
- from incidents: the two earliest auto-detected incidents with a trip at each designed
  hotspot or regression destination, from that trip's origin;
- from successful trips: the first two simulated success trips (by trip id) at every
  destination, from their origins.
"""

import sys
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_session_factory
from app.core.enums import (
    IncidentSource,
    PreferredSide,
    RoutingEngine,
    SimulationLabel,
)
from app.core.errors import ConflictError
from app.core.geo import coordinate_from_wkb
from app.modules.destinations.models import Destination
from app.modules.incidents.models import Incident
from app.modules.regression import service as regression_service
from app.modules.regression.schemas import RegressionTestCreate
from app.modules.routing import service as routing_service
from app.modules.routing.schemas import RoutingConfigurationCreate
from app.modules.trips.models import Trip
from app.modules.users.models import User
from seed.ids import destination_id
from simulator.scenarios import RECURRING_HOTSPOTS, REGRESSIONS

QA_EMAIL = "qa.engineer@example.com"
INCIDENT_TESTS_PER_DESTINATION = 2
SUCCESS_TESTS_PER_DESTINATION = 2

CONFIGURATIONS: tuple[RoutingConfigurationCreate, ...] = (
    *(
        RoutingConfigurationCreate(
            name="sim-nav-fixture",
            version=build,
            engine=RoutingEngine.FIXTURE,
            fixture_ref=f"sim-nav-{build}.json",
        )
        for build in ("2026.44.0", "2026.48.2", "2026.50.0")
    ),
    # Engine default: Valhalla may arrive with the destination across a two-way street.
    RoutingConfigurationCreate(
        name="valhalla-auto", version="1", engine=RoutingEngine.VALHALLA, costing="auto"
    ),
    # The baseline: arrive on the destination's side of the street.
    RoutingConfigurationCreate(
        name="valhalla-auto-same-side",
        version="1",
        engine=RoutingEngine.VALHALLA,
        costing="auto",
        preferred_side=PreferredSide.SAME,
    ),
)


@dataclass(frozen=True)
class Counts:
    created: int = 0
    kept: int = 0


def seed_configurations(db: Session) -> Counts:
    created = kept = 0
    for body in CONFIGURATIONS:
        _, was_created = routing_service.create_config(db, None, body)
        created += was_created
        kept += not was_created
    return Counts(created, kept)


def _test_bodies(db: Session) -> list[RegressionTestCreate]:
    names = dict(db.execute(select(Destination.id, Destination.name)).tuples().all())
    bodies: list[RegressionTestCreate] = []

    for key in sorted(set(RECURRING_HOTSPOTS) | set(REGRESSIONS)):
        dest_id = destination_id(key)
        rows = db.execute(
            select(Incident.id, Trip.external_trip_id)
            .join(Trip, Trip.id == Incident.trip_id)
            .where(
                Incident.destination_id == dest_id,
                Incident.source == IncidentSource.AUTO_DETECTED,
            )
            .order_by(Incident.occurred_at, Incident.id)
            .limit(INCIDENT_TESTS_PER_DESTINATION)
        ).all()
        for incident_id, external_id in rows:
            bodies.append(
                RegressionTestCreate(
                    name=f"{names[dest_id]} · incident on {external_id}",
                    description="From an auto-detected incident: the route from the trip's "
                    "origin should end at the primary arrival point.",
                    incident_id=incident_id,
                )
            )

    for dest_id in sorted(names, key=lambda d: names[d]):
        trips = db.execute(
            select(Trip.external_trip_id, Trip.origin)
            .where(
                Trip.requested_destination_id == dest_id,
                Trip.simulation_label == SimulationLabel.SUCCESS,
            )
            .order_by(Trip.external_trip_id)
            .limit(SUCCESS_TESTS_PER_DESTINATION)
        ).all()
        for external_id, origin in trips:
            bodies.append(
                RegressionTestCreate(
                    name=f"{names[dest_id]} · success on {external_id}",
                    description="From a successful simulated trip: the route from its origin "
                    "should keep ending at the primary arrival point.",
                    origin=coordinate_from_wkb(origin),
                    destination_id=dest_id,
                )
            )
    return bodies


def seed_tests(db: Session, author: User) -> Counts:
    created = kept = 0
    for body in _test_bodies(db):
        try:
            regression_service.create_test(db, author, body)
            created += 1
        except ConflictError:
            db.rollback()
            kept += 1
    return Counts(created, kept)


def main() -> int:
    with get_session_factory()() as db:
        author = db.scalar(select(User).where(User.email == QA_EMAIL))
        if author is None:
            print(f"{QA_EMAIL} not found: run `make seed-users` first.", file=sys.stderr)
            return 1
        configs = seed_configurations(db)
        tests = seed_tests(db, author)
    print(f"Routing configurations: {configs.created} created, {configs.kept} kept.")
    print(f"Regression tests: {tests.created} created, {tests.kept} kept.")
    if tests.created + tests.kept < 30:
        print("Fewer than 30 tests: simulate more trips first (`make simulate`).",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
