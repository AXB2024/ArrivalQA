// Mirrors backend/app/core/enums.py, geo.py and pagination.py
import type { LineString, MultiPolygon, Point, Polygon } from "geojson";

export type { LineString, MultiPolygon, Point, Polygon };

export interface Coordinate {
  lon: number;
  lat: number;
}

export interface Page<T> {
  items: T[];
  page: number;
  page_size: number;
  total: number;
}

export type UserRole = "vehicle_owner" | "navigation_engineer" | "qa_engineer" | "engineering_manager";
export type VehicleModel = "model_3" | "model_y" | "model_s" | "model_x" | "cybertruck";
export type DataSource = "osm_verified" | "manually_curated" | "simulated";
export type ArrivalPointKind =
  | "main_entrance"
  | "emergency_entrance"
  | "drop_off"
  | "parking_entrance"
  | "parking_lot"
  | "side_entrance"
  | "loading_dock";
export type TripStatus = "in_progress" | "completed" | "cancelled" | "aborted";
export type SimulationLabel =
  | "success"
  | "incorrect_arrival"
  | "recurring_failure"
  | "alternate_arrival"
  | "regression"
  | "insufficient_data";
export type ValidationOutcome = "success" | "incorrect" | "acceptable_alternate" | "unknown";
export type FailureAttribution = "routing_endpoint" | "final_approach" | "indeterminate";
export type FailureCategory =
  | "incorrect_address"
  | "incorrect_entrance"
  | "incorrect_driveway"
  | "incorrect_parking_location"
  | "incorrect_side_of_road";
export type IncidentSource = "owner_report" | "auto_detected";
export type IncidentStatus =
  | "reported"
  | "under_investigation"
  | "confirmed"
  | "pending_validation"
  | "resolved";
export type ResolutionReason = "fixed" | "not_reproducible" | "duplicate" | "expected_behavior";
export type RoutingEngine = "valhalla" | "fixture";
