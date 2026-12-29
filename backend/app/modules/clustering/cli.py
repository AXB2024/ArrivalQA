"""Run incident clustering from the command line and print the clusters.

    docker compose exec backend python -m app.modules.clustering.cli [--eps 25] [--min-points 3]

Safe to re-run: the same parameters over the same incidents reuse the stored run.
"""

import argparse
import sys

from app.core.database import get_session_factory
from app.modules.clustering import service
from app.modules.clustering.schemas import DEFAULT_EPS_M, DEFAULT_MIN_POINTS, ClusteringParams


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--eps", type=float, default=DEFAULT_EPS_M, help="clustering distance (m)")
    parser.add_argument("--min-points", type=int, default=DEFAULT_MIN_POINTS)
    args = parser.parse_args(argv)
    params = ClusteringParams(eps_m=args.eps, min_points=args.min_points)

    with get_session_factory()() as db:
        result = service.run_clustering(db, None, params)
    run = result.run
    state = "New run" if result.created else "Reused stored run"
    print(f"{state} {run.id}: {result.incidents_considered} open incidents, "
          f"{run.cluster_count} clusters (eps {run.eps_m:g} m, min {run.min_points}).")
    for cluster in run.clusters:
        print(f"  {cluster.incident_count:>3} incidents  "
              f"{cluster.affected_vehicle_count:>3} vehicles  "
              f"r={cluster.radius_m:>5.1f} m  {cluster.category.value:<27} "
              f"{cluster.destination_name or '(no destination)'}  "
              f"[{', '.join(cluster.affected_software_versions)}]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
