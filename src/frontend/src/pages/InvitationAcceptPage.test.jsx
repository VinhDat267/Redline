import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useParams } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { AuthProvider } from "../auth/AuthContext";
import { encodeId } from "../lib/idCodec";
import { InvitationAcceptPage } from "./InvitationAcceptPage";

const session = {
  csrf_token: "csrf-123",
  user: {
    id: 7,
    email: "colleague@example.com",
    display_name: "Colleague",
    is_active: true
  }
};

function jsonResponse(payload, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => payload
  };
}

function ProjectRouteProbe() {
  const { projectId } = useParams();
  return <p>Project route {projectId}</p>;
}

function renderInvitationPage(path) {
  return render(
    <AuthProvider initialSession={session}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route element={<InvitationAcceptPage />} path="/invitations/:invitationId" />
          <Route element={<ProjectRouteProbe />} path="/projects/:projectId" />
          <Route element={<p>Dashboard route</p>} path="/dashboard" />
        </Routes>
      </MemoryRouter>
    </AuthProvider>
  );
}

function findInvitationRequest(action) {
  return fetch.mock.calls.find(([url]) => String(url).endsWith(`/api/v1/auth/project-invitations/41/${action}`));
}

describe("InvitationAcceptPage", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn());
    window.sessionStorage.clear();
    window.localStorage.clear();
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  test("accepts with the token from the link fragment and opens the project", async () => {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/project-invitations/41/accept") && init.method === "POST") {
        return Promise.resolve(
          jsonResponse({ data: { member: { id: 5, project_id: 12, user_id: 7, role: "reviewer" }, pending_project_invitations: [] } })
        );
      }
      return Promise.resolve(jsonResponse({ data: [] }));
    });

    renderInvitationPage(`/invitations/${encodeId(41)}#token=secret-token`);

    expect(screen.getByText(/colleague@example.com/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /accept invitation/i }));

    expect(await screen.findByText(`Project route ${encodeId(12)}`)).toBeInTheDocument();
    const [, init] = findInvitationRequest("accept");
    expect(JSON.parse(init.body)).toEqual({ invite_token: "secret-token" });
  });

  test("explains a rejected link instead of failing silently", async () => {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/project-invitations/41/accept") && init.method === "POST") {
        return Promise.resolve(jsonResponse({ detail: "Project invitation not found" }, 404));
      }
      return Promise.resolve(jsonResponse({ data: [] }));
    });

    renderInvitationPage(`/invitations/${encodeId(41)}#token=stale-token`);
    fireEvent.click(screen.getByRole("button", { name: /accept invitation/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/ask a project admin for a new invite link/i);
    expect(screen.getByRole("button", { name: /accept invitation/i })).not.toBeDisabled();
  });

  test("shows friendly expiry message when invitation returns 410 Gone", async () => {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/project-invitations/41/accept") && init.method === "POST") {
        return Promise.resolve(jsonResponse({ detail: "Invitation has expired" }, 410));
      }
      return Promise.resolve(jsonResponse({ data: [] }));
    });

    renderInvitationPage(`/invitations/${encodeId(41)}#token=expired-token`);
    fireEvent.click(screen.getByRole("button", { name: /accept invitation/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This invitation has expired. Ask a project admin to send a new invite link."
    );
  });

  test("declines with the token and confirms the result", async () => {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/project-invitations/41/decline") && init.method === "POST") {
        return Promise.resolve(jsonResponse({ data: { pending_project_invitations: [] } }));
      }
      return Promise.resolve(jsonResponse({ data: [] }));
    });

    renderInvitationPage(`/invitations/${encodeId(41)}#token=secret-token`);
    fireEvent.click(screen.getByRole("button", { name: /decline/i }));

    expect(await screen.findByText(/you declined this invitation/i)).toBeInTheDocument();
    const [, init] = findInvitationRequest("decline");
    expect(JSON.parse(init.body)).toEqual({ invite_token: "secret-token" });
  });

  test("rejects a malformed invitation id without calling the API", () => {
    fetch.mockImplementation(() => Promise.resolve(jsonResponse({ data: [] })));

    renderInvitationPage("/invitations/not-a-valid-id#token=secret-token");

    expect(screen.getByRole("alert")).toHaveTextContent(/this invite link is not valid/i);
    expect(screen.queryByRole("button", { name: /accept invitation/i })).not.toBeInTheDocument();
    expect(findInvitationRequest("accept")).toBeUndefined();
  });

  test("without a token it sends no body and tells verified users it can still work", async () => {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/project-invitations/41/accept") && init.method === "POST") {
        return Promise.resolve(
          jsonResponse({ data: { member: { id: 5, project_id: 12, user_id: 7, role: "reviewer" }, pending_project_invitations: [] } })
        );
      }
      return Promise.resolve(jsonResponse({ data: [] }));
    });

    renderInvitationPage(`/invitations/${encodeId(41)}`);

    expect(screen.getByText(/this link has no invite code/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /accept invitation/i }));

    expect(await screen.findByText(`Project route ${encodeId(12)}`)).toBeInTheDocument();
    const [, init] = findInvitationRequest("accept");
    expect(init.body).toBeUndefined();
  });
});
