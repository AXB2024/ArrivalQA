"""The engine's rules, one by one, on hand-built facts (no database)."""

import uuid
from dataclasses import replace
from typing import Any

import pytest

from app.core.enums import (
    ArrivalPointKind,
    FailureAttribution,
    FailureCategory,
    TripStatus,
    ValidationOutcome,
)
from app.core.geo import Coordinate
from app.modules.validation.engine import Reason, effective_radius, evaluate
from app.modules.validation.facts import (
    OtherFootprint,
    OtherPoint,
    PointFacts,
    Relation,
    ValidationFacts,
    ValidationInput,
)
from app.modules.validation.thresholds import DEFAULT_THRESHOLDS, ValidationThresholds

HERE = Coordinate(lon=-122.42, lat=37.78)


def rel(distance: float, *, crosses: bool = False, offset: float | None = None) -> Relation:
    return Relation(distance_m=distance, crosses_frontage=crosses, frontage_offset_m=offset)


def pt(
    label: str,
    actual: Relation | None,
    *,
    kind: ArrivalPointKind = ArrivalPointKind.MAIN_ENTRANCE,
    primary: bool = False,
    acceptable: bool = True,
    radius: float | None = 25.0,
    planned: Relation | None = None,
) -> PointFacts:
    return PointFacts(
        id=uuid.uuid5(uuid.NAMESPACE_DNS, label),
        label=label,
        kind=kind,
        is_primary=primary,
        is_acceptable=acceptable,
        acceptance_radius_m=radius,
        has_frontage=actual is not None and actual.frontage_offset_m is not None,
        actual=actual,
        planned=planned,
    )


def facts(*points: PointFacts, **overrides: Any) -> ValidationFacts:
    data = ValidationInput(
        destination_id=uuid.uuid4(),
        actual=HERE,
        planned=HERE,
        requested=HERE,
        arrival_accuracy_m=4.0,
        trip_status=TripStatus.COMPLETED,
    )
    values: dict[str, Any] = {
        "input": data,
        "destination_name": "Test Hospital",
        "has_footprint": True,
        "inside_own_footprint": False,
        "actual_to_footprint_m": 5.0,
        "points": points,
        "other_footprint": None,
        "other_point": None,
        "requested_to_destination_m": 0.0,
        "requested_to_planned_m": 40.0,
        "planned_to_actual_m": 3.0,
        "requested_to_actual_m": 40.0,
    }
    return ValidationFacts(**(values | overrides))


def with_input(base: ValidationFacts, **changes: Any) -> ValidationFacts:
    return replace(base, input=replace(base.input, **changes))


MAIN = pt("Main entrance", rel(4.0), primary=True, planned=rel(0.0))
SIDE = pt("Side entrance", rel(60.0), kind=ArrivalPointKind.SIDE_ENTRANCE, radius=20.0)
DOCK = pt(
    "Service door (private)", rel(90.0), kind=ArrivalPointKind.LOADING_DOCK, acceptable=False,
    radius=15.0,
)


# --- Unknown: nothing reliable to judge --------------------------------------------------


def test_no_destination_is_unknown() -> None:
    verdict = evaluate(
        with_input(facts(destination_name=None), destination_id=None), DEFAULT_THRESHOLDS
    )
    assert (verdict.outcome, verdict.reason) == (ValidationOutcome.UNKNOWN, Reason.NO_DESTINATION)
    assert "No destination was given" in verdict.explanation


def test_unknown_destination_id_is_unknown() -> None:
    verdict = evaluate(facts(destination_name=None), DEFAULT_THRESHOLDS)
    assert verdict.reason == Reason.NO_DESTINATION
    assert "not a known destination" in verdict.explanation


def test_destination_without_points_is_unknown() -> None:
    assert evaluate(facts(), DEFAULT_THRESHOLDS).reason == Reason.NO_ARRIVAL_POINTS


@pytest.mark.parametrize(
    "status", [TripStatus.CANCELLED, TripStatus.IN_PROGRESS, TripStatus.ABORTED]
)
def test_trip_that_did_not_complete_is_unknown(status: TripStatus) -> None:
    verdict = evaluate(with_input(facts(MAIN), trip_status=status), DEFAULT_THRESHOLDS)
    assert verdict.reason == Reason.TRIP_NOT_COMPLETED


def test_missing_arrival_is_unknown() -> None:
    verdict = evaluate(with_input(facts(MAIN), actual=None), DEFAULT_THRESHOLDS)
    assert verdict.reason == Reason.NO_ARRIVAL_LOCATION


