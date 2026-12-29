import uuid

import pytest

from app.core.enums import IncidentStatus
from app.core.versions import version_sort_key
from app.modules.clustering.schemas import DEFAULT_PARAMS, ClusteringParams
from app.modules.clustering.service import input_hash


def test_defaults_cluster_every_open_status() -> None:
    assert DEFAULT_PARAMS.eps_m == 25.0 and DEFAULT_PARAMS.min_points == 3
    assert IncidentStatus.RESOLVED not in DEFAULT_PARAMS.included_statuses
    assert len(DEFAULT_PARAMS.included_statuses) == 4


def test_statuses_are_stored_in_one_canonical_order() -> None:
    a = ClusteringParams(included_statuses=[IncidentStatus.RESOLVED, IncidentStatus.REPORTED])
    b = ClusteringParams(
        included_statuses=[
            IncidentStatus.REPORTED,
            IncidentStatus.RESOLVED,
            IncidentStatus.REPORTED,
        ]
    )
    assert a.included_statuses == b.included_statuses == sorted(a.included_statuses)


@pytest.mark.parametrize(
    "bad",
    [{"eps_m": 4}, {"eps_m": 501}, {"min_points": 1}, {"included_statuses": []}, {"x": 1}],
)
def test_out_of_range_parameters_are_rejected(bad: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        ClusteringParams.model_validate(bad)


def test_input_hash_ignores_order_but_not_membership() -> None:
    ids = [uuid.uuid4() for _ in range(3)]
    assert input_hash(ids) == input_hash(list(reversed(ids)))
    assert input_hash(ids) != input_hash(ids[:2])
    assert input_hash([]) == input_hash([])


def test_versions_sort_numerically() -> None:
    versions = ["2026.10.0", "2026.9.1", "2026.48.2", "2026.9.0+hotfix"]
    assert sorted(versions, key=version_sort_key) == [
        "2026.9.0+hotfix",
        "2026.9.1",
        "2026.10.0",
        "2026.48.2",
    ]
