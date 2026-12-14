import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { AuthProvider } from "../auth/AuthContext";
import { ACTIVE_PROJECT_STORAGE_KEY, ActiveProjectProvider } from "../context/ActiveProjectContext";
import { WorkspaceGatewayPage } from "./WorkspaceGatewayPage";

function jsonResponse(payload, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => payload
  };
}

function createDeferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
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

function LocationProbe() {
  const location = useLocation();
  const navigate = useNavigate();
  return (
    <div>
      <span data-testid="location-probe">{location.pathname + location.search}</span>
      <button type="button" onClick={() => navigate("/dashboard")}>
        Leave Gateway
      </button>
    </div>
  );
}

describe("WorkspaceGatewayPage", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn());
    window.localStorage.clear();
    window.localStorage.setItem(
      ACTIVE_PROJECT_STORAGE_KEY,
      JSON.stringify({ id: 1, name: "Alpha Project" })
    );
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  test("does not navigate when unmounted before listProjectContracts resolves", async () => {
    const deferredContracts = createDeferred();

    fetch.mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/api/v1/projects/1/contracts")) {
        return deferredContracts.promise;
      }
      if (url.endsWith("/api/v1/auth/my-invitations")) {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      return Promise.reject(new Error(`Unhandled request: ${url}`));
    });

    render(
      <AuthProvider initialSession={session}>
        <ActiveProjectProvider>
          <MemoryRouter initialEntries={["/contract-q-a"]}>
            <LocationProbe />
            <Routes>
              <Route path="/contract-q-a" element={<WorkspaceGatewayPage section="qa" />} />
              <Route path="/dashboard" element={<p>Dashboard Route</p>} />
              <Route path="/contracts/:contractId/chat" element={<p>Contract Chat Route</p>} />
            </Routes>
          </MemoryRouter>
        </ActiveProjectProvider>
      </AuthProvider>
    );

    expect(await screen.findByText(/opening contract q&a workspace/i)).toBeInTheDocument();

    // Unmount WorkspaceGatewayPage by navigating away while fetch is in flight
    fireEvent.click(screen.getByRole("button", { name: /leave gateway/i }));
    expect(await screen.findByText("Dashboard Route")).toBeInTheDocument();
    expect(screen.getByTestId("location-probe")).toHaveTextContent("/dashboard");

    // Resolve the in-flight contracts request after unmount
    await act(async () => {
      deferredContracts.resolve(
        jsonResponse({
          data: [{ id: 10, project_id: 1, title: "Vendor MSA", contract_type: "MSA" }]
        })
      );
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(screen.getByTestId("location-probe")).toHaveTextContent("/dashboard");
    expect(screen.queryByText("Contract Chat Route")).not.toBeInTheDocument();
  });

  test("does not navigate when unmounted before listContractDrafts resolves", async () => {
    const deferredDrafts = createDeferred();

    fetch.mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/api/v1/projects/1/contracts")) {
        return Promise.resolve(
          jsonResponse({
            data: [{ id: 10, project_id: 1, title: "Vendor MSA", contract_type: "MSA" }]
          })
        );
      }
      if (url.endsWith("/api/v1/contracts/10/drafts")) {
        return deferredDrafts.promise;
      }
      if (url.endsWith("/api/v1/auth/my-invitations")) {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      return Promise.reject(new Error(`Unhandled request: ${url}`));
    });

    render(
      <AuthProvider initialSession={session}>
        <ActiveProjectProvider>
          <MemoryRouter initialEntries={["/parser"]}>
            <LocationProbe />
            <Routes>
              <Route path="/parser" element={<WorkspaceGatewayPage section="parser" />} />
              <Route path="/dashboard" element={<p>Dashboard Route</p>} />
              <Route path="/contracts/:contractId/parser" element={<p>Parser Route</p>} />
            </Routes>
          </MemoryRouter>
        </ActiveProjectProvider>
      </AuthProvider>
    );

    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining("/api/v1/contracts/10/drafts"),
        expect.anything()
      );
    });

    fireEvent.click(screen.getByRole("button", { name: /leave gateway/i }));
    expect(await screen.findByText("Dashboard Route")).toBeInTheDocument();

    await act(async () => {
      deferredDrafts.resolve(
        jsonResponse({
          data: [{ id: 501, contract_id: 10, draft_label: "v1" }]
        })
      );
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(screen.getByTestId("location-probe")).toHaveTextContent("/dashboard");
    expect(screen.queryByText("Parser Route")).not.toBeInTheDocument();
  });

  test("displays resolveError with a Retry button and recovers when retried", async () => {
    let attempts = 0;

    fetch.mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/api/v1/projects/1/contracts")) {
        attempts += 1;
        if (attempts === 1) {
          return Promise.resolve(jsonResponse({ detail: "Workspace lookup failed" }, 500));
        }
        return Promise.resolve(
          jsonResponse({
            data: [{ id: 10, project_id: 1, title: "Vendor MSA", contract_type: "MSA" }]
          })
        );
      }
      if (url.endsWith("/api/v1/auth/my-invitations")) {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      return Promise.reject(new Error(`Unhandled request: ${url}`));
    });

    render(
      <AuthProvider initialSession={session}>
        <ActiveProjectProvider>
          <MemoryRouter initialEntries={["/contract-q-a"]}>
            <LocationProbe />
            <Routes>
              <Route path="/contract-q-a" element={<WorkspaceGatewayPage section="qa" />} />
              <Route path="/contracts/:contractId/chat" element={<p>Contract Chat Route</p>} />
            </Routes>
          </MemoryRouter>
        </ActiveProjectProvider>
      </AuthProvider>
    );

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/workspace lookup failed/i);

    fireEvent.click(screen.getByRole("button", { name: /^retry$/i }));

    expect(await screen.findByText("Contract Chat Route")).toBeInTheDocument();
    expect(attempts).toBe(2);
  });

  test("displays empty-state resolveError when active project has no contracts", async () => {
    fetch.mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/api/v1/projects/1/contracts")) {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      if (url.endsWith("/api/v1/auth/my-invitations")) {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      return Promise.reject(new Error(`Unhandled request: ${url}`));
    });

    render(
      <AuthProvider initialSession={session}>
        <ActiveProjectProvider>
          <MemoryRouter initialEntries={["/parser"]}>
            <Routes>
              <Route path="/parser" element={<WorkspaceGatewayPage section="parser" />} />
            </Routes>
          </MemoryRouter>
        </ActiveProjectProvider>
      </AuthProvider>
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      /no contracts found in this project\. add a contract first\./i
    );
    expect(screen.getByRole("button", { name: /^retry$/i })).toBeInTheDocument();
  });
});
