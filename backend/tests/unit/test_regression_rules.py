"""Request rules for routing configurations, regression tests and runs, and how two
results compare, without a database."""

import uuid
from typing import Any

import pytest
from pydantic import ValidationError

from app.core.enums import PreferredSide, RegressionChange, RoutingEngine, ValidationOutcome
from app.modules.regression.schemas import RegressionRunCreate, RegressionTestCreate
from app.modules.regression.service import classify, summarise
from app.modules.routing.schemas import RoutingConfigurationCreate

VALHALLA: dict[str, Any] = {"name": "valhalla-auto", "version": "1", "engine": "valhalla"}
FIXTURE: dict[str, Any] = {
    "name": "sim",
    "version": "1",
    "engine": "fixture",
    "fixture_ref": "sim-nav-2026.44.0.json",
}


def test_config_hash_ignores_labels_but_not_routing_settings() -> None:
    a = RoutingConfigurationCreate(**VALHALLA)
    renamed = RoutingConfigurationCreate(**VALHALLA | {"name": "other", "version": "9",
                                                       "map_data_version": "x"})
    same_side = RoutingConfigurationCreate(**VALHALLA | {"preferred_side": "same"})
    options = RoutingConfigurationCreate(**VALHALLA | {"costing_options": {"use_highways": 0}})
    assert a.config_hash() == renamed.config_hash()
    assert len({a.config_hash(), same_side.config_hash(), options.config_hash()}) == 3
    assert same_side.preferred_side == PreferredSide.SAME


@pytest.mark.parametrize(
    "body",
    [
        FIXTURE | {"fixture_ref": None},
        FIXTURE | {"preferred_side": "same"},
        FIXTURE | {"costing_options": {"use_highways": 0}},
        VALHALLA | {"fixture_ref": "sim-nav-2026.44.0.json"},
        VALHALLA | {"costing": "Auto!"},
        VALHALLA | {"name": " leading space"},
        VALHALLA | {"engine": "osrm"},
        VALHALLA | {"unknown": 1},
    ],
)
def test_invalid_configurations_are_rejected(body: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        RoutingConfigurationCreate(**body)


def test_fixture_configuration_is_valid() -> None:
    config = RoutingConfigurationCreate(**FIXTURE)
    assert config.engine == RoutingEngine.FIXTURE and config.costing == "auto"


def test_test_case_needs_an_incident_or_origin_and_destination() -> None:
    with pytest.raises(ValidationError):
        RegressionTestCreate(name="t", origin={"lon": -122.4, "lat": 37.7})
    with pytest.raises(ValidationError):
        RegressionTestCreate(name="t", expected_outcome="unknown", incident_id=uuid.uuid4())
    from_incident = RegressionTestCreate(name="t", incident_id=uuid.uuid4())
    assert from_incident.expected_outcome == ValidationOutcome.SUCCESS
    assert from_incident.thresholds.default_acceptance_radius_m == 30.0


def test_test_case_thresholds_can_be_overridden_in_part() -> None:
    body = RegressionTestCreate(
        name="t", incident_id=uuid.uuid4(), thresholds={"radius_scale": 1.5}
    )
    assert body.thresholds.radius_scale == 1.5
    assert body.thresholds.max_arrival_accuracy_m == 50.0


def test_run_needs_two_configurations_and_unique_tests() -> None:
    same = uuid.uuid4()
    with pytest.raises(ValidationError):
        RegressionRunCreate(baseline_configuration_id=same, candidate_configuration_id=same)
    test_id = uuid.uuid4()
    with pytest.raises(ValidationError):
        RegressionRunCreate(
            baseline_configuration_id=uuid.uuid4(),
            candidate_configuration_id=uuid.uuid4(),
            test_ids=[test_id, test_id],
        )
    with pytest.raises(ValidationError):
        RegressionRunCreate(
            baseline_configuration_id=uuid.uuid4(),
            candidate_configuration_id=uuid.uuid4(),
            test_ids=[],
        )


@pytest.mark.parametrize(
    ("baseline", "candidate", "change"),
    [
        (True, False, RegressionChange.NEW_FAILURE),
        (False, True, RegressionChange.RESOLVED_FAILURE),
        (True, True, RegressionChange.UNCHANGED),
        (False, False, RegressionChange.UNCHANGED),
    ],
)
def test_classify(baseline: bool, candidate: bool, change: RegressionChange) -> None:
    assert classify(baseline, candidate) == change


def test_summary_counts_every_kind_of_change() -> None:
    summary = summarise([(True, False), (False, True), (True, True), (True, True), (False, False)])
    assert summary.model_dump() == {
        "tests": 5,
        "baseline_passed": 3,
        "candidate_passed": 3,
        "new_failures": 1,
        "resolved_failures": 1,
        "unchanged_passing": 2,
        "unchanged_failing": 1,
    }
