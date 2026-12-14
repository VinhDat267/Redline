import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { AuthProvider, useAuth } from "../auth/AuthContext";
import { ActiveProjectProvider, useActiveProject } from "../context/ActiveProjectContext";
import { useProjectRole } from "./useProjectRole";

function jsonResponse(payload, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => payload
  };
}

const session = {
  token: "token-123",
  user: {
    id: 1,
    email: "reviewer@example.com",
    display_name: "Redline Tester",
    is_active: true
  }
};

function RoleProbe({ projectId }) {
  const role = useProjectRole(projectId);
  return <span data-testid="project-role">{role ?? "null"}</span>;
}

function ActiveProjectRoleHarness({ initialProjectId = 1 }) {
  const [projectId, setProjectId] = useState(initialProjectId);
  const { activeProject, setActiveProject } = useActiveProject();
  const role = useProjectRole(projectId);

  return (
    <div>
      <span data-testid="project-role">{role ?? "null"}</span>
      <span data-testid="active-role">{activeProject?.current_user_role ?? "none"}</span>
      <button
        type="button"
        onClick={() => setActiveProject({ id: 1, name: "Alpha", current_user_role: "viewer" })}
      >
        Seed Active Viewer
      </button>
      <button type="button" onClick={() => setProjectId(2)}>
        Switch to Project 2
      </button>
    </div>
  );
}

describe("useProjectRole", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn());
    window.localStorage.clear();
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  test("returns null and makes no project API calls when projectId is missing or invalid", () => {
    fetch.mockImplementation((input) => {
      if (String(input).includes("/api/v1/auth/my-invitations")) {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      return Promise.reject(new Error(`Unexpected fetch: ${input}`));
    });

    render(
      <AuthProvider initialSession={session}>
        <RoleProbe projectId={null} />
      </AuthProvider>
    );

    expect(screen.getByTestId("project-role")).toHaveTextContent("null");
    const projectCalls = fetch.mock.calls.filter(([url]) => String(url).includes("/api/v1/projects/"));
    expect(projectCalls).toEqual([]);
  });

  test("uses activeProject.current_user_role directly when matching projectId is active", () => {
    fetch.mockImplementation((input) => {
      if (String(input).includes("/api/v1/auth/my-invitations")) {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      return Promise.reject(new Error(`Unexpected fetch: ${input}`));
    });

    function PreloadedViewer() {
      const { activeProject, setActiveProject } = useActiveProject();
      const [ready, setReady] = useState(false);
      return (
        <div>
          <button
            type="button"
            onClick={() => {
              setActiveProject({ id: 1, name: "Alpha", current_user_role: "editor" });
              setReady(true);
            }}
          >
            Activate
          </button>
          {ready && <RoleProbe projectId={activeProject?.id} />}
        </div>
      );
    }

    render(
      <AuthProvider initialSession={session}>
        <ActiveProjectProvider>
          <PreloadedViewer />
        </ActiveProjectProvider>
      </AuthProvider>
    );

    fireEvent.click(screen.getByRole("button", { name: /activate/i }));
    expect(screen.getByTestId("project-role")).toHaveTextContent("editor");
    const projectCalls = fetch.mock.calls.filter(([url]) => String(url).includes("/api/v1/projects/"));
    expect(projectCalls).toEqual([]);
  });

  test("fetches getProject when role is not in ActiveProjectContext and caches it in memory", async () => {
    fetch.mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/api/v1/projects/1")) {
        return Promise.resolve(
          jsonResponse({ data: { id: 1, name: "Alpha", current_user_role: "reviewer" } })
        );
      }
      if (url.endsWith("/api/v1/projects/2")) {
        return Promise.resolve(
          jsonResponse({ data: { id: 2, name: "Beta", current_user_role: "viewer" } })
        );
      }
      return Promise.reject(new Error(`Unhandled request: ${url}`));
    });

    render(
      <AuthProvider initialSession={session}>
        <ActiveProjectProvider>
          <ActiveProjectRoleHarness initialProjectId={1} />
        </ActiveProjectProvider>
      </AuthProvider>
    );

    // Initially null while loading
    expect(screen.getByTestId("project-role")).toHaveTextContent("null");

    await waitFor(() => {
      expect(screen.getByTestId("project-role")).toHaveTextContent("reviewer");
    });
    expect(screen.getByTestId("active-role")).toHaveTextContent("reviewer");

    // Switching projectId fetches the new project's role instead of leaking Project 1's role
    fireEvent.click(screen.getByRole("button", { name: /switch to project 2/i }));
    await waitFor(() => {
      expect(screen.getByTestId("project-role")).toHaveTextContent("viewer");
    });
  });

  test("returns null silently when getProject fails with a non-401 error", async () => {
    fetch.mockImplementation(() => Promise.resolve(jsonResponse({ detail: "Server error" }, 500)));

    render(
      <AuthProvider initialSession={session}>
        <RoleProbe projectId={9} />
      </AuthProvider>
    );

    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining("/api/v1/projects/9"),
        expect.anything()
      );
    });
    expect(screen.getByTestId("project-role")).toHaveTextContent("null");
  });

  test("clears cached fetched role immediately when auth session logs out without unmounting", async () => {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      if (url.endsWith("/api/v1/projects/1")) {
        return Promise.resolve(
          jsonResponse({ data: { id: 1, name: "Alpha", current_user_role: "editor" } })
        );
      }
      if (url.endsWith("/api/v1/auth/logout") && init.method === "POST") {
        return Promise.resolve(jsonResponse({ data: { ok: true } }));
      }
      if (url.includes("/api/v1/auth/my-invitations")) {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      return Promise.reject(new Error(`Unhandled request: ${url}`));
    });

    function LogoutHarness() {
      const { logout } = useAuth();
      const role = useProjectRole(1);
      return (
        <div>
          <span data-testid="project-role">{role ?? "null"}</span>
          <button type="button" onClick={() => void logout()}>
            Sign Out
          </button>
        </div>
      );
    }

    render(
      <AuthProvider initialSession={session}>
        <LogoutHarness />
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByTestId("project-role")).toHaveTextContent("editor");
    });

    fireEvent.click(screen.getByRole("button", { name: /sign out/i }));

    await waitFor(() => {
      expect(screen.getByTestId("project-role")).toHaveTextContent("null");
    });
  });
});
