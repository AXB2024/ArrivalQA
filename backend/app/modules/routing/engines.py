"""Routing engines behind one small interface (FR-06's routing service abstraction).

Two engines exist: Valhalla over HTTP, and fixtures, which read versioned JSON files in
`fixtures/` so regression testing works without Valhalla (in CI too). Every engine reports
an engine version and a map data version before routing; both go into the request hash,
so rebuilding Valhalla's map or editing a fixture file gives new computations instead of
returning stale ones.

Engines never raise for routing problems: they return a RouteResult whose status says
what happened (ok, no route, engine unavailable, engine error).
"""

import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import httpx

from app.core.config import get_settings
from app.core.enums import PreferredSide, RouteComputationStatus, RoutingEngine
from app.core.geo import Coordinate
from app.modules.routing.models import RoutingConfiguration

FIXTURE_DIR = Path(__file__).parent / "fixtures"
FIXTURE_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,98}\.json$")
FIXTURE_SPEED_MPS = 8.33  # 30 km/h, only to give fixture routes a plausible duration

# Valhalla error codes that mean "these locations can't be routed", not "Valhalla broke".
_VALHALLA_NO_ROUTE_CODES = frozenset({154, 170, 171, 172, 442, 443})
# Key in a stored Valhalla response for the street the route ends on (see _final_edge).
FINAL_EDGE_KEY = "final_edge"


@dataclass(frozen=True)
class RouteRequest:
    origin: Coordinate
    destination: Coordinate
    destination_id: Any  # uuid.UUID | None; fixtures look routes up by destination


@dataclass(frozen=True)
class EngineInfo:
    available: bool
    engine_version: str | None = None
    map_data_version: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class RouteResult:
    status: RouteComputationStatus
    coordinates: list[tuple[float, float]] = field(default_factory=list)  # (lon, lat)
    distance_m: float | None = None
    duration_s: float | None = None
    error_detail: str | None = None
    raw_response: dict[str, Any] | None = None

    @property
    def endpoint(self) -> tuple[float, float] | None:
        return self.coordinates[-1] if self.coordinates else None


def ends_on_one_way(raw_response: dict[str, Any] | None) -> bool:
    """Whether cars can use the route's last street in only one direction. False when that
    isn't known, as for fixtures and routes stored before the street was recorded."""
    edge = (raw_response or {}).get(FINAL_EDGE_KEY)
    return isinstance(edge, dict) and edge.get("traversability") in ("forward", "backward")


class RoutingClient(Protocol):
    def info(self) -> EngineInfo: ...

    def route(self, request: RouteRequest) -> RouteResult: ...


def decode_polyline(encoded: str, precision: int = 6) -> list[tuple[float, float]]:
    """Decode a Google-style encoded polyline (Valhalla uses 6 digits) into (lon, lat)."""
    coordinates: list[tuple[float, float]] = []
    index = lat = lon = 0
    factor = 10**precision
    while index < len(encoded):
        deltas = []
        for _ in range(2):
            shift = result = 0
            while True:
                byte = ord(encoded[index]) - 63
                index += 1
                result |= (byte & 0x1F) << shift
                shift += 5
                if byte < 0x20:
                    break
            deltas.append(~(result >> 1) if result & 1 else result >> 1)
        lat += deltas[0]
        lon += deltas[1]
        coordinates.append((lon / factor, lat / factor))
    return coordinates


def _haversine_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    lon1, lat1, lon2, lat2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(
        (lon2 - lon1) / 2
    ) ** 2
    return 2 * 6_371_008.8 * math.asin(math.sqrt(h))


