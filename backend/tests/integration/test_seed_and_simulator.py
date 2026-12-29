from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.enums import FailureAttribution, SimulationLabel, ValidationOutcome
from app.modules.clustering.service import get_cluster, run_clustering
from app.modules.destinations.models import Destination, DestinationArrivalPoint
from app.modules.incidents.models import Incident
from app.modules.trips.models import Trip
from app.modules.validation.models import ArrivalValidation
from app.modules.validation.service import EXPECTED_OUTCOME
from seed.destinations import load_destinations as load_seed
from seed.destinations import read_destinations
from seed.ids import destination_id
from simulator.client import send_trips
from simulator.scenarios import generate_trips


def _seed(db: Session) -> None:
    load_seed(db, read_destinations())
    db.commit()


def test_loading_twice_gives_the_same_rows(db: Session) -> None:
    files = read_destinations()
    _seed(db)
    first = db.scalar(select(func.count()).select_from(DestinationArrivalPoint))

    _seed(db)

    assert db.scalar(select(func.count()).select_from(DestinationArrivalPoint)) == first
    stored = db.get(Destination, destination_id(files[0].seed.key))
    assert stored is not None and stored.name == files[0].seed.name


def test_points_dropped_from_the_file_are_deactivated_and_primary_can_move(db: Session) -> None:
    files = read_destinations()
    _seed(db)
    target = files[0]
    points = target.seed.arrival_points
    # New file version: the old primary disappears and the second point becomes primary.
    edited = target.seed.model_copy(update={"arrival_points": [
        points[1].model_copy(update={"is_primary": True}), *points[2:]
    ]})
    load_seed(db, [type(target)(edited, target.location)])
    db.commit()

    rows = db.scalars(
        select(DestinationArrivalPoint).where(
            DestinationArrivalPoint.destination_id == destination_id(target.seed.key)
        )
    ).all()
    by_label = {row.label: row for row in rows}
    assert by_label[points[0].label].is_active is False
    assert by_label[points[0].label].is_primary is False
    assert by_label[points[1].label].is_primary is True
    assert len(rows) == len(points)  # deactivated, not deleted


def test_seeded_geometry_is_plausible(db: Session) -> None:
    _seed(db)

    # Every arrival point lies within 150 m of its hospital's footprint.
    far = db.execute(text("""
        SELECT p.label FROM destination_arrival_points p
        JOIN destinations d ON d.id = p.destination_id
        WHERE NOT ST_DWithin(p.location, d.footprint, 150)
    """)).all()
    assert far == []

    # Frontage lines run close to their entrance and are 35-85 m long (shorter at street ends).
    frontage = db.execute(text("""
        SELECT max(ST_Distance(location, frontage_line)), min(ST_Length(frontage_line)),
               max(ST_Length(frontage_line))
        FROM destination_arrival_points WHERE frontage_line IS NOT NULL
    """)).one()
    assert frontage[0] <= 60
    assert frontage[1] >= 35 and frontage[2] <= 85


def test_simulated_trips_ingest_once_and_replay_on_rerun(api: TestClient, db: Session) -> None:
    _seed(db)
    trips = generate_trips(1234, 30)
    api.headers["X-Ingest-Key"] = get_settings().telemetry_ingest_key.get_secret_value()

    first = send_trips(api, trips)
    second = send_trips(api, trips)

    assert first == {"created": 30}
    assert second == {"replayed": 30}
    stored = db.scalars(select(Trip).where(Trip.external_trip_id.like("sim-s1234-%"))).all()
    assert len(stored) == 30
    assert all(trip.is_simulated and trip.simulation_label is not None for trip in stored)
    assert all(trip.requested_destination_id is not None for trip in stored)


