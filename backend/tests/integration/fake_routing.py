"""A fake Valhalla for integration tests, so no test ever calls the real routing engine
(the backend container has VALHALLA_URL set)."""

from dataclasses import dataclass, field
from typing import Any

import pytest

from app.core.enums import RouteComputationStatus, RoutingEngine
from app.modules.routing import engines
from app.modules.routing.engines import EngineInfo, RouteRequest, RouteResult
from tests.integration.site import lonlat

FIXTURE_BODY = {
    "name": "sim-nav-fixture",
    "version": "2026.44.0",
    "engine": "fixture",
    "fixture_ref": "sim-nav-2026.44.0.json",
}
FIXTURE_48_BODY = FIXTURE_BODY | {"version": "2026.48.2", "fixture_ref": "sim-nav-2026.48.2.json"}
VALHALLA_BODY = {"name": "valhalla-test", "version": "1", "engine": "valhalla"}

# Along the site's frontage street (y = -10), ending in front of the main entrance.
WESTBOUND = [(60.0, -10.0), (0.0, -10.0)]  # curb on the right is the hospital's side
EASTBOUND = [(-60.0, -10.0), (0.0, -10.0)]  # curb on the right is across the street


@dataclass
class FakeValhalla:
    route_xy: list[tuple[float, float]] = field(default_factory=lambda: list(WESTBOUND))
    info_result: EngineInfo = field(
        default_factory=lambda: EngineInfo(True, "3.9.3-test", "tileset:1")
    )
    status: RouteComputationStatus = RouteComputationStatus.OK
    one_way: bool = False  # whether the route's last street is one-way
    calls: int = 0

    def info(self) -> EngineInfo:
        return self.info_result

    def route(self, request: RouteRequest) -> RouteResult:
        self.calls += 1
        if self.status != RouteComputationStatus.OK:
            return RouteResult(self.status, error_detail="fake failure")
        return RouteResult(
            RouteComputationStatus.OK,
            coordinates=[lonlat(x, y) for x, y in self.route_xy],
            distance_m=60.0,
            duration_s=12.0,
            raw_response={
                "trip": {"fake": True},
                "final_edge": {"traversability": "forward" if self.one_way else "both"},
            },
        )


def install_fake_valhalla(monkeypatch: pytest.MonkeyPatch) -> FakeValhalla:
    fake = FakeValhalla()
    real = engines.client_for

    def client_for(config: Any) -> Any:
        return fake if config.engine == RoutingEngine.VALHALLA else real(config)

    monkeypatch.setattr(engines, "client_for", client_for)
    return fake
