"""Routing engines without a network or database: polyline decoding, the Valhalla client
against mocked HTTP, the fixture engine, and where a car following a route stops."""

import json
import math
import uuid
from typing import Any

import httpx
import pytest

from app.core.enums import PreferredSide, RouteComputationStatus, RoutingEngine
from app.core.geo import Coordinate
from app.modules.routing import engines
from app.modules.routing.engines import (
    FixtureClient,
    RouteRequest,
    ValhallaClient,
    decode_polyline,
    ends_on_one_way,
    load_fixture,
)
from app.modules.routing.stops import CURB_OFFSET_M, curb_stop, modelled_stop

ORIGIN = Coordinate(lon=-122.42, lat=37.76)
DESTINATION = Coordinate(lon=-122.4214, lat=37.7854)
HYDE_STREET = {"way_id": 1388627905, "names": ["Hyde Street"], "traversability": "forward"}
REQUEST = RouteRequest(origin=ORIGIN, destination=DESTINATION, destination_id=None)


def _encode(coordinates: list[tuple[float, float]], precision: int = 6) -> str:
    """Encode (lon, lat) pairs as a polyline, to build realistic Valhalla responses."""
    factor = 10**precision
    out, last_lat, last_lon = [], 0, 0
    for lon, lat in coordinates:
        lat_i, lon_i = round(lat * factor), round(lon * factor)
        for delta in (lat_i - last_lat, lon_i - last_lon):
            value = ~(delta << 1) if delta < 0 else delta << 1
            while value >= 0x20:
                out.append(chr((0x20 | (value & 0x1F)) + 63))
                value >>= 5
            out.append(chr(value + 63))
        last_lat, last_lon = lat_i, lon_i
    return "".join(out)


def test_decode_polyline_matches_the_reference_example() -> None:
    # Google's documented example, at precision 5.
    decoded = decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@", precision=5)
    assert decoded == [(-120.2, 38.5), (-120.95, 40.7), (-126.453, 43.252)]


def test_decode_polyline_round_trips_precision_six() -> None:
    points = [(-122.420001, 37.760002), (-122.421484, 37.785903)]
    assert decode_polyline(_encode(points)) == points


def _client(
    handler: Any, *, preferred_side: PreferredSide | None = None, options: Any = None
) -> ValhallaClient:
    return ValhallaClient(
        "http://valhalla:8002/",
        costing="auto",
        costing_options=options or {},
        preferred_side=preferred_side,
        timeout_s=1.0,
        transport=httpx.MockTransport(handler),
    )


def _route_body(coordinates: list[tuple[float, float]]) -> dict[str, Any]:
    return {
        "trip": {
            "legs": [{"shape": _encode(coordinates), "summary": {}}],
            "summary": {"length": 3.462, "time": 539.9},
            "locations": [{}, {"side_of_street": "right"}],
        }
    }


def test_valhalla_route_sends_the_configuration_and_decodes_the_shape() -> None:
    seen: dict[str, Any] = {}
    shape = [(-122.42, 37.76), (-122.4212, 37.785), (-122.4214, 37.7853)]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/trace_attributes":
            seen["trace"] = json.loads(request.content)
            return httpx.Response(200, json={"edges": [{"way_id": 1}, HYDE_STREET]})
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=_route_body(shape))

    client = _client(handler, preferred_side=PreferredSide.SAME, options={"use_highways": 0})
    result = client.route(REQUEST)

    assert seen["path"] == "/route"
    body = seen["body"]
    assert body["costing"] == "auto"
    assert body["costing_options"] == {"auto": {"use_highways": 0}}
    assert body["locations"][0] == {"lat": 37.76, "lon": -122.42}
    assert body["locations"][1]["preferred_side"] == "same"
    assert result.status == RouteComputationStatus.OK
    assert result.coordinates == shape
    assert result.endpoint == shape[-1]
    assert result.distance_m == pytest.approx(3462.0)
    assert result.duration_s == pytest.approx(539.9)
    assert result.raw_response is not None
    assert "shape" not in result.raw_response["trip"]["legs"][0]  # stored once, as geometry
    assert decode_polyline(seen["trace"]["encoded_polyline"]) == shape
    assert seen["trace"]["costing_options"] == {"auto": {"use_highways": 0}}
    assert result.raw_response["final_edge"] == HYDE_STREET
    assert ends_on_one_way(result.raw_response)