def test_validation_agrees_with_the_simulators_ground_truth(api: TestClient, db: Session) -> None:
    """Every simulated trip is validated at ingest. Verdicts match the intended label, with
    two known exceptions where the engine is right about the data and the label isn't
    decidable or isn't true:

    - a "neighbouring block" wrong place can land inside an acceptable car park's radius;
    - a "success" stop can be nearer an acceptable door that is only metres from the primary
      (Kaiser Geary's main and side doors are 5.6 m apart), which reads as an alternate.

    Attribution matches how the simulator broke the trip: a planned endpoint at the primary
    point is a final-approach failure, any other a routing one."""
    _seed(db)
    trips = generate_trips(77, 120)
    api.headers["X-Ingest-Key"] = get_settings().telemetry_ingest_key.get_secret_value()
    assert send_trips(api, trips) == {"created": 120}

    primaries = {
        str(destination_id(loaded.seed.key)): next(
            p.location for p in loaded.seed.arrival_points if p.is_primary
        )
        for loaded in read_destinations()
    }
    rows = db.execute(
        select(Trip.external_trip_id, ArrivalValidation)
        .join(ArrivalValidation, ArrivalValidation.trip_id == Trip.id)
        .where(Trip.external_trip_id.like("sim-s77-%"), ArrivalValidation.is_current)
    ).all()
    verdicts = {external_id: validation for external_id, validation in rows}
    assert len(verdicts) == 120

    incidents = db.scalar(
        select(func.count()).select_from(Incident).where(
            Incident.trip_id.in_(select(Trip.id).where(Trip.external_trip_id.like("sim-s77-%")))
        )
    )
    assert incidents == sum(v.outcome == ValidationOutcome.INCORRECT for v in verdicts.values())

    for trip in trips:
        validation = verdicts[trip["external_trip_id"]]
        label = SimulationLabel(trip["simulation_label"])
        expected = EXPECTED_OUTCOME[label]
        if validation.outcome != expected:
            assert validation.reason_code == "ARRIVED_AT_ALTERNATE", trip["external_trip_id"]
            if label == SimulationLabel.SUCCESS:
                # Success trips plan to the primary point, so the matched alternate's
                # planned distance is its distance from the primary.
                matched = next(
                    p for p in validation.metrics["points"]
                    if p["id"] == str(validation.matched_arrival_point_id)
                )
                assert matched["planned_distance_m"] <= 10.0, trip["external_trip_id"]
            else:
                assert label == SimulationLabel.INCORRECT_ARRIVAL, trip["external_trip_id"]
            continue
        if expected == ValidationOutcome.INCORRECT:
            planned = trip["planned_endpoint"]
            primary = primaries[trip["requested_destination_id"]]
            at_primary = (planned["lon"], planned["lat"]) == (
                round(primary[0], 7),
                round(primary[1], 7),
            )
            assert validation.attribution == (
                FailureAttribution.FINAL_APPROACH if at_primary
                else FailureAttribution.ROUTING_ENDPOINT
            ), (trip["external_trip_id"], validation.explanation)

    # Clustering finds every designed hotspot: at each destination where the sample has at
    # least three recurring-failure (or regression) trips, one cluster holds all of them.
    result = run_clustering(db, None)
    incident_of = dict(
        db.execute(
            select(Trip.external_trip_id, Incident.id)
            .join(Incident, Incident.trip_id == Trip.id)
            .where(Trip.external_trip_id.like("sim-s77-%"))
        ).all()
    )
    designed: dict[tuple[str, str], set[str]] = {}
    for trip in trips:
        if trip["simulation_label"] in ("recurring_failure", "regression"):
            key = (trip["requested_destination_id"], trip["simulation_label"])
            designed.setdefault(key, set()).add(str(incident_of[trip["external_trip_id"]]))
    checked = 0
    for (destination, _), members in designed.items():
        if len(members) < 3:
            continue
        holding = [
            c for c in result.run.clusters
            if str(c.destination_id) == destination
            and members <= {str(m.incident_id) for m in get_cluster(db, c.id).members}
        ]
        assert len(holding) == 1, (destination, members)
        checked += 1
    assert checked >= 3
