"""The simulated fleet: software versions, their rollout, and the vehicles.

Vehicle attributes depend only on the vehicle's index, never on the run's random seed, so
runs with different seeds share the same vehicles without contradicting each other.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.core.enums import VehicleModel


@dataclass(frozen=True)
class SoftwareRelease:
    version: str
    released_at: datetime


RELEASES: tuple[SoftwareRelease, ...] = (
    SoftwareRelease("2026.36.1", datetime(2026, 9, 1, tzinfo=UTC)),
    SoftwareRelease("2026.40.3", datetime(2026, 10, 1, tzinfo=UTC)),
    SoftwareRelease("2026.44.0", datetime(2026, 10, 29, tzinfo=UTC)),
    # Candidate build with a deliberately introduced arrival regression (see scenarios.py).
    SoftwareRelease("2026.48.2", datetime(2026, 11, 26, tzinfo=UTC)),
)
REGRESSION_VERSION = "2026.48.2"

FLEET_SIZE = 24
_MODELS = (
    VehicleModel.MODEL_3,
    VehicleModel.MODEL_Y,
    VehicleModel.MODEL_Y,
    VehicleModel.MODEL_S,
    VehicleModel.MODEL_X,
    VehicleModel.CYBERTRUCK,
)


@dataclass(frozen=True)
class SimulatedVehicle:
    identifier: str
    model: VehicleModel
    # Days after each release before this vehicle installs it: a staggered rollout.
    rollout_delay_days: int

    def version_at(self, moment: datetime) -> str:
        installed = RELEASES[0].version
        for release in RELEASES:
            if release.released_at + timedelta(days=self.rollout_delay_days) <= moment:
                installed = release.version
        return installed


def fleet(size: int = FLEET_SIZE) -> list[SimulatedVehicle]:
    return [
        SimulatedVehicle(
            # "SIM-" makes simulated vehicles obvious even before anonymization.
            identifier=f"SIM-VEH-{index:04d}",
            model=_MODELS[index % len(_MODELS)],
            rollout_delay_days=(index * 7) % 12,
        )
        for index in range(1, size + 1)
    ]