def test_imprecise_final_fix_is_unknown_even_next_to_the_entrance() -> None:
    verdict = evaluate(with_input(facts(MAIN), arrival_accuracy_m=95.0), DEFAULT_THRESHOLDS)
    assert verdict.reason == Reason.LOW_GPS_ACCURACY
    assert "95 m" in verdict.explanation
    assert verdict.attribution is None


def test_owner_reports_have_no_trip_status_or_accuracy_and_are_still_judged() -> None:
    verdict = evaluate(
        with_input(facts(MAIN), trip_status=None, arrival_accuracy_m=None), DEFAULT_THRESHOLDS
    )
    assert verdict.outcome == ValidationOutcome.SUCCESS


# --- Matching arrival points -------------------------------------------------------------


def test_stop_at_the_primary_point_is_success() -> None:
    verdict = evaluate(facts(MAIN, SIDE, DOCK), DEFAULT_THRESHOLDS)
    assert (verdict.outcome, verdict.reason) == (
        ValidationOutcome.SUCCESS,
        Reason.ARRIVED_AT_PRIMARY,
    )
    assert verdict.matched_point == MAIN
    assert verdict.inferred_category is None and verdict.attribution is None
    assert "4 m from 'Main entrance'" in verdict.explanation


def test_stop_at_another_acceptable_point_is_acceptable_alternate() -> None:
    main = replace(MAIN, actual=rel(70.0))
    side = replace(SIDE, actual=rel(5.0))
    verdict = evaluate(facts(main, side, DOCK), DEFAULT_THRESHOLDS)
    assert verdict.outcome == ValidationOutcome.ACCEPTABLE_ALTERNATE
    assert verdict.matched_point == side


def test_primary_wins_when_an_alternate_is_only_marginally_closer() -> None:
    # Two acceptable doors 6 m apart: the stop is 4 m from the side door, 6 m from the main.
    main = replace(MAIN, actual=rel(6.0))
    side = replace(SIDE, actual=rel(4.0))
    assert evaluate(facts(main, side), DEFAULT_THRESHOLDS).matched_point == main
    # Clearly at the side door: the alternate stands.
    far_main = replace(MAIN, actual=rel(9.0))
    assert evaluate(facts(far_main, side), DEFAULT_THRESHOLDS).matched_point == side


@pytest.mark.parametrize(
    ("kind", "category"),
    [
        (ArrivalPointKind.PARKING_LOT, FailureCategory.INCORRECT_PARKING_LOCATION),
        (ArrivalPointKind.PARKING_ENTRANCE, FailureCategory.INCORRECT_DRIVEWAY),
        (ArrivalPointKind.LOADING_DOCK, FailureCategory.INCORRECT_DRIVEWAY),
        (ArrivalPointKind.SIDE_ENTRANCE, FailureCategory.INCORRECT_ENTRANCE),
    ],
)
def test_stop_at_a_known_wrong_point_is_incorrect_with_its_category(
    kind: ArrivalPointKind, category: FailureCategory
) -> None:
    main = replace(MAIN, actual=rel(80.0))
    wrong = pt("Wrong place", rel(3.0), kind=kind, acceptable=False, radius=40.0)
    verdict = evaluate(facts(main, wrong), DEFAULT_THRESHOLDS)
    assert (verdict.outcome, verdict.reason) == (
        ValidationOutcome.INCORRECT,
        Reason.ARRIVED_AT_WRONG_POINT,
    )
    assert verdict.inferred_category == category
    assert verdict.matched_point == wrong
    assert "'Main entrance', is 80 m away" in verdict.explanation


def test_acceptable_and_wrong_point_equally_close_is_unknown() -> None:
    main = replace(MAIN, actual=rel(8.0))
    dock = replace(DOCK, actual=rel(9.5))
    verdict = evaluate(facts(main, dock), DEFAULT_THRESHOLDS)
    assert verdict.reason == Reason.AMBIGUOUS_ARRIVAL_POINT
    assert verdict.outcome == ValidationOutcome.UNKNOWN
    # Outside the margin, the nearer point decides.
    dock_further = replace(DOCK, actual=rel(12.0))
    assert evaluate(facts(main, dock_further), DEFAULT_THRESHOLDS).reason == (
        Reason.ARRIVED_AT_PRIMARY
    )


def test_point_without_its_own_radius_uses_the_default() -> None:
    main = replace(MAIN, acceptance_radius_m=None, actual=rel(28.0))
    assert effective_radius(None, DEFAULT_THRESHOLDS) == 30.0
    assert evaluate(facts(main), DEFAULT_THRESHOLDS).outcome == ValidationOutcome.SUCCESS
    tighter = ValidationThresholds(default_acceptance_radius_m=20.0)
    assert evaluate(facts(main), tighter).outcome == ValidationOutcome.INCORRECT


