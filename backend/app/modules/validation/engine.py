"""The arrival validation engine: deterministic rules over measured facts.

Rules, in order (the first that applies decides):

1. Unknown when there is nothing reliable to judge: no known destination, a destination
   without active arrival points, a trip that didn't complete, no arrival location, or a
   final GPS fix less precise than `max_arrival_accuracy_m`.
2. Incorrect (wrong address) when the stop belongs to a different property: inside another
   destination's footprint and not this one's, or within the radius of another
   destination's arrival point that is closer than every point of this destination.
3. A stop within an arrival point's radius, and on the same side of the street as that
   point, matches the nearest such point: success for the primary point, acceptable
   alternate for another acceptable point, incorrect for a known wrong point. When the
   nearest is an acceptable alternate but the primary is within `ambiguity_margin_m` of
   the same distance, the primary wins (GPS can't separate them). If an
   acceptable and an unacceptable point are within `ambiguity_margin_m` of each other in
   distance from the stop, the verdict is unknown instead.
4. Incorrect (wrong side of the road) when the stop is across an acceptable point's
   frontage street, within `side_of_road_max_offset_m` of the street centreline.
5. Otherwise incorrect: wrong address when the stop is off the property and further than
   `address_mismatch_m` from every acceptable point, wrong entrance when it is not.

Incorrect verdicts are attributed by judging the planned route endpoint with rule 3: an
acceptable endpoint means the route was right and the final approach went wrong; a wrong
endpoint that the car stopped close to means routing sent it there.
"""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from app.core.enums import (
    ArrivalPointKind,
    FailureAttribution,
    FailureCategory,
    TripStatus,
    ValidationOutcome,
)
from app.modules.validation.facts import PointFacts, Relation, ValidationFacts
from app.modules.validation.thresholds import ValidationThresholds


class Reason(StrEnum):
    NO_DESTINATION = "NO_DESTINATION"
    NO_ARRIVAL_POINTS = "NO_ARRIVAL_POINTS"
    TRIP_NOT_COMPLETED = "TRIP_NOT_COMPLETED"
    NO_ARRIVAL_LOCATION = "NO_ARRIVAL_LOCATION"
    LOW_GPS_ACCURACY = "LOW_GPS_ACCURACY"
    AMBIGUOUS_ARRIVAL_POINT = "AMBIGUOUS_ARRIVAL_POINT"
    OTHER_PROPERTY = "OTHER_PROPERTY"
    ARRIVED_AT_PRIMARY = "ARRIVED_AT_PRIMARY"
    ARRIVED_AT_ALTERNATE = "ARRIVED_AT_ALTERNATE"
    ARRIVED_AT_WRONG_POINT = "ARRIVED_AT_WRONG_POINT"
    WRONG_SIDE_OF_ROAD = "WRONG_SIDE_OF_ROAD"
    NOT_AT_ARRIVAL_POINT = "NOT_AT_ARRIVAL_POINT"
    FAR_FROM_DESTINATION = "FAR_FROM_DESTINATION"


@dataclass(frozen=True)
class Verdict:
    outcome: ValidationOutcome
    reason: Reason
    explanation: str
    matched_point: PointFacts | None = None
    inferred_category: FailureCategory | None = None
    attribution: FailureAttribution | None = None
    metrics: dict[str, Any] = field(default_factory=dict)


# Which failure category arriving at a known wrong point of each kind represents.
_WRONG_POINT_CATEGORY: dict[ArrivalPointKind, FailureCategory] = {
    ArrivalPointKind.PARKING_LOT: FailureCategory.INCORRECT_PARKING_LOCATION,
    ArrivalPointKind.PARKING_ENTRANCE: FailureCategory.INCORRECT_DRIVEWAY,
    ArrivalPointKind.LOADING_DOCK: FailureCategory.INCORRECT_DRIVEWAY,
}


def _m(value: float) -> str:
    return f"{value:.0f} m"


def effective_radius(radius_m: float | None, thresholds: ValidationThresholds) -> float:
    base = thresholds.default_acceptance_radius_m if radius_m is None else radius_m
    return base * thresholds.radius_scale


