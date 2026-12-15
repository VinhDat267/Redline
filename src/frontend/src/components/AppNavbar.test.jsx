import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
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
  const nav = screen.getByRole("navigation", { name: "Main" });
  return NAV_TAB_LABELS.filter((label) => {
    const link = Array.from(nav.querySelectorAll("a")).find(
      (anchor) => anchor.textContent?.trim() === label
    );
    return link?.getAttribute("aria-current") === "page";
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
    vi.useRealTimers();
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

  test("hides project-scoped links when no project is active", () => {
    window.localStorage.removeItem(ACTIVE_PROJECT_STORAGE_KEY);
    renderNavbar("/dashboard");

    const nav = screen.getByRole("navigation", { name: "Main" });
    const labels = Array.from(nav.querySelectorAll("a")).map((anchor) => anchor.textContent?.trim());
    expect(labels).toEqual(["Projects"]);
  });

  test("opens the menu sheet with every link and closes it on Escape", () => {
    renderNavbar("/compare-runs/abc123");

    const toggle = screen.getByRole("button", { name: "Open menu" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(toggle);

    const sheet = document.getElementById("app-menu-sheet");
    expect(sheet).not.toBeNull();
    expect(screen.getByRole("button", { name: "Close menu" })).toHaveAttribute("aria-expanded", "true");
    const sheetLinks = within(sheet).getAllByRole("link").map((link) => link.textContent?.trim());
    expect(sheetLinks).toEqual(NAV_TAB_LABELS);
    expect(within(sheet).getByRole("link", { name: "Compare" })).toHaveAttribute("aria-current", "page");

    fireEvent.keyDown(document, { key: "Escape" });
    expect(document.getElementById("app-menu-sheet")).toBeNull();
  });

  test("pauses notification polling while document is hidden and resumes on visibilitychange", async () => {
    vi.useFakeTimers();
    const originalHidden = Object.getOwnPropertyDescriptor(document, "hidden");
    const setDocumentHidden = (hidden) => {
      Object.defineProperty(document, "hidden", {
        configurable: true,
        get: () => hidden
      });
    };
    setDocumentHidden(false);

    try {
      renderNavbar("/dashboard");

      await act(async () => {
        await Promise.resolve();
        await Promise.resolve();
      });

      const countNotifCalls = () =>
        fetch.mock.calls.filter(([url]) => String(url).includes("/api/v1/notifications")).length;

      const initialCalls = countNotifCalls();
      expect(initialCalls).toBeGreaterThanOrEqual(1);

      await act(async () => {
        vi.advanceTimersByTime(10_000);
        await Promise.resolve();
        await Promise.resolve();
      });
      expect(countNotifCalls()).toBe(initialCalls + 1);

      // Hide tab -> polling pauses
      setDocumentHidden(true);
      act(() => {
        document.dispatchEvent(new Event("visibilitychange"));
      });

      await act(async () => {
        vi.advanceTimersByTime(30_000);
        await Promise.resolve();
        await Promise.resolve();
      });
      expect(countNotifCalls()).toBe(initialCalls + 1);

      // Show tab -> refreshes and resumes 10s interval
      setDocumentHidden(false);
      await act(async () => {
        document.dispatchEvent(new Event("visibilitychange"));
        await Promise.resolve();
        await Promise.resolve();
      });
      expect(countNotifCalls()).toBe(initialCalls + 2);

      await act(async () => {
        vi.advanceTimersByTime(10_000);
        await Promise.resolve();
        await Promise.resolve();
      });
      expect(countNotifCalls()).toBe(initialCalls + 3);
    } finally {
      if (originalHidden) {
        Object.defineProperty(document, "hidden", originalHidden);
      } else {
        delete document.hidden;
      }
    }
  });

  test("NotificationBell queries unread_only=true and preserves loaded pages across polling refreshes", async () => {
    vi.useRealTimers();
    const { fireEvent, waitFor } = await import("@testing-library/react");

    fetch.mockImplementation((input) => {
      const url = String(input);
      if (url.includes("/api/v1/notifications")) {
        if (url.includes("offset=1")) {
          return Promise.resolve({
            ok: true,
            status: 200,
            json: async () => ({
              data: {
                items: [{ id: 2, title: "Second unread", body: "Older", is_read: false, notification_type: "document_uploaded" }],
                unread_count: 2
              },
              meta: { total: 2, limit: 50, offset: 1, has_more: false }
            })
          });
        }
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => ({
            data: {
              items: [{ id: 1, title: "First unread", body: "Newest", is_read: false, notification_type: "document_uploaded" }],
              unread_count: 2
            },
            meta: { total: 2, limit: 50, offset: 0, has_more: true }
          })
        });
      }
      return Promise.resolve({ ok: true, status: 200, json: async () => ({ data: [] }) });
    });

    renderNavbar("/dashboard");

    await waitFor(() => {
      const notifCalls = fetch.mock.calls.map(([u]) => String(u)).filter((u) => u.includes("/api/v1/notifications"));
      expect(notifCalls.length).toBeGreaterThan(0);
      expect(notifCalls[0]).toContain("unread_only=true");
    });

    fireEvent.click(screen.getByRole("button", { name: /notifications/i }));
    expect(await screen.findByText("First unread")).toBeInTheDocument();
    // Badge reflects server total unread_count (2) even before page 2 is loaded
    expect(screen.getByRole("button", { name: /notifications — 2 unread/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /load more/i }));
    expect(await screen.findByText("Second unread")).toBeInTheDocument();

    // Simulate visibilitychange hide -> show refresh (page-1 poll) and verify loaded page-2 item is preserved
    const originalHidden = Object.getOwnPropertyDescriptor(document, "hidden");
    const setHidden = (val) => {
      Object.defineProperty(document, "hidden", { configurable: true, get: () => val });
    };
    try {
      setHidden(true);
      act(() => {
        document.dispatchEvent(new Event("visibilitychange"));
      });
      setHidden(false);
      act(() => {
        document.dispatchEvent(new Event("visibilitychange"));
      });
      await waitFor(() => {
        const page1Calls = fetch.mock.calls
          .map(([u]) => String(u))
          .filter((u) => u.includes("/api/v1/notifications") && u.includes("offset=0"));
        expect(page1Calls.length).toBeGreaterThanOrEqual(2);
      });
      expect(screen.getByText("First unread")).toBeInTheDocument();
      expect(screen.getByText("Second unread")).toBeInTheDocument();
    } finally {
      if (originalHidden) {
        Object.defineProperty(document, "hidden", originalHidden);
      } else {
        delete document.hidden;
      }
    }
  });
});
