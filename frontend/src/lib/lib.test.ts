import { expect, test } from "vitest";

import type { ArrivalPointShape } from "../types/api";
import type { IncidentStatus } from "../types/common";
import { formatAge, formatMetres, formatRate, label, toLocalInput } from "./format";
import { circlePolygon, parseCoordinate } from "./geo";
import { createIdempotencyKeys } from "./idempotency";
import { nextStatuses, resolutionReasons } from "./lifecycle";
import { combine, drawArrivalPoints, drawPlace } from "./mapLayers";

const HERE = { lat: 37.7793, lon: -122.4194 };

test("a missing failure rate is not shown as zero", () => {
  expect(formatRate(null)).toBe("No data");
  expect(formatRate(0)).toBe("0.0%");
  expect(formatRate(0.3236)).toBe("32.4%");
});

test("labels, distances and ages read naturally", () => {
  expect(label("under_investigation")).toBe("Under investigation");
  expect(label("ARRIVED_AT_PRIMARY")).toBe("Arrived at primary");
  expect(label("model_y")).toBe("Model Y");
  expect([formatMetres(null), formatMetres(12.6), formatMetres(4700)]).toEqual(["–", "13 m", "4.7 km"]);
  const now = Date.parse("2026-12-28T12:00:00Z");
  expect(formatAge("2026-12-28T11:59:50Z", now)).toBe("just now");
  expect(formatAge("2026-12-28T10:30:00Z", now)).toBe("1 hour ago");
  expect(formatAge("2026-12-25T12:00:00Z", now)).toBe("3 days ago");
});

test("a local time input round-trips to the same minute", () => {
  const moment = new Date("2026-12-28T15:42:00Z");
  expect(new Date(toLocalInput(moment)).getTime()).toBe(moment.getTime());
});

test("coordinates must be complete numbers in range", () => {
  expect(parseCoordinate("37.7793", "-122.4194")).toEqual(HERE);
  for (const [lat, lon] of [["", "-122"], ["37", " "], ["north", "-122"], ["91", "0"], ["0", "181"]] as const) {
    expect(parseCoordinate(lat, lon)).toBeNull();
  }
});

test("a radius is drawn closed and to scale", () => {
  const ring = circlePolygon(HERE, 100).coordinates[0]!;
  expect(ring[0]).toEqual(ring.at(-1));
  const metresNorth = Math.max(...ring.map(([, lat]) => (lat! - HERE.lat) * 111_320));
  const metresEast = Math.max(...ring.map(([lon]) => (lon! - HERE.lon) * 111_320 * Math.cos((HERE.lat * Math.PI) / 180)));
  expect(metresNorth).toBeCloseTo(100, 0);
  expect(metresEast).toBeCloseTo(100, 0);
});

test("retrying a report reuses its key and editing it makes a new one", () => {
  const keyFor = createIdempotencyKeys();
  const first = keyFor({ description: "a" });
  expect(first).toMatch(/^[0-9a-f]{32}$/);
  expect(keyFor({ description: "a" })).toBe(first);
  expect(keyFor({ description: "b" })).not.toBe(first);
});

test("fixed is only offered once a fix is pending validation", () => {
  const all: IncidentStatus[] = ["reported", "under_investigation", "confirmed", "pending_validation", "resolved"];
  expect(all.filter((status) => resolutionReasons(status).includes("fixed"))).toEqual(["pending_validation"]);
  expect(nextStatuses("resolved")).toEqual(["under_investigation"]);
  expect(all.every((status) => !nextStatuses(status).includes(status))).toBe(true);
});

test("map legends list each kind once and only what is drawn", () => {
  const point = (id: string, extra: Partial<ArrivalPointShape>): ArrivalPointShape => ({
    id, label: id, kind: "side_entrance", location: HERE, is_primary: false, is_acceptable: true, acceptance_radius_m: null, frontage_line: null, ...extra,
  });
  const points = drawArrivalPoints([point("a", { is_primary: true }), point("b", {}), point("c", {})], 30);
  const drawing = combine(points, drawPlace("actual", HERE), drawPlace("planned", null), points);

  expect(drawing.legend.map((item) => item.text)).toEqual(["Primary arrival point", "Acceptable arrival point", "Actual arrival"]);
  expect(points.markers[0]!.title).toContain("radius 30 m");
});
