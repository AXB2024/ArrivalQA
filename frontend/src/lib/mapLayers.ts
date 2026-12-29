// How each kind of place looks on every map, so a colour or letter means the same everywhere.
import type { LegendItem, MapArea, MapLine, MapMarker } from "../components/MapView";
import type { ArrivalPointShape } from "../types/api";
import type { Coordinate, LineString, MultiPolygon } from "../types/common";
import { formatMetres, label } from "./format";
import { circlePolygon, toPosition } from "./geo";

export const MAP_COLORS = {
  origin: "#5f6368",
  intended: "#1b64be",
  planned: "#6a4ce2",
  actual: "#191919",
  acceptable: "#08801a",
  unacceptable: "#dc3c3d",
  track: "#257de0",
  replay: "#c2500f",
  property: "#8a8f96",
} as const;

export interface Drawing {
  markers: MapMarker[];
  lines: MapLine[];
  areas: MapArea[];
  legend: LegendItem[];
}

export const emptyDrawing = (): Drawing => ({ markers: [], lines: [], areas: [], legend: [] });

export function combine(...drawings: Drawing[]): Drawing {
  const all = emptyDrawing();
  for (const drawing of drawings) {
    all.markers.push(...drawing.markers);
    all.lines.push(...drawing.lines);
    all.areas.push(...drawing.areas);
    for (const item of drawing.legend) {
      if (!all.legend.some((existing) => existing.text === item.text)) all.legend.push(item);
    }
  }
  return all;
}

type PlaceKind = "origin" | "intended" | "planned" | "actual" | "replay";

const PLACES: Record<PlaceKind, { symbol: string; text: string }> = {
  origin: { symbol: "O", text: "Trip origin" },
  intended: { symbol: "D", text: "Intended destination" },
  planned: { symbol: "P", text: "Planned route endpoint" },
  actual: { symbol: "A", text: "Actual arrival" },
  replay: { symbol: "R", text: "Recomputed route stop" },
};

export function drawPlace(kind: PlaceKind, at: Coordinate | null, text?: string): Drawing {
  if (at === null) return emptyDrawing();
  const { symbol, text: standard } = PLACES[kind];
  const title = text ?? standard;
  return {
    ...emptyDrawing(),
    markers: [{ id: `${kind}:${title}`, at, symbol, color: MAP_COLORS[kind], title }],
    legend: [{ symbol, color: MAP_COLORS[kind], text: title }],
  };
}

export function drawArrivalPoints(points: ArrivalPointShape[], defaultRadiusM: number): Drawing {
  const drawing = emptyDrawing();
  for (const point of points) {
    const radius = point.acceptance_radius_m ?? defaultRadiusM;
    const color = point.is_acceptable ? MAP_COLORS.acceptable : MAP_COLORS.unacceptable;
    const symbol = point.is_acceptable ? (point.is_primary ? "★" : "✓") : "✕";
    drawing.markers.push({
      id: `point:${point.id}`,
      at: point.location,
      symbol,
      color,
      size: 20,
      title: `${point.label} (${label(point.kind).toLowerCase()}, ${point.is_acceptable ? "acceptable" : "known wrong place"}, radius ${formatMetres(radius)})`,
    });
    drawing.areas.push({ id: `radius:${point.id}`, geometry: circlePolygon(point.location, radius), color });
  }
  const has = (test: (point: ArrivalPointShape) => boolean) => points.some(test);
  if (has((p) => p.is_primary)) drawing.legend.push({ symbol: "★", color: MAP_COLORS.acceptable, text: "Primary arrival point" });
  if (has((p) => p.is_acceptable && !p.is_primary)) drawing.legend.push({ symbol: "✓", color: MAP_COLORS.acceptable, text: "Acceptable arrival point" });
  if (has((p) => !p.is_acceptable)) drawing.legend.push({ symbol: "✕", color: MAP_COLORS.unacceptable, text: "Known wrong place" });
  return drawing;
}

export function drawFootprint(footprint: MultiPolygon | null): Drawing {
  if (!footprint) return emptyDrawing();
  return {
    ...emptyDrawing(),
    areas: [{ id: "footprint", geometry: footprint, color: MAP_COLORS.property }],
    legend: [{ symbol: "", shape: "area", color: MAP_COLORS.property, text: "Property" }],
  };
}

export function drawRoute(kind: "track" | "replay", route: LineString | null | undefined, text: string): Drawing {
  if (!route) return emptyDrawing();
  return {
    ...emptyDrawing(),
    lines: [{ id: `${kind}:${text}`, coordinates: route.coordinates as [number, number][], color: MAP_COLORS[kind] }],
    legend: [{ symbol: "", shape: "line", color: MAP_COLORS[kind], text }],
  };
}

/** The gap between where the car should have stopped and where it did. */
export function drawGap(from: Coordinate, to: Coordinate): Drawing {
  return {
    ...emptyDrawing(),
    lines: [{ id: "gap", coordinates: [toPosition(from), toPosition(to)], color: MAP_COLORS.actual, dashed: true }],
    legend: [{ symbol: "", shape: "dashed", color: MAP_COLORS.actual, text: "Intended to actual" }],
  };
}
