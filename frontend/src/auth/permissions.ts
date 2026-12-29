// What each role is shown. The backend enforces the same rules; this only avoids offering
// actions that would be refused.
import type { UserRole } from "../types/common";

export type Permission =
  | "view_fleet" // overview, failure map, regression results, engineer names
  | "manage_incidents" // status, assignee, clustering runs, trip replays
  | "run_regressions" // tests and baseline/candidate runs
  | "report_incidents";

const GRANTS: Record<UserRole, readonly Permission[]> = {
  vehicle_owner: ["report_incidents"],
  navigation_engineer: ["view_fleet", "manage_incidents"],
  qa_engineer: ["view_fleet", "manage_incidents", "run_regressions"],
  engineering_manager: ["view_fleet"],
};

export function can(role: UserRole, permission: Permission): boolean {
  return GRANTS[role].includes(permission);
}

export function homePath(role: UserRole): string {
  return can(role, "view_fleet") ? "/overview" : "/incidents";
}