def _reachable(
    facts: ValidationFacts, thresholds: ValidationThresholds, *, planned: bool
) -> list[tuple[PointFacts, Relation]]:
    """Points whose radius contains the location, on their own side of the street,
    nearest first."""
    found: list[tuple[PointFacts, Relation]] = []
    for point in facts.points:
        relation = point.planned if planned else point.actual
        if relation is None or relation.crosses_frontage:
            continue
        if relation.distance_m <= effective_radius(point.acceptance_radius_m, thresholds):
            found.append((point, relation))
    found.sort(key=lambda item: (item[1].distance_m, str(item[0].id)))
    return found


def _nearest_acceptable(facts: ValidationFacts) -> tuple[PointFacts, Relation] | None:
    candidates = [
        (p, p.actual) for p in facts.points if p.is_acceptable and p.actual is not None
    ]
    if not candidates:
        return None
    return min(candidates, key=lambda item: (item[1].distance_m, str(item[0].id)))


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 1)


def _metrics(facts: ValidationFacts, thresholds: ValidationThresholds) -> dict[str, Any]:
    other = facts.other_point
    return {
        "arrival_accuracy_m": _round(facts.input.arrival_accuracy_m),
        "inside_own_footprint": facts.inside_own_footprint,
        "actual_to_footprint_m": _round(facts.actual_to_footprint_m),
        "requested_to_destination_m": _round(facts.requested_to_destination_m),
        "requested_to_planned_m": _round(facts.requested_to_planned_m),
        "planned_to_actual_m": _round(facts.planned_to_actual_m),
        "requested_to_actual_m": _round(facts.requested_to_actual_m),
        "planned_endpoint_acceptable": _planned_acceptable(facts, thresholds),
        "points": [
            {
                "id": str(point.id),
                "label": point.label,
                "kind": point.kind.value,
                "is_primary": point.is_primary,
                "is_acceptable": point.is_acceptable,
                "radius_m": _round(effective_radius(point.acceptance_radius_m, thresholds)),
                "actual_distance_m": _round(point.actual.distance_m if point.actual else None),
                "actual_crosses_frontage": point.actual.crosses_frontage if point.actual else None,
                "actual_frontage_offset_m": _round(
                    point.actual.frontage_offset_m if point.actual else None
                ),
                "planned_distance_m": _round(point.planned.distance_m if point.planned else None),
            }
            for point in sorted(
                facts.points,
                key=lambda p: (p.actual.distance_m if p.actual else 0.0, p.label),
            )
        ],
        "other_footprint": None
        if facts.other_footprint is None
        else {
            "destination_id": str(facts.other_footprint.destination_id),
            "destination_name": facts.other_footprint.destination_name,
        },
        "other_point": None
        if other is None
        else {
            "destination_id": str(other.destination_id),
            "destination_name": other.destination_name,
            "point_id": str(other.point_id),
            "label": other.label,
            "distance_m": _round(other.distance_m),
            "radius_m": _round(effective_radius(other.acceptance_radius_m, thresholds)),
        },
    }


def _planned_acceptable(facts: ValidationFacts, thresholds: ValidationThresholds) -> bool | None:
    if facts.input.planned is None or not facts.points:
        return None
    reachable = _reachable(facts, thresholds, planned=True)
    return bool(reachable) and reachable[0][0].is_acceptable


def _unknown_reason(facts: ValidationFacts, thresholds: ValidationThresholds) -> Verdict | None:
    data = facts.input
    if facts.destination_name is None:
        text = (
            "The requested destination is not a known destination, so there are no arrival "
            "points to compare the arrival against."
            if data.destination_id is not None
            else "No destination was given, so there are no arrival points to compare the "
            "arrival against."
        )
        return Verdict(ValidationOutcome.UNKNOWN, Reason.NO_DESTINATION, text)
    if not facts.points:
        return Verdict(
            ValidationOutcome.UNKNOWN,
            Reason.NO_ARRIVAL_POINTS,
            f"{facts.destination_name} has no active arrival points to compare the arrival "
            "against.",
        )
    if data.trip_status is not None and data.trip_status != TripStatus.COMPLETED:
        return Verdict(
            ValidationOutcome.UNKNOWN,
            Reason.TRIP_NOT_COMPLETED,
            f"The trip is {data.trip_status.value.replace('_', ' ')}, so it never arrived.",
        )
    if data.actual is None:
        return Verdict(
            ValidationOutcome.UNKNOWN,
            Reason.NO_ARRIVAL_LOCATION,
            "No arrival location was recorded (for example, GPS was lost before arrival).",
        )
    accuracy = data.arrival_accuracy_m
    if accuracy is not None and accuracy > thresholds.max_arrival_accuracy_m:
        return Verdict(
            ValidationOutcome.UNKNOWN,
            Reason.LOW_GPS_ACCURACY,
            f"The final GPS fix is only accurate to {_m(accuracy)}, worse than the "
            f"{_m(thresholds.max_arrival_accuracy_m)} needed to tell arrival points apart.",
        )
    return None


