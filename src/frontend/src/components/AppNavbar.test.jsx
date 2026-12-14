import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { AuthProvider } from "../auth/AuthContext";
import { ACTIVE_PROJECT_STORAGE_KEY, ActiveProjectProvider } from "../context/ActiveProjectContext";
import { AppNavbar } from "./AppNavbar";

const session = {
  token: "token-123",
  user: {
    id: 1,
    email: "reviewer@example.com",
    display_name: "Redline Tester",
    is_active: true
  },
  pending_project_invitations: []
};

const NAV_TAB_LABELS = ["Projects", "Contracts", "Parser", "Compare", "Review", "Q&A", "Analytics"];

function renderNavbar(path) {
  return render(
    <AuthProvider initialSession={session}>
      <ActiveProjectProvider>
        <MemoryRouter initialEntries={[path]}>
          <AppNavbar />
        </MemoryRouter>
      </ActiveProjectProvider>
    </AuthProvider>
  );
}

function getActiveNavLabels() {
  const nav = screen.getByRole("navigation");
  return NAV_TAB_LABELS.filter((label) => {
    const link = Array.from(nav.querySelectorAll("a")).find(
      (anchor) => anchor.textContent?.trim() === label
    );
    return link?.style.background === "rgb(245, 245, 245)";
  });
}

describe("AppNavbar active tab highlighting", () => {
  beforeEach(() => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() =>
        Promise.resolve({
          ok: true,
          status: 200,
          json: async () => ({ data: { items: [], unread_count: 0 } })
        })
      )
    );
    window.localStorage.clear();
    window.localStorage.setItem(
      ACTIVE_PROJECT_STORAGE_KEY,
      JSON.stringify({ id: 1, name: "Alpha Workspace" })
    );
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  test.each([
    ["/dashboard", ["Projects"]],
    ["/contracts", ["Contracts"]],
    ["/projects/abc123", ["Contracts"]],
    ["/contracts/abc123", ["Contracts"]],
    ["/documents/abc123", ["Contracts"]],
    ["/parser", ["Parser"]],
    ["/contracts/abc123/parser", ["Parser"]],
    ["/documents/abc123/parser", ["Parser"]],
    ["/compare", ["Compare"]],
    ["/compare-runs/abc123", ["Compare"]],
    ["/compare-runs/abc123/impact", ["Compare"]],
    ["/compare-runs/abc123/summary", ["Compare"]],
    ["/review", ["Review"]],
    ["/compare-runs/abc123/review", ["Review"]],
    ["/contract-q-a", ["Q&A"]],
    ["/contracts/abc123/chat", ["Q&A"]],
    ["/analytics", ["Analytics"]],
    ["/projects/abc123/analytics", ["Analytics"]],
    ["/account", []],
    ["/invitations/abc123", []]
  ])("highlights %j for route %s", (route, expectedTabs) => {
    renderNavbar(route);

    expect(getActiveNavLabels()).toEqual(expectedTabs);
  });

  test.each([
    ["/documents/10", "Parser"],
    ["/projects/impact", "Compare"],
    ["/projects/summary", "Compare"],
    ["/projects/analytics", "Analytics"],
    ["/contracts/review", "Review"],
    ["/contracts/chat", "Q&A"],
    ["/contracts/parser", "Parser"],
    ["/compare-runs/review", "Review"]
  ])("does not mistakenly highlight %s tab on %s", (route, forbiddenTab) => {
    renderNavbar(route);

    const active = getActiveNavLabels();
    expect(active).not.toContain(forbiddenTab);
    expect(active.length).toBeLessThanOrEqual(1);
  });
});
