import type { IncidentStatus, ResolutionReason } from "../types/common";

// Same moves as ALLOWED_TRANSITIONS in backend/app/modules/incidents/service.py, which has
// the final say.
const NEXT_STATUSES: Record<IncidentStatus, readonly IncidentStatus[]> = {
  reported: ["under_investigation", "resolved"],
  under_investigation: ["confirmed", "resolved"],
  confirmed: ["pending_validation", "under_investigation", "resolved"],
  pending_validation: ["resolved", "under_investigation"],
  resolved: ["under_investigation"],
};

export function nextStatuses(status: IncidentStatus): readonly IncidentStatus[] {
  return NEXT_STATUSES[status];
}

/** "Fixed" means a fix was checked, so it is only offered from pending validation. */
export function resolutionReasons(from: IncidentStatus): ResolutionReason[] {
  const reasons: ResolutionReason[] = ["not_reproducible", "duplicate", "expected_behavior"];
  return from === "pending_validation" ? ["fixed", ...reasons] : reasons;
}
