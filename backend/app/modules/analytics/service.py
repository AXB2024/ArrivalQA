"""Dashboard metrics.

Trips are counted by their default-threshold verdict from the current engine version, not by
their `is_current` verdict: an engineer re-running one trip with experimental thresholds
makes that verdict current, and one experiment must not move the fleet's failure rate.
"""

from collections import Counter, defaultdict

from sqlalchemy.orm import Session

from app.core.enums import IncidentStatus, ValidationOutcome
from app.core.versions import version_sort_key
from app.modules.analytics import repository
from app.modules.analytics.repository import OverviewFilters
from app.modules.analytics.schemas import (
    FAILURE_RATE_DEFINITION,
    ArrivalCounts,
    IncidentCounts,
    OverviewOut,
    VersionArrivals,
)
from app.modules.validation.thresholds import DEFAULT_THRESHOLDS, ENGINE_VERSION

VerdictCounts = Counter[ValidationOutcome | None]


def arrival_counts(counts: VerdictCounts) -> ArrivalCounts:
    successful = counts[ValidationOutcome.SUCCESS]
    alternate = counts[ValidationOutcome.ACCEPTABLE_ALTERNATE]
    failed = counts[ValidationOutcome.INCORRECT]
    judged = successful + alternate + failed
    return ArrivalCounts(
        completed_trips=sum(counts.values()),
        successful=successful,
        acceptable_alternate=alternate,
        failed=failed,
        unknown=counts[ValidationOutcome.UNKNOWN],
        not_validated=counts[None],
        confirmed_arrivals=successful + alternate,
        judged_trips=judged,
        failure_rate=round(failed / judged, 4) if judged else None,
    )


def overview(db: Session, filters: OverviewFilters) -> OverviewOut:
    thresholds_hash = DEFAULT_THRESHOLDS.digest()
    per_version: defaultdict[str, VerdictCounts] = defaultdict(Counter)
    total: VerdictCounts = Counter()
    for version, outcome, trips in repository.completed_trips_by_verdict(
        db, filters, engine_version=ENGINE_VERSION, thresholds_hash=thresholds_hash
    ):
        per_version[version][outcome] += trips
        total[outcome] += trips

    statuses = repository.incidents_by_status(db, filters)
    by_status = {status: statuses.get(status, 0) for status in IncidentStatus}
    incident_total = sum(by_status.values())
    resolved = by_status[IncidentStatus.RESOLVED]

    return OverviewOut(
        period_from=filters.period_from,
        period_to=filters.period_to,
        is_simulated=filters.is_simulated,
        engine_version=ENGINE_VERSION,
        thresholds_hash=thresholds_hash,
        failure_rate_definition=FAILURE_RATE_DEFINITION,
        arrivals=arrival_counts(total),
        incidents=IncidentCounts(
            total=incident_total,
            open=incident_total - resolved,
            resolved=resolved,
            by_status=by_status,
        ),
        by_software_version=[
            VersionArrivals(
                software_version=version, **arrival_counts(per_version[version]).model_dump()
            )
            for version in sorted(per_version, key=version_sort_key)
        ],
    )
