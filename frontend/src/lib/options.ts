import type {
  FailureCategory,
  IncidentSource,
  IncidentStatus,
  SimulationLabel,
  TripStatus,
  ValidationOutcome,
  VehicleModel,
} from "../types/common";
import { label } from "./format";

const toOptions = <T extends string>(values: readonly T[]) => values.map((value) => ({ value, label: label(value) }));

const categories: FailureCategory[] = [
  "incorrect_address",
  "incorrect_entrance",
  "incorrect_driveway",
  "incorrect_parking_location",
  "incorrect_side_of_road",
];
export const incidentStatuses: IncidentStatus[] = [
  "reported",
  "under_investigation",
  "confirmed",
  "pending_validation",
  "resolved",
];
const sources: IncidentSource[] = ["owner_report", "auto_detected"];
const tripStatuses: TripStatus[] = ["completed", "in_progress", "cancelled", "aborted"];
const simulationLabels: SimulationLabel[] = [
  "success",
  "alternate_arrival",
  "incorrect_arrival",
  "recurring_failure",
  "regression",
  "insufficient_data",
];
const models: VehicleModel[] = ["model_3", "model_y", "model_s", "model_x", "cybertruck"];
const expectedOutcomes: ValidationOutcome[] = ["success", "acceptable_alternate", "incorrect"];

export const categoryOptions = toOptions(categories);
export const statusOptions = toOptions(incidentStatuses);
export const sourceOptions = toOptions(sources);
export const tripStatusOptions = toOptions(tripStatuses);
export const simulationLabelOptions = toOptions(simulationLabels);
export const modelOptions = toOptions(models);
export const expectedOutcomeOptions = toOptions(expectedOutcomes);
