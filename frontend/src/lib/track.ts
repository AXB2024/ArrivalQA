import type { TrackPathFeature, TripTrack } from "../types/api";
import type { LineString } from "../types/common";

/** The whole recorded path, or null when the trip has fewer than two GPS points. */
export function trackPath(track: TripTrack | null): LineString | null {
  const path = track?.features.find((feature): feature is TrackPathFeature => feature.properties.kind === "path");
  return path?.geometry ?? null;
}
