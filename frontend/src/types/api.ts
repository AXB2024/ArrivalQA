// Mirrors the Pydantic response models in backend/app/modules/*/schemas.py
import type {
  ArrivalPointKind,
  Coordinate,
  DataSource,
  FailureAttribution,
  FailureCategory,
  IncidentSource,
  IncidentStatus,
  LineString,
  MultiPolygon,
  Point,
  Polygon,
  ResolutionReason,
  RoutingEngine,
  SimulationLabel,
  TripStatus,
  UserRole,
  ValidationOutcome,
  VehicleModel,
} from "./common";

// --- users and auth ---

export interface User {
  id: string;
  email: string;
  full_name: string;
  role: UserRole;
  is_active: boolean;
  created_at: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
  user: User;
}

export interface Engineer {
  id: string;
  full_name: string;
  role: UserRole;
  is_active: boolean;
}

// --- vehicles and trips ---

export interface Vehicle {
  id: string;
  anonymized_vehicle_id: string;
  owner_id: string | null;
  model: VehicleModel;
  software_version: string;
  is_simulated: boolean;
  created_at: string;
  updated_at: string;
}

export interface Trip {
  id: string;
  external_trip_id: string;
  vehicle_id: string;
  anonymized_vehicle_id: string;
  software_version: string;
  origin: Coordinate;
  requested_destination_id: string | null;
  requested_destination_text: string;
  requested_point: Coordinate;
  planned_endpoint: Coordinate | null;
  actual_arrival: Coordinate | null;
  arrival_accuracy_m: number | null;
  started_at: string;
  ended_at: string | null;
  status: TripStatus;
  is_simulated: boolean;
  simulation_label: SimulationLabel | null;
  created_at: string;
}

export interface TripDetail extends Trip {
  event_count: number;
}

export interface TrackPathFeature {
  type: "Feature";
  geometry: LineString;
  properties: { kind: "path"; event_count: number };
}

export interface TrackEventFeature {
  type: "Feature";
  geometry: Point;
  properties: {
    kind: "event";
    sequence_no: number;
    recorded_at: string;
    event_type: "gps_fix" | "route_planned" | "reroute" | "arrived" | "parked";
    speed_mps: number | null;
    heading_deg: number | null;
    accuracy_m: number | null;
  };
}

export interface TripTrack {
  type: "FeatureCollection";
  trip_id: string;
  features: (TrackPathFeature | TrackEventFeature)[];
}

// --- destinations ---

export interface Destination {
  id: string;
  name: string;
  category: string;
  address: string;
  location: Coordinate;
  data_source: DataSource;
  source_attribution: string;
  osm_type: "node" | "way" | "relation" | null;
  osm_id: number | null;
  active_arrival_point_count: number;
  created_at: string;
  updated_at: string;
}

/** What a map needs to draw an arrival point, live or frozen into a regression test. */
export interface ArrivalPointShape {
  id: string;
  label: string;
  kind: ArrivalPointKind;
  location: Coordinate;
  is_primary: boolean;
  is_acceptable: boolean;
  acceptance_radius_m: number | null;
  frontage_line: LineString | null;
}

export interface ArrivalPoint extends ArrivalPointShape {
  destination_id: string;
  data_source: DataSource;
  osm_node_id: number | null;
  is_active: boolean;
}

export interface DestinationDetail extends Destination {
  footprint: MultiPolygon | null;
  arrival_points: ArrivalPoint[];
}

// --- validation ---

export interface PointMeasurement {
  id: string;
  label: string;
  kind: ArrivalPointKind;
  is_primary: boolean;
  is_acceptable: boolean;
  radius_m: number | null;
  actual_distance_m: number | null;
  actual_crosses_frontage: boolean | null;
  actual_frontage_offset_m: number | null;
  planned_distance_m: number | null;
}

export interface ValidationMetrics {
  arrival_accuracy_m: number | null;
  inside_own_footprint: boolean | null;
  requested_to_planned_m: number | null;
  planned_to_actual_m: number | null;
  requested_to_actual_m: number | null;
  planned_endpoint_acceptable: boolean | null;
  points: PointMeasurement[];
}

export interface Validation {
  id: string;
  subject_type: "trip" | "incident";
  trip_id: string | null;
  incident_id: string | null;
  destination_id: string | null;
  outcome: ValidationOutcome;
  reason_code: string;
  explanation: string;
  matched_arrival_point_id: string | null;
  inferred_category: FailureCategory | null;
  attribution: FailureAttribution | null;
  metrics: ValidationMetrics;
  thresholds: Record<string, number>;
  engine_version: string;
  thresholds_hash: string;
  is_current: boolean;
  created_at: string;
}

// --- incidents ---

export interface IncidentHistoryEntry {
  id: string;
  from_status: IncidentStatus | null;
  to_status: IncidentStatus;
  changed_by: string | null;
  note: string | null;
  changed_at: string;
}

export interface Incident {
  id: string;
  source: IncidentSource;
  status: IncidentStatus;
  category: FailureCategory;
  reporter_id: string | null;
  assigned_to: string | null;
  trip_id: string | null;
  vehicle_id: string;
  destination_id: string | null;
  intended_destination_text: string;
  intended_arrival: Coordinate;
  actual_arrival: Coordinate;
  vehicle_model: VehicleModel;
  software_version: string;
  occurred_at: string;
  description: string;
  resolution_reason: ResolutionReason | null;
  is_simulated: boolean;
  lock_version: number;
  created_at: string;
  updated_at: string;
}

export interface IncidentDetail extends Incident {
  history: IncidentHistoryEntry[];
  validation: Validation | null;
  trip_validation: Validation | null;
}