class ValhallaClient:
    def __init__(
        self,
        base_url: str,
        *,
        costing: str,
        costing_options: dict[str, Any],
        preferred_side: PreferredSide | None,
        timeout_s: float,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout_s = timeout_s
        self._transport = transport
        self._costing = costing
        self._costing_options = costing_options
        self._preferred_side = preferred_side

    def _http(self) -> httpx.Client:
        return httpx.Client(
            base_url=self._base_url, timeout=self._timeout_s, transport=self._transport
        )

    def info(self) -> EngineInfo:
        try:
            with self._http() as http:
                response = http.get("/status", params={"verbose": "true"})
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            return EngineInfo(available=False, error=f"Valhalla status check failed: {exc}")
        modified = body.get("tileset_last_modified")
        return EngineInfo(
            available=True,
            engine_version=str(body["version"]) if body.get("version") else None,
            map_data_version=None if modified is None else f"tileset:{modified}",
        )

    def _payload(self, request: RouteRequest) -> dict[str, Any]:
        destination: dict[str, Any] = {
            "lat": request.destination.lat,
            "lon": request.destination.lon,
        }
        if self._preferred_side is not None:
            destination["preferred_side"] = self._preferred_side.value
        payload: dict[str, Any] = {
            "locations": [{"lat": request.origin.lat, "lon": request.origin.lon}, destination],
            "costing": self._costing,
            "units": "kilometers",
            "directions_type": "none",
        }
        if self._costing_options:
            payload["costing_options"] = {self._costing: self._costing_options}
        return payload

    def _final_edge(self, shape: str) -> dict[str, Any] | None:
        """The street segment a route ends on. /route doesn't say whether it is one-way, so
        the route's own shape is looked up again. None when Valhalla can't match the shape;
        connection failures and server errors raise httpx.HTTPError."""
        payload: dict[str, Any] = {
            "encoded_polyline": shape,
            "costing": self._costing,
            "shape_match": "walk_or_snap",
            "filters": {
                "attributes": ["edge.way_id", "edge.names", "edge.traversability"],
                "action": "include",
            },
        }
        if self._costing_options:
            payload["costing_options"] = {self._costing: self._costing_options}
        with self._http() as http:
            response = http.post("/trace_attributes", json=payload)
        if response.status_code >= 500:
            response.raise_for_status()
        try:
            edge = response.json()["edges"][-1]
        except (ValueError, KeyError, TypeError, IndexError):
            return None
        return edge if isinstance(edge, dict) else None

    def route(self, request: RouteRequest) -> RouteResult:
        try:
            with self._http() as http:
                response = http.post("/route", json=self._payload(request))
        except httpx.TimeoutException:
            return RouteResult(RouteComputationStatus.ENGINE_UNAVAILABLE, error_detail="timeout")
        except httpx.TransportError as exc:
            return RouteResult(
                RouteComputationStatus.ENGINE_UNAVAILABLE, error_detail=type(exc).__name__
            )
        try:
            body = response.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            return RouteResult(
                RouteComputationStatus.ENGINE_ERROR,
                error_detail=f"HTTP {response.status_code} without a JSON body",
            )
        if response.status_code >= 400:
            code = body.get("error_code")
            status = (
                RouteComputationStatus.NO_ROUTE
                if response.status_code == 400 and code in _VALHALLA_NO_ROUTE_CODES
                else RouteComputationStatus.ENGINE_ERROR
            )
            detail = f"HTTP {response.status_code}, Valhalla error {code}: {body.get('error')}"
            return RouteResult(status, error_detail=detail, raw_response=body)
        try:
            trip = body["trip"]
            coordinates: list[tuple[float, float]] = []
            for leg in trip["legs"]:
                points = decode_polyline(leg["shape"])
                coordinates.extend(points[1:] if coordinates else points)
            summary = trip["summary"]
            distance_m = float(summary["length"]) * 1000.0
            duration_s = float(summary["time"])
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            return RouteResult(
                RouteComputationStatus.ENGINE_ERROR,
                error_detail=f"Unexpected Valhalla response: {exc!r}",
                raw_response=body,
            )
        if len(coordinates) < 2:
            return RouteResult(
                RouteComputationStatus.ENGINE_ERROR,
                error_detail="Valhalla returned a route with fewer than two points",
                raw_response=body,
            )
        try:
            body[FINAL_EDGE_KEY] = self._final_edge(trip["legs"][-1]["shape"])
        except httpx.TransportError as exc:
            return RouteResult(
                RouteComputationStatus.ENGINE_UNAVAILABLE,
                error_detail=f"final street lookup: {type(exc).__name__}",
            )
        except httpx.HTTPStatusError as exc:
            return RouteResult(
                RouteComputationStatus.ENGINE_ERROR,
                error_detail=f"final street lookup: HTTP {exc.response.status_code}",
            )
        # The shape is kept in `coordinates`; storing it twice would only bloat the row.
        for leg in body["trip"]["legs"]:
            leg.pop("shape", None)
        return RouteResult(
            RouteComputationStatus.OK,
            coordinates=coordinates,
            distance_m=distance_m,
            duration_s=duration_s,
            raw_response=body,
        )


@dataclass(frozen=True)
class Fixture:
    description: str
    # destination id (string) -> (lon, lat) where routes to it end
    endpoints: dict[str, tuple[float, float]]
    digest: str


def fixture_path(name: str) -> Path:
    if not FIXTURE_NAME.match(name):
        raise ValueError(f"Invalid fixture name: {name!r}")
    return FIXTURE_DIR / name


def load_fixture(name: str) -> Fixture:
    raw = fixture_path(name).read_bytes()
    body = json.loads(raw)
    endpoints = {
        destination_id: (float(route["endpoint"]["lon"]), float(route["endpoint"]["lat"]))
        for destination_id, route in body.get("routes", {}).items()
    }
    return Fixture(
        description=str(body.get("description", "")),
        endpoints=endpoints,
        digest=hashlib.sha256(raw).hexdigest(),
    )


def available_fixtures() -> list[str]:
    return sorted(p.name for p in FIXTURE_DIR.glob("*.json") if FIXTURE_NAME.match(p.name))


class FixtureClient:
    """Routes from a versioned file: a route to a listed destination ends at the file's
    endpoint for it, any other route ends at the requested point. The line is drawn
    straight from origin to endpoint, since only where a route ends is being tested."""

    ENGINE_VERSION = "fixture/1"

    def __init__(self, name: str) -> None:
        self._name = name

    def _load(self) -> Fixture | None:
        try:
            return load_fixture(self._name)
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def info(self) -> EngineInfo:
        fixture = self._load()
        if fixture is None:
            return EngineInfo(available=False, error=f"Fixture {self._name} can't be read")
        return EngineInfo(
            available=True,
            engine_version=self.ENGINE_VERSION,
            map_data_version=f"{self._name}@sha256:{fixture.digest[:12]}",
        )

    def route(self, request: RouteRequest) -> RouteResult:
        fixture = self._load()
        if fixture is None:
            return RouteResult(
                RouteComputationStatus.ENGINE_ERROR,
                error_detail=f"Fixture {self._name} can't be read",
            )
        origin = (request.origin.lon, request.origin.lat)
        endpoint = fixture.endpoints.get(
            str(request.destination_id), (request.destination.lon, request.destination.lat)
        )
        distance = _haversine_m(origin, endpoint)
        return RouteResult(
            RouteComputationStatus.OK,
            coordinates=[origin, endpoint],
            distance_m=distance,
            duration_s=distance / FIXTURE_SPEED_MPS,
            raw_response={"fixture": self._name, "listed": str(request.destination_id)
                          in fixture.endpoints},
        )


def client_for(config: RoutingConfiguration) -> RoutingClient:
    """The engine client a configuration routes with. Tests replace this function."""
    if config.engine == RoutingEngine.FIXTURE:
        assert config.fixture_ref is not None  # CHECK rule fixture_ref_matches_engine
        return FixtureClient(config.fixture_ref)
    settings = get_settings()
    if not settings.valhalla_url:
        return _UnconfiguredClient()
    return ValhallaClient(
        settings.valhalla_url,
        costing=config.costing,
        costing_options=config.costing_options,
        preferred_side=config.preferred_side,
        timeout_s=settings.routing_timeout_seconds,
    )


class _UnconfiguredClient:
    def info(self) -> EngineInfo:
        return EngineInfo(available=False, error="VALHALLA_URL is not set")

    def route(self, request: RouteRequest) -> RouteResult:
        return RouteResult(
            RouteComputationStatus.ENGINE_UNAVAILABLE, error_detail="VALHALLA_URL is not set"
        )
