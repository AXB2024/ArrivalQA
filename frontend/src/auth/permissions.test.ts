import { expect, test } from "vitest";

import type { UserRole } from "../types/common";
import { can, homePath } from "./permissions";

const roles: UserRole[] = ["vehicle_owner", "navigation_engineer", "qa_engineer", "engineering_manager"];
const allowed = (permission: Parameters<typeof can>[1]) => roles.filter((role) => can(role, permission));

test("roles match the backend's rules", () => {
  expect(allowed("report_incidents")).toEqual(["vehicle_owner"]);
  expect(allowed("view_fleet")).toEqual(["navigation_engineer", "qa_engineer", "engineering_manager"]);
  expect(allowed("manage_incidents")).toEqual(["navigation_engineer", "qa_engineer"]);
  expect(allowed("run_regressions")).toEqual(["qa_engineer"]);
});

test("everyone lands on a page they may see", () => {
  expect(homePath("vehicle_owner")).toBe("/incidents");
  expect(homePath("engineering_manager")).toBe("/overview");
});