def _other_property(
    facts: ValidationFacts,
    thresholds: ValidationThresholds,
    best: tuple[PointFacts, Relation] | None,
) -> Verdict | None:
    name = facts.destination_name
    if facts.other_footprint is not None and facts.inside_own_footprint is not True:
        return Verdict(
            ValidationOutcome.INCORRECT,
            Reason.OTHER_PROPERTY,
            f"The car stopped on the property of {facts.other_footprint.destination_name}, "
            f"not {name}.",
            inferred_category=FailureCategory.INCORRECT_ADDRESS,
        )
    other = facts.other_point
    if other is None:
        return None
    within = other.distance_m <= effective_radius(other.acceptance_radius_m, thresholds)
    closer = best is None or other.distance_m < best[1].distance_m
    if within and closer:
        return Verdict(
            ValidationOutcome.INCORRECT,
            Reason.OTHER_PROPERTY,
            f"The car stopped {_m(other.distance_m)} from '{other.label}' of "
            f"{other.destination_name}, closer than any arrival point of {name}.",
            inferred_category=FailureCategory.INCORRECT_ADDRESS,
        )
    return None


def _matched(
    facts: ValidationFacts,
    thresholds: ValidationThresholds,
    reachable: list[tuple[PointFacts, Relation]],
) -> Verdict:
    point, relation = reachable[0]
    if point.is_acceptable and not point.is_primary:
        # Two acceptable points metres apart can't be told apart by GPS; when the primary
        # is as close as the nearest one (within the margin), it wins.
        primary = next(
            (
                item
                for item in reachable[1:]
                if item[0].is_primary
                and item[1].distance_m - relation.distance_m <= thresholds.ambiguity_margin_m
            ),
            None,
        )
        if primary is not None:
            point, relation = primary
    radius = effective_radius(point.acceptance_radius_m, thresholds)
    rivals = [
        other
        for other, other_relation in reachable[1:]
        if other.is_acceptable != point.is_acceptable
        and other_relation.distance_m - relation.distance_m <= thresholds.ambiguity_margin_m
    ]
    if rivals:
        return Verdict(
            ValidationOutcome.UNKNOWN,
            Reason.AMBIGUOUS_ARRIVAL_POINT,
            f"The stop is {_m(relation.distance_m)} from '{point.label}' and within "
            f"{_m(thresholds.ambiguity_margin_m)} of that distance from '{rivals[0].label}'; "
            "one is acceptable and the other is not, so the arrival can't be told apart.",
            matched_point=point,
        )
    where = f"{_m(relation.distance_m)} from '{point.label}' (within its {_m(radius)} radius)"
    if point.is_primary:
        return Verdict(
            ValidationOutcome.SUCCESS,
            Reason.ARRIVED_AT_PRIMARY,
            f"The car stopped {where}, the primary arrival point of {facts.destination_name}.",
            matched_point=point,
        )
    if point.is_acceptable:
        return Verdict(
            ValidationOutcome.ACCEPTABLE_ALTERNATE,
            Reason.ARRIVED_AT_ALTERNATE,
            f"The car stopped {where}, an acceptable alternate arrival point of "
            f"{facts.destination_name}.",
            matched_point=point,
        )
    nearest = _nearest_acceptable(facts)
    suffix = (
        ""
        if nearest is None
        else f" The nearest acceptable point, '{nearest[0].label}', is "
        f"{_m(nearest[1].distance_m)} away."
    )
    return Verdict(
        ValidationOutcome.INCORRECT,
        Reason.ARRIVED_AT_WRONG_POINT,
        f"The car stopped {where}, a known wrong arrival point.{suffix}",
        matched_point=point,
        inferred_category=_WRONG_POINT_CATEGORY.get(point.kind, FailureCategory.INCORRECT_ENTRANCE),
    )