def test_radius_scale_widens_every_point() -> None:
    main = replace(MAIN, actual=rel(40.0))
    assert evaluate(facts(main), DEFAULT_THRESHOLDS).outcome == ValidationOutcome.INCORRECT
    wider = ValidationThresholds(radius_scale=2.0)
    assert evaluate(facts(main), wider).outcome == ValidationOutcome.SUCCESS


# --- Different properties and the wrong side of the road ---------------------------------


def test_stop_inside_another_property_is_incorrect_address_even_within_our_radius() -> None:
    neighbour = OtherFootprint(destination_id=uuid.uuid4(), destination_name="Next Door Clinic")
    verdict = evaluate(facts(MAIN, other_footprint=neighbour), DEFAULT_THRESHOLDS)
    assert (verdict.reason, verdict.inferred_category) == (
        Reason.OTHER_PROPERTY,
        FailureCategory.INCORRECT_ADDRESS,
    )
    assert "Next Door Clinic" in verdict.explanation


def test_overlapping_footprints_do_not_count_as_another_property() -> None:
    neighbour = OtherFootprint(destination_id=uuid.uuid4(), destination_name="Next Door Clinic")
    verdict = evaluate(
        facts(MAIN, other_footprint=neighbour, inside_own_footprint=True), DEFAULT_THRESHOLDS
    )
    assert verdict.outcome == ValidationOutcome.SUCCESS


def _other_point(distance: float) -> OtherPoint:
    return OtherPoint(
        destination_id=uuid.uuid4(),
        destination_name="Next Door Clinic",
        point_id=uuid.uuid4(),
        label="Clinic entrance",
        acceptance_radius_m=20.0,
        distance_m=distance,
    )


def test_stop_nearer_another_destinations_entrance_is_incorrect_address() -> None:
    main = replace(MAIN, actual=rel(18.0))
    verdict = evaluate(facts(main, other_point=_other_point(2.0)), DEFAULT_THRESHOLDS)
    assert verdict.reason == Reason.OTHER_PROPERTY
    assert "'Clinic entrance' of Next Door Clinic" in verdict.explanation
    # Our entrance is nearer: it's ours.
    verdict = evaluate(facts(main, other_point=_other_point(19.0)), DEFAULT_THRESHOLDS)
    assert verdict.outcome == ValidationOutcome.SUCCESS


def test_stop_across_the_frontage_street_is_wrong_side_of_road() -> None:
    # Within the entrance's radius, but on the far side of the street centreline.
    main = replace(MAIN, actual=rel(22.0, crosses=True, offset=11.0))
    verdict = evaluate(facts(main), DEFAULT_THRESHOLDS)
    assert (verdict.outcome, verdict.reason, verdict.inferred_category) == (
        ValidationOutcome.INCORRECT,
        Reason.WRONG_SIDE_OF_ROAD,
        FailureCategory.INCORRECT_SIDE_OF_ROAD,
    )
    assert verdict.matched_point == main


def test_stop_far_beyond_the_frontage_street_is_not_called_wrong_side() -> None:
    main = replace(MAIN, actual=rel(70.0, crosses=True, offset=50.0))
    assert evaluate(facts(main), DEFAULT_THRESHOLDS).reason == Reason.NOT_AT_ARRIVAL_POINT


def test_stop_on_the_property_but_away_from_points_is_wrong_entrance() -> None:
    main = replace(MAIN, actual=rel(150.0))
    verdict = evaluate(facts(main, inside_own_footprint=True), DEFAULT_THRESHOLDS)
    assert (verdict.reason, verdict.inferred_category) == (
        Reason.NOT_AT_ARRIVAL_POINT,
        FailureCategory.INCORRECT_ENTRANCE,
    )
    assert "on the property" in verdict.explanation


def test_stop_off_the_property_and_far_away_is_wrong_address() -> None:
    main = replace(MAIN, actual=rel(180.0))
    side = replace(SIDE, actual=rel(140.0))
    verdict = evaluate(facts(main, side), DEFAULT_THRESHOLDS)
    assert (verdict.reason, verdict.inferred_category) == (
        Reason.FAR_FROM_DESTINATION,
        FailureCategory.INCORRECT_ADDRESS,
    )
    assert "140 m" in verdict.explanation  # measured to the nearest acceptable point


# --- Attribution -------------------------------------------------------------------------


def test_right_route_wrong_stop_is_final_approach() -> None:
    main = replace(MAIN, actual=rel(80.0), planned=rel(1.0))
    dock = replace(DOCK, actual=rel(3.0), planned=rel(78.0))
    verdict = evaluate(facts(main, dock, planned_to_actual_m=79.0), DEFAULT_THRESHOLDS)
    assert verdict.attribution == FailureAttribution.FINAL_APPROACH
    assert "final approach" in verdict.explanation


