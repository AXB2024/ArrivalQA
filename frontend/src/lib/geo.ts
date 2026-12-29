import type { Position } from "geojson";

import type { Coordinate, Polygon } from "../types/common";

const METRES_PER_DEGREE = 111_320;

export const toPosition = ({ lon, lat }: Coordinate): [number, number] => [lon, lat];

/** A circle as a polygon, for acceptance radii. Flat-earth maths is exact to well under a
 * metre at these sizes (at most 200 m); the verdict itself comes from PostGIS. */
export function circlePolygon(center: Coordinate, radiusM: number, steps = 48): Polygon {
  const lonScale = METRES_PER_DEGREE * Math.cos((center.lat * Math.PI) / 180);
  const ring: Position[] = [];
  for (let step = 0; step < steps; step++) {
    const angle = (2 * Math.PI * step) / steps;
    ring.push([
      center.lon + (radiusM * Math.cos(angle)) / lonScale,
      center.lat + (radiusM * Math.sin(angle)) / METRES_PER_DEGREE,
    ]);
  }
  ring.push(ring[0]!);
  return { type: "Polygon", coordinates: [ring] };
}

/** Parse "37.77, -122.41" fields; null unless both are numbers in range. */
export function parseCoordinate(lat: string, lon: string): Coordinate | null {
  if (lat.trim() === "" || lon.trim() === "") return null;
  const parsed = { lat: Number(lat), lon: Number(lon) };
  const valid = Math.abs(parsed.lat) <= 90 && Math.abs(parsed.lon) <= 180;
  return valid ? parsed : null; // NaN fails both comparisons
}
