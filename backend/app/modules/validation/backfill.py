"""Validate every stored trip that has no default-threshold verdict yet, open incidents for
incorrect arrivals, then print how the verdicts compare with the simulator's labels.

    docker compose exec backend python -m app.modules.validation.backfill

Safe to re-run: trips that already have a verdict for this engine version are skipped.
"""

import sys
from collections import Counter

from app.core.database import get_session_factory
from app.modules.validation import detection
from app.modules.validation import repository as validation_repository
from app.modules.validation import service as validation_service
from app.modules.validation.schemas import SimulationAgreementOut
from app.modules.validation.thresholds import DEFAULT_THRESHOLDS, ENGINE_VERSION

BATCH_SIZE = 50


def _print_agreement(report: SimulationAgreementOut) -> None:
    if not report.total:
        print("No simulated trips to compare against.")
        return
    print(f"\nEngine {report.engine_version} vs simulator labels: "
          f"{report.agreeing}/{report.total} agree ({report.agreement_rate:.1%}).")
    width = max(len(cell.simulation_label.value) for cell in report.cells)
    for cell in report.cells:
        mark = "ok" if cell.agrees else "MISMATCH"
        print(f"  {cell.simulation_label.value:<{width}}  -> {cell.outcome.value:<20} "
              f"{cell.count:>4}  {mark}")


def main() -> int:
    session_factory = get_session_factory()
    outcomes: Counter[str] = Counter()
    incidents = 0
    with session_factory() as db:
        while True:
            trip_ids = validation_repository.trips_without_run(
                db,
                engine_version=ENGINE_VERSION,
                thresholds_hash=DEFAULT_THRESHOLDS.digest(),
                limit=BATCH_SIZE,
            )
            if not trip_ids:
                break
            for trip_id in trip_ids:
                result = detection.validate_and_detect(db, trip_id)
                outcomes[result.validation.outcome.value] += 1
                incidents += result.incident_id is not None
            db.commit()  # one transaction per batch

        validated = sum(outcomes.values())
        summary = ", ".join(f"{count} {name}" for name, count in sorted(outcomes.items()))
        print(f"Validated {validated} trips" + (f" ({summary})" if summary else "")
              + f"; {incidents} have an auto-detected incident.")
        _print_agreement(validation_service.simulation_agreement(db))
    return 0


if __name__ == "__main__":
    sys.exit(main())