def test_wrong_route_endpoint_followed_by_the_car_is_routing() -> None:
    main = replace(MAIN, actual=rel(80.0), planned=rel(79.0))
    dock = replace(DOCK, actual=rel(3.0), planned=rel(1.0))
    verdict = evaluate(facts(main, dock, planned_to_actual_m=3.0), DEFAULT_THRESHOLDS)
    assert verdict.attribution == FailureAttribution.ROUTING_ENDPOINT


def test_wrong_endpoint_far_from_the_stop_is_indeterminate() -> None:
    main = replace(MAIN, actual=rel(80.0), planned=rel(200.0))
    dock = replace(DOCK, actual=rel(3.0), planned=rel(210.0))
    verdict = evaluate(facts(main, dock, planned_to_actual_m=205.0), DEFAULT_THRESHOLDS)
    assert verdict.attribution == FailureAttribution.INDETERMINATE


def test_no_planned_endpoint_is_indeterminate() -> None:
    main = replace(MAIN, actual=rel(80.0), planned=None)
    dock = replace(DOCK, actual=rel(3.0), planned=None)
    verdict = evaluate(with_input(facts(main, dock), planned=None), DEFAULT_THRESHOLDS)
    assert verdict.attribution == FailureAttribution.INDETERMINATE
    assert verdict.metrics["planned_endpoint_acceptable"] is None


def test_success_notes_a_wrong_planned_endpoint_the_driver_corrected() -> None:
    main = replace(MAIN, actual=rel(3.0), planned=rel(120.0))
    verdict = evaluate(facts(main), DEFAULT_THRESHOLDS)
    assert verdict.outcome == ValidationOutcome.SUCCESS
    assert verdict.attribution is None
    assert verdict.metrics["planned_endpoint_acceptable"] is False
    assert "still arrived correctly" in verdict.explanation


# --- Metrics and thresholds --------------------------------------------------------------


def test_metrics_record_every_measured_distance() -> None:
    verdict = evaluate(facts(MAIN, SIDE, DOCK), DEFAULT_THRESHOLDS)
    metrics = verdict.metrics
    assert metrics["arrival_accuracy_m"] == 4.0
    assert metrics["requested_to_planned_m"] == 40.0
    assert [p["label"] for p in metrics["points"]] == [
        "Main entrance",
        "Side entrance",
        "Service door (private)",
    ]  # nearest first
    assert metrics["points"][0]["radius_m"] == 25.0
    assert metrics["planned_endpoint_acceptable"] is True


def test_thresholds_digest_is_stable_and_changes_with_any_value() -> None:
    assert ValidationThresholds().digest() == DEFAULT_THRESHOLDS.digest()
    assert ValidationThresholds(ambiguity_margin_m=4.0).digest() != DEFAULT_THRESHOLDS.digest()


def test_thresholds_reject_unknown_fields_and_out_of_range_values() -> None:
    with pytest.raises(ValueError):
        ValidationThresholds.model_validate({"radius": 10})
    with pytest.raises(ValueError):
        ValidationThresholds(default_acceptance_radius_m=0)


def test_every_verdict_explains_itself() -> None:
    cases = [
        facts(destination_name=None),
        facts(),
        facts(MAIN),
        facts(replace(MAIN, actual=rel(400.0))),
        with_input(facts(MAIN), actual=None),
    ]
    for case in cases:
        assert evaluate(case, DEFAULT_THRESHOLDS).explanation.strip()


# --- Facts fingerprint -------------------------------------------------------------------


def test_equal_facts_have_the_same_digest() -> None:
    base = facts(pt("Main", rel(5.0)))
    rebuilt = replace(base, points=(pt("Main", rel(5.0)),))
    assert rebuilt.digest() == base.digest()


def test_any_changed_fact_changes_the_digest() -> None:
    point = pt("Main", rel(5.0))
    base = facts(point)
    changed = [
        replace(base, points=(replace(point, actual=rel(5.1)),)),
        replace(base, points=(replace(point, acceptance_radius_m=12.5),)),
        replace(base, points=(replace(point, is_acceptable=not point.is_acceptable),)),
        replace(base, points=()),
        replace(base, actual_to_footprint_m=123.0),
        replace(base, other_footprint=OtherFootprint(uuid.UUID(int=1), "Clinic")),
        with_input(base, arrival_accuracy_m=49.0),
        with_input(base, actual=Coordinate(lon=1.0, lat=2.0)),
    ]
    digests = {base.digest()} | {item.digest() for item in changed}
    assert len(digests) == len(changed) + 1
