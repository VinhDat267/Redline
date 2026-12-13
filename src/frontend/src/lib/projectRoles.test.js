import { describe, expect, test } from "vitest";

import {
  canEditProjectContent,
  canManageProjectMembers,
  canReviewProject,
  normalizeProjectRole,
  projectRoleRank
} from "./projectRoles";

describe("projectRoles", () => {
  test.each([
    ["viewer", false, false, false],
    ["reviewer", true, false, false],
    ["editor", true, true, false],
    ["admin", true, true, true],
    ["owner", true, true, true]
  ])("%s: review=%s edit=%s manage=%s", (role, review, edit, manage) => {
    expect(canReviewProject(role)).toBe(review);
    expect(canEditProjectContent(role)).toBe(edit);
    expect(canManageProjectMembers(role)).toBe(manage);
  });

  test("normalizes case and whitespace", () => {
    expect(normalizeProjectRole("  Editor ")).toBe("editor");
    expect(canEditProjectContent(" EDITOR")).toBe(true);
  });

  test("treats unknown or missing roles as viewer", () => {
    expect(projectRoleRank("member")).toBe(projectRoleRank("viewer"));
    expect(projectRoleRank(null)).toBe(projectRoleRank("viewer"));
    expect(canReviewProject(undefined)).toBe(false);
  });
});