def _not_matched(facts: ValidationFacts, thresholds: ValidationThresholds) -> Verdict:
    across = [
        (point, point.actual)
        for point in facts.points
        if point.is_acceptable
        and point.actual is not None
        and point.actual.crosses_frontage
        and point.actual.frontage_offset_m is not None
        and point.actual.frontage_offset_m <= thresholds.side_of_road_max_offset_m
    ]
    if across:
        point, relation = min(across, key=lambda item: (item[1].distance_m, str(item[0].id)))
        assert relation.frontage_offset_m is not None
        return Verdict(
            ValidationOutcome.INCORRECT,
            Reason.WRONG_SIDE_OF_ROAD,
            f"The car stopped across the street from '{point.label}': "
            f"{_m(relation.frontage_offset_m)} beyond the centreline of the street in front of "
            f"it, {_m(relation.distance_m)} from the point.",
            matched_point=point,
            inferred_category=FailureCategory.INCORRECT_SIDE_OF_ROAD,
        )

    nearest = _nearest_acceptable(facts)
    on_property = facts.inside_own_footprint is True
    if nearest is None:
        return Verdict(
            ValidationOutcome.INCORRECT,
            Reason.NOT_AT_ARRIVAL_POINT,
            f"The car stopped outside every arrival point's radius, and {facts.destination_name}"
            " has no acceptable arrival point.",
            inferred_category=FailureCategory.INCORRECT_ENTRANCE,
        )
    point, relation = nearest
    if not on_property and relation.distance_m > thresholds.address_mismatch_m:
        return Verdict(
            ValidationOutcome.INCORRECT,
            Reason.FAR_FROM_DESTINATION,
            f"The car stopped {_m(relation.distance_m)} from the nearest acceptable arrival "
            f"point, '{point.label}', off the property of {facts.destination_name} and beyond "
            f"the {_m(thresholds.address_mismatch_m)} address threshold.",
            inferred_category=FailureCategory.INCORRECT_ADDRESS,
        )
    place = "on the property but " if on_property else ""
    radius = effective_radius(point.acceptance_radius_m, thresholds)
    return Verdict(
        ValidationOutcome.INCORRECT,
        Reason.NOT_AT_ARRIVAL_POINT,
        f"The car stopped {place}outside every arrival point's radius: the nearest acceptable "
        f"point, '{point.label}', is {_m(relation.distance_m)} away (radius {_m(radius)}).",
        inferred_category=FailureCategory.INCORRECT_ENTRANCE,
    )


def _attribution(
    facts: ValidationFacts, thresholds: ValidationThresholds
) -> tuple[FailureAttribution, str]:
    if facts.input.planned is None:
        return FailureAttribution.INDETERMINATE, "No planned route endpoint was recorded."
    if _planned_acceptable(facts, thresholds):
        return (
            FailureAttribution.FINAL_APPROACH,
            "The planned route ended at an acceptable arrival point, so the failure happened "
            "on the final approach.",
        )
    gap = facts.planned_to_actual_m
    if gap is not None and gap <= thresholds.route_followed_m:
        return (
            FailureAttribution.ROUTING_ENDPOINT,
            f"The planned route itself ended at a wrong place, {_m(gap)} from where the car "
            "stopped.",
        )
    return (
        FailureAttribution.INDETERMINATE,
        "The planned route ended at a wrong place, but the car stopped "
        f"{_m(gap or 0.0)} from it, so routing alone doesn't explain the stop.",
    )


def evaluate(facts: ValidationFacts, thresholds: ValidationThresholds) -> Verdict:
    metrics = _metrics(facts, thresholds)
    verdict = _unknown_reason(facts, thresholds)
    if verdict is None:
        reachable = _reachable(facts, thresholds, planned=False)
        verdict = _other_property(facts, thresholds, reachable[0] if reachable else None)
        if verdict is None:
            verdict = (
                _matched(facts, thresholds, reachable)
                if reachable
                else _not_matched(facts, thresholds)
            )

    explanation = verdict.explanation
    attribution = None
    if verdict.outcome == ValidationOutcome.INCORRECT:
        attribution, why = _attribution(facts, thresholds)
        explanation = f"{explanation} {why}"
    elif (
        verdict.outcome in (ValidationOutcome.SUCCESS, ValidationOutcome.ACCEPTABLE_ALTERNATE)
        and metrics["planned_endpoint_acceptable"] is False
    ):
        explanation += (
            " The planned route ended at an unacceptable place, but the car still arrived "
            "correctly."
        )
    return Verdict(
        outcome=verdict.outcome,
        reason=verdict.reason,
        explanation=explanation,
        matched_point=verdict.matched_point,
        inferred_category=verdict.inferred_category,
        attribution=attribution,
        metrics=metrics,
    )