export interface IncidentCreate {
  vehicle_id: string;
  trip_id: string | null;
  destination_id: string | null;
  intended_destination_text: string;
  intended_arrival: Coordinate;
  actual_arrival: Coordinate;
  occurred_at: string;
  description: string;
  category: FailureCategory;
}

export interface IncidentUpdate {
  lock_version: number;
  status?: IncidentStatus;
  resolution_reason?: ResolutionReason;
  assigned_to?: string | null;
  note?: string;
}

// --- clustering ---

export interface Cluster {
  id: string;
  clustering_run_id: string;
  destination_id: string | null;
  destination_name: string | null;
  category: FailureCategory;
  centroid: Coordinate;
  hull: Polygon | null;
  radius_m: number;
  incident_count: number;
  simulated_incident_count: number;
  affected_vehicle_count: number;
  affected_software_versions: string[];
  first_occurred_at: string;
  last_occurred_at: string;
}

export interface ClusterMember {
  incident_id: string;
  source: IncidentSource;
  status: IncidentStatus;
  vehicle_id: string;
  software_version: string;
  trip_id: string | null;
  occurred_at: string;
  actual_arrival: Coordinate;
  is_simulated: boolean;
}

export interface ClusterDetail extends Cluster {
  members: ClusterMember[];
}

export interface ClusteringRun {
  id: string;
  eps_m: number;
  min_points: number;
  included_statuses: IncidentStatus[];
  input_hash: string;
  created_by: string | null;
  created_at: string;
  cluster_count: number;
  clustered_incident_count: number;
  clusters: Cluster[];
}

export interface ClusteringRunResult {
  run: ClusteringRun;
  created: boolean;
  incidents_considered: number;
}

// --- routing ---

export interface ConfigurationRef {
  id: string;
  name: string;
  version: string;
  engine: RoutingEngine;
}

export interface RoutingConfiguration extends ConfigurationRef {
  costing: string;
  costing_options: Record<string, unknown>;
  preferred_side: "same" | "opposite" | "either" | null;
  fixture_ref: string | null;
  fixture_description: string | null;
  map_data_version: string | null;
  engine_version: string | null;
  config_hash: string;
  created_by: string | null;
  created_at: string;
}

export interface RouteComputation {
  id: string;
  source: "recomputed_route";
  trip_id: string | null;
  routing_configuration: ConfigurationRef;
  status: "ok" | "no_route" | "engine_unavailable" | "engine_error";
  origin: Coordinate;
  destination: Coordinate;
  endpoint: Coordinate | null;
  modelled_stop: Coordinate | null;
  route: LineString | null;
  distance_m: number | null;
  duration_s: number | null;
  engine_version: string | null;
  map_data_version: string | null;
  error_detail: string | null;
  computed_at: string;
}

export interface StopAssessment {
  outcome: ValidationOutcome;
  reason_code: string;
  explanation: string;
  inferred_category: FailureCategory | null;
}

export interface Replay {
  computation: RouteComputation;
  created: boolean;
  assessment: StopAssessment | null;
}

// --- regression testing ---

export interface RegressionTest {
  id: string;
  name: string;
  description: string | null;
  origin: Coordinate;
  destination_id: string;
  destination_name: string;
  intended_point: Coordinate;
  expected_outcome: ValidationOutcome;
  default_routing_configuration_id: string | null;
  incident_id: string | null;
  is_active: boolean;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface RegressionTestDetail extends RegressionTest {
  thresholds: Record<string, number>;
  arrival_points: (ArrivalPointShape & { source_arrival_point_id: string | null })[];
}

export interface RegressionTestCreate {
  name: string;
  description: string | null;
  incident_id: string | null;
  origin: Coordinate | null;
  destination_id: string | null;
  expected_outcome: ValidationOutcome;
}

export interface RunSummary {
  tests: number;
  baseline_passed: number;
  candidate_passed: number;
  new_failures: number;
  resolved_failures: number;
  unchanged_passing: number;
  unchanged_failing: number;
}

export interface RegressionRun {
  id: string;
  baseline: ConfigurationRef;
  candidate: ConfigurationRef;
  status: "running" | "completed" | "failed";
  summary: RunSummary | null;
  error: string | null;
  triggered_by: string;
  started_at: string;
  finished_at: string | null;
}

export type RegressionChange = "new_failure" | "resolved_failure" | "unchanged";

export interface SideResult {
  routing_configuration_id: string;
  route_computation_id: string | null;
  outcome: ValidationOutcome;
  reason_code: string;
  explanation: string;
  passed: boolean;
  modelled_stop: Coordinate | null;
}

export interface Comparison {
  regression_test_id: string;
  test_name: string;
  destination_name: string;
  expected_outcome: ValidationOutcome;
  change: RegressionChange;
  baseline: SideResult;
  candidate: SideResult;
}

// --- analytics ---

export interface ArrivalCounts {
  completed_trips: number;
  successful: number;
  acceptable_alternate: number;
  failed: number;
  unknown: number;
  not_validated: number;
  confirmed_arrivals: number;
  judged_trips: number;
  failure_rate: number | null;
}

export interface VersionArrivals extends ArrivalCounts {
  software_version: string;
}

export interface Overview {
  period_from: string | null;
  period_to: string | null;
  is_simulated: boolean | null;
  engine_version: string;
  thresholds_hash: string;
  failure_rate_definition: string;
  arrivals: ArrivalCounts;
  incidents: {
    total: number;
    open: number;
    resolved: number;
    by_status: Record<IncidentStatus, number>;
  };
  by_software_version: VersionArrivals[];
}