def _trace_client(trace: Any) -> ValhallaClient:
    """Routes normally; `trace` answers (or raises for) the final street lookup."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/trace_attributes":
            answer: httpx.Response = trace(request)
            return answer
        return httpx.Response(200, json=_route_body([(-122.42, 37.76), (-122.43, 37.77)]))

    return _client(handler)


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(400, json={"error_code": 443, "error": "No match"}),
        httpx.Response(200, json={"edges": []}),
        httpx.Response(200, text="not json"),
    ],
)
def test_an_unmatched_final_street_keeps_the_route_but_not_as_one_way(
    answer: httpx.Response,
) -> None:
    result = _trace_client(lambda _: answer).route(REQUEST)
    assert result.status == RouteComputationStatus.OK
    assert result.raw_response is not None and result.raw_response["final_edge"] is None
    assert not ends_on_one_way(result.raw_response)


def test_a_failed_final_street_lookup_fails_the_route() -> None:
    # Guessing the curb would store a verdict that a later run could contradict.
    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    assert _trace_client(slow).route(REQUEST).status == RouteComputationStatus.ENGINE_UNAVAILABLE
    broken = _trace_client(lambda r: httpx.Response(500, json={}, request=r)).route(REQUEST)
    assert broken.status == RouteComputationStatus.ENGINE_ERROR


def test_only_a_known_single_direction_counts_as_one_way() -> None:
    assert ends_on_one_way({"final_edge": {"traversability": "backward"}})
    assert not ends_on_one_way({"final_edge": {"traversability": "both"}})
    assert not ends_on_one_way({"trip": {}})  # stored before the street was recorded
    assert not ends_on_one_way(None)


def test_valhalla_without_preferences_sends_neither_option() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/route":
            seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=_route_body([(-122.42, 37.76), (-122.43, 37.77)]))

    _client(handler).route(REQUEST)
    assert "costing_options" not in seen["body"]
    assert "preferred_side" not in seen["body"]["locations"][1]


@pytest.mark.parametrize(
    ("status_code", "body", "expected"),
    [
        (400, {"error_code": 442, "error": "No path could be found"}, "no_route"),
        (400, {"error_code": 171, "error": "No suitable edges"}, "no_route"),
        (400, {"error_code": 154, "error": "Path distance exceeds limit"}, "no_route"),
        (400, {"error_code": 100, "error": "Failed to parse json request"}, "engine_error"),
        (500, {"error": "boom"}, "engine_error"),
    ],
)
def test_valhalla_errors_are_classified(
    status_code: int, body: dict[str, Any], expected: str
) -> None:
    result = _client(lambda _: httpx.Response(status_code, json=body)).route(REQUEST)
    assert result.status == RouteComputationStatus(expected)
    assert result.error_detail is not None and str(status_code) in result.error_detail
    assert result.coordinates == []


def test_valhalla_non_json_and_malformed_answers_are_engine_errors() -> None:
    text = _client(lambda _: httpx.Response(502, text="<html>bad gateway</html>")).route(REQUEST)
    assert text.status == RouteComputationStatus.ENGINE_ERROR
    malformed = _client(lambda _: httpx.Response(200, json={"trip": {}})).route(REQUEST)
    assert malformed.status == RouteComputationStatus.ENGINE_ERROR


def test_valhalla_connection_failures_and_timeouts_mean_unavailable() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    assert _client(refuse).route(REQUEST).status == RouteComputationStatus.ENGINE_UNAVAILABLE
    timed_out = _client(slow).route(REQUEST)
    assert timed_out.status == RouteComputationStatus.ENGINE_UNAVAILABLE
    assert timed_out.error_detail == "timeout"


def test_valhalla_info_reads_versions_from_status() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/status" and request.url.params["verbose"] == "true"
        return httpx.Response(
            200, json={"version": "3.9.3-c6452269c", "tileset_last_modified": 1798473327}
        )

    info = _client(handler).info()
    assert info.available
    assert info.engine_version == "3.9.3-c6452269c"
    assert info.map_data_version == "tileset:1798473327"

    down = _client(lambda _: httpx.Response(503, json={})).info()
    assert not down.available and down.error is not None


def test_unconfigured_valhalla_is_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    class Settings:
        valhalla_url = None
        routing_timeout_seconds = 1.0

    monkeypatch.setattr(engines, "get_settings", lambda: Settings())
    config: Any = type("Config", (), {"engine": RoutingEngine.VALHALLA})()
    client = engines.client_for(config)
    assert not client.info().available
    assert client.route(REQUEST).status == RouteComputationStatus.ENGINE_UNAVAILABLE


# ---------------------------------------------------------------- fixtures


def test_committed_fixtures_are_listed_and_readable() -> None:
    names = engines.available_fixtures()
    assert names == [
        "sim-nav-2026.44.0.json",
        "sim-nav-2026.48.2.json",
        "sim-nav-2026.50.0.json",
    ]
    assert len(load_fixture("sim-nav-2026.44.0.json").endpoints) == 3
    assert len(load_fixture("sim-nav-2026.48.2.json").endpoints) == 5
    assert len(load_fixture("sim-nav-2026.50.0.json").endpoints) == 2


@pytest.mark.parametrize("name", ["../secrets.json", "x/y.json", "noext", ".hidden.json"])
def test_fixture_names_cannot_leave_the_folder(name: str) -> None:
    with pytest.raises(ValueError):
        engines.fixture_path(name)


def test_fixture_routes_end_at_listed_endpoint_or_requested_point() -> None:
    fixture = load_fixture("sim-nav-2026.48.2.json")
    listed_id, listed_end = next(iter(fixture.endpoints.items()))
    client = FixtureClient("sim-nav-2026.48.2.json")

    listed = client.route(
        RouteRequest(origin=ORIGIN, destination=DESTINATION, destination_id=uuid.UUID(listed_id))
    )
    assert listed.status == RouteComputationStatus.OK
    assert listed.coordinates == [(ORIGIN.lon, ORIGIN.lat), listed_end]

    other = client.route(REQUEST)
    assert other.endpoint == (DESTINATION.lon, DESTINATION.lat)
    assert other.distance_m is not None and other.distance_m > 2500


def test_fixture_info_identifies_the_file_contents() -> None:
    info = FixtureClient("sim-nav-2026.44.0.json").info()
    digest = load_fixture("sim-nav-2026.44.0.json").digest
    assert info.available
    assert info.engine_version == "fixture/1"
    assert info.map_data_version == f"sim-nav-2026.44.0.json@sha256:{digest[:12]}"
    missing = FixtureClient("missing.json")
    assert not missing.info().available
    assert missing.route(REQUEST).status == RouteComputationStatus.ENGINE_ERROR


def test_rebuilding_the_fixtures_gives_the_committed_files() -> None:
    from seed.build_routing_fixtures import build, render

    for name, body in build().items():
        assert engines.fixture_path(name).read_text(encoding="utf-8") == render(body), name


# ---------------------------------------------------------------- modelled stops

_M_PER_DEG_LAT = 111_320.0


def _offset_m(a: tuple[float, float], b: Coordinate) -> tuple[float, float]:
    east = (b.lon - a[0]) * _M_PER_DEG_LAT * math.cos(math.radians(a[1]))
    return east, (b.lat - a[1]) * _M_PER_DEG_LAT


@pytest.mark.parametrize(
    ("previous", "expected_east", "expected_north"),
    [
        ((-122.4, 37.7590), CURB_OFFSET_M, 0.0),  # northbound: right is east
        ((-122.4, 37.7610), -CURB_OFFSET_M, 0.0),  # southbound: right is west
        ((-122.401, 37.76), 0.0, -CURB_OFFSET_M),  # eastbound: right is south
        ((-122.399, 37.76), 0.0, CURB_OFFSET_M),  # westbound: right is north
    ],
)
def test_curb_stop_is_on_the_right_of_the_final_direction(
    previous: tuple[float, float], expected_east: float, expected_north: float
) -> None:
    end = (-122.4, 37.76)
    stop = curb_stop([previous, end])
    assert stop is not None
    east, north = _offset_m(end, stop)
    assert east == pytest.approx(expected_east, abs=0.05)
    assert north == pytest.approx(expected_north, abs=0.05)


@pytest.mark.parametrize(
    ("destination_lon", "one_way", "expected_east"),
    [
        (-122.4002, True, -CURB_OFFSET_M),  # one-way, destination on the left: left curb
        (-122.3998, True, CURB_OFFSET_M),  # one-way, destination on the right
        (-122.4002, False, CURB_OFFSET_M),  # two-way: always the right curb
    ],
)
def test_one_way_streets_allow_the_left_curb(
    destination_lon: float, one_way: bool, expected_east: float
) -> None:
    end = (-122.4, 37.76)
    stop = curb_stop(  # northbound
        [(-122.4, 37.759), end],
        destination=Coordinate(lon=destination_lon, lat=37.7601),
        one_way=one_way,
    )
    assert stop is not None
    assert _offset_m(end, stop)[0] == pytest.approx(expected_east, abs=0.05)


def test_curb_stop_skips_duplicate_final_points_and_handles_one_point() -> None:
    end = (-122.4, 37.76)
    stop = curb_stop([(-122.4, 37.759), end, end])
    assert stop is not None and _offset_m(end, stop)[0] == pytest.approx(CURB_OFFSET_M, abs=0.05)
    assert curb_stop([end]) == Coordinate(lon=end[0], lat=end[1])
    assert curb_stop([]) is None


def test_fixture_routes_are_not_offset() -> None:
    route = [(-122.4, 37.759), (-122.4, 37.76)]
    assert modelled_stop(RoutingEngine.FIXTURE, route) == Coordinate(lon=-122.4, lat=37.76)
    assert modelled_stop(RoutingEngine.VALHALLA, route) != Coordinate(lon=-122.4, lat=37.76)
