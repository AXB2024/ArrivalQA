"""The command-line jobs behind `make validate` and `make cluster`."""

from collections.abc import Iterator
from contextlib import nullcontext
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.enums import FailureCategory, SimulationLabel
from app.db.models import ArrivalValidation, ClusteringRun, Incident, Trip
from app.modules.clustering import cli
from app.modules.validation import backfill
from tests.integration.factories import make_incident, make_trip
from tests.integration.site import Site, make_site, point_ewkt


@pytest.fixture
def site(db: Session, monkeypatch: pytest.MonkeyPatch) -> Iterator[Site]:
    """Both commands open their own session; give them the test's rolled-back one."""
    for module in (backfill, cli):
        monkeypatch.setattr(module, "get_session_factory", lambda: lambda: nullcontext(db))
    yield make_site(db)


def _count(db: Session, model: Any) -> int:
    return db.scalar(select(func.count()).select_from(model)) or 0


def _trip(db: Session, site: Site, stop: tuple[float, float], label: SimulationLabel) -> Trip:
    return make_trip(
        db,
        requested_destination_id=site.hospital.id,
        requested_point=point_ewkt(0, 40),
        planned_endpoint=point_ewkt(*stop),
        actual_arrival=point_ewkt(*stop),
        arrival_accuracy_m=5.0,
        simulation_label=label,
    )


def test_backfill_validates_every_batch_and_opens_incidents(
    db: Session, site: Site, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(backfill, "BATCH_SIZE", 2)  # three trips need a second batch
    _trip(db, site, (0, 0), SimulationLabel.SUCCESS)
    _trip(db, site, (0, 1), SimulationLabel.INCORRECT_ARRIVAL)  # disagrees with its label
    wrong = _trip(db, site, (-40, 70), SimulationLabel.RECURRING_FAILURE)
    db.commit()

    assert backfill.main() == 0

    output = capsys.readouterr().out
    assert "Validated 3 trips (1 incorrect, 2 success); 1 have an auto-detected incident." in output
    assert "2/3 agree (66.7%)" in output
    assert output.count("MISMATCH") == 1
    assert db.scalars(select(Incident.trip_id)).all() == [wrong.id]


def test_backfill_is_safe_to_repeat(
    db: Session, site: Site, capsys: pytest.CaptureFixture[str]
) -> None:
    _trip(db, site, (-40, 70), SimulationLabel.RECURRING_FAILURE)
    db.commit()
    backfill.main()
    capsys.readouterr()

    assert backfill.main() == 0

    assert "Validated 0 trips; 0 have" in capsys.readouterr().out
    assert (_count(db, ArrivalValidation), _count(db, Incident)) == (1, 1)


def test_backfill_revalidates_only_trips_whose_destination_changed(
    db: Session,
    site: Site,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(backfill, "BATCH_SIZE", 1)  # up-to-date batches must not end the run
    _trip(db, site, (0, 40), SimulationLabel.SUCCESS)
    make_trip(db)  # no destination: unaffected by the change
    db.commit()
    backfill.main()
    assert "Validated 2 trips" in capsys.readouterr().out

    site.main.location = point_ewkt(0, 38)
    db.commit()
    assert backfill.main() == 0

    output = capsys.readouterr().out
    assert "Validated 1 trips (1 success)" in output
    assert "1/1 agree" in output


def test_backfill_without_trips_says_so(
    db: Session, site: Site, capsys: pytest.CaptureFixture[str]
) -> None:
    assert backfill.main() == 0
    assert "No simulated trips to compare against." in capsys.readouterr().out


def test_cluster_command_prints_hotspots_and_reuses_the_run(
    db: Session, site: Site, capsys: pytest.CaptureFixture[str]
) -> None:
    for x in (-41, -40, -39):
        make_incident(
            db,
            destination_id=site.hospital.id,
            actual_arrival=point_ewkt(x, 70),
            category=FailureCategory.INCORRECT_DRIVEWAY,
        )
    db.commit()

    assert cli.main([]) == 0
    first = capsys.readouterr().out
    assert cli.main([]) == 0
    second = capsys.readouterr().out
    assert cli.main(["--eps", "50", "--min-points", "4"]) == 0
    stricter = capsys.readouterr().out

    assert first.startswith("New run") and "3 open incidents, 1 clusters" in first
    assert "incorrect_driveway" in first and "Site Hospital" in first
    assert second.startswith("Reused stored run")
    assert "0 clusters (eps 50 m, min 4)" in stricter
    assert _count(db, ClusteringRun) == 2
