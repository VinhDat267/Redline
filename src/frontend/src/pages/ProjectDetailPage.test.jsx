import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { AuthProvider, useAuth } from "../auth/AuthContext";
import { ACTIVE_PROJECT_STORAGE_KEY, ActiveProjectProvider, useActiveProject } from "../context/ActiveProjectContext";
import { ProjectDetailPage } from "./ProjectDetailPage";

class SpyEventSource {
  static instances = [];

  constructor(url, options) {
    this.url = url;
    this.options = options;
    this.listeners = {};
    this.onerror = null;
    this.close = vi.fn();
    SpyEventSource.instances.push(this);
  }

  addEventListener(type, listener) {
    if (!this.listeners[type]) {
      this.listeners[type] = [];
    }
    this.listeners[type].push(listener);
  }

  removeEventListener(type, listener) {
    if (this.listeners[type]) {
      this.listeners[type] = this.listeners[type].filter((item) => item !== listener);
    }
  }

  emitProjectUpdate(payload) {
    const list = [...(this.listeners.project_update || [])];
    for (const listener of list) {
      listener({ type: "project_update", data: JSON.stringify(payload) });
    }
  }
}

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

function buildProjectPayload(overrides = {}) {
  return {
    data: {
      id: 1,
      name: "Starter Workspace",
      description: "Project workspace",
      created_at: "2026-03-26T08:00:00Z",
      updated_at: "2026-03-26T08:00:00Z",
      ...overrides
    }
  };
}

function buildDocument(document) {
  return {
    created_at: "2026-03-26T08:00:00Z",
    updated_at: "2026-03-26T08:00:00Z",
    ...document
  };
}

function buildRequirement(requirement) {
  return {
    created_at: "2026-03-26T08:00:00Z",
    updated_at: "2026-03-26T08:00:00Z",
    description: null,
    source_section: null,
    source_block_key: null,
    status: "draft",
    ...requirement
  };
}

function buildTestCase(testCase) {
  return {
    created_at: "2026-03-26T08:00:00Z",
    updated_at: "2026-03-26T08:00:00Z",
    description: null,
    priority: "medium",
    status: "draft",
    ...testCase
  };
}

function buildInvitation(invitation) {
  return {
    created_at: "2026-03-26T08:00:00Z",
    updated_at: "2026-03-26T08:00:00Z",
    accepted_at: null,
    invited_by_user_id: 1,
    invited_by_display_name: "Redline Tester",
    project_name: "Starter Workspace",
    status: "pending",
    ...invitation
  };
}

function renderProjectDetail(path = "/projects/1") {
  return render(
    <AuthProvider initialSession={session}>
      <ActiveProjectProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route element={<ProjectDetailPage />} path="/projects/:projectId" />
            <Route element={<p>Contract Route</p>} path="/contracts/:contractId" />
          </Routes>
        </MemoryRouter>
      </ActiveProjectProvider>
    </AuthProvider>
  );
}

describe("ProjectDetailPage", () => {
  let originalEventSource;

  beforeEach(() => {
    originalEventSource = globalThis.EventSource;
    SpyEventSource.instances = [];
    vi.stubGlobal("fetch", vi.fn());
    window.localStorage.clear();
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    globalThis.EventSource = originalEventSource;
  });

  test("creates a document from the project workspace and refreshes the inventory", async () => {
    let documents = [
      buildDocument({
        id: 10,
        project_id: 1,
        title: "Software Requirements Specification",
        document_type: "SRS",
        description: "Primary review document"
      })
    ];

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/projects/1") && method === "GET") {
        return Promise.resolve(jsonResponse(buildProjectPayload()));
      }

      if (url.endsWith("/api/v1/projects/1/contracts") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: documents }));
      }

      if (url.endsWith("/api/v1/projects/1/members") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/projects/1/invitations") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/projects/1/requirements") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/projects/1/test-cases") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/projects/1/contracts") && method === "POST") {
        const body = JSON.parse(init.body);
        const createdDocument = buildDocument({
          id: 11,
          project_id: 1,
          title: body.title,
          document_type: body.document_type,
          description: body.description,
          updated_at: "2026-03-26T09:00:00Z"
        });
        documents = [...documents, createdDocument];
        return Promise.resolve(jsonResponse({ data: createdDocument }, 201));
      }

      if (url.endsWith("/activity-logs")) {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderProjectDetail();

    expect(await screen.findByRole("heading", { name: /project workspace/i })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /contract inventory/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /new contract/i }));
    fireEvent.change(screen.getByLabelText(/contract title/i), {
      target: { value: "Architecture Spec" }
    });
    fireEvent.change(screen.getByLabelText(/contract type/i), {
      target: { value: "SPEC" }
    });
    fireEvent.change(screen.getByLabelText(/^description$/i), {
      target: { value: "Created inside project workspace" }
    });
    fireEvent.click(screen.getByRole("button", { name: /create contract/i }));

    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining("/api/v1/projects/1/contracts"),
        expect.objectContaining({
          method: "POST"
        })
      );
    });

    expect(await screen.findByRole("link", { name: "Architecture Spec" })).toBeInTheDocument();
    expect(screen.getAllByText("Created inside project workspace").length).toBeGreaterThan(0);
  });

  test("updates a document from the project workspace and refreshes the inventory", async () => {
    let documents = [
      buildDocument({
        id: 10,
        project_id: 1,
        title: "Software Requirements Specification",
        document_type: "SRS",
        description: "Primary review document"
      })
    ];

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/projects/1") && method === "GET") {
        return Promise.resolve(jsonResponse(buildProjectPayload()));
      }

      if (url.endsWith("/api/v1/projects/1/contracts") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: documents }));
      }

      if (url.endsWith("/api/v1/projects/1/members") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/projects/1/invitations") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/projects/1/requirements") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/projects/1/test-cases") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/contracts/10") && method === "PATCH") {
        const body = JSON.parse(init.body);
        documents = documents.map((document) =>
          document.id === 10
            ? buildDocument({
              ...document,
              ...body,
              updated_at: "2026-03-26T10:00:00Z"
            })
            : document
        );

        return Promise.resolve(jsonResponse({ data: documents[0] }));
      }

      if (url.endsWith("/activity-logs")) {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderProjectDetail();

    expect(await screen.findByRole("heading", { name: /project workspace/i })).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "Software Requirements Specification" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /contract inventory/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /edit/i }));
    fireEvent.change(screen.getByLabelText(/contract title/i), {
      target: { value: "Updated SRS" }
    });
    fireEvent.change(screen.getByLabelText(/^description$/i), {
      target: { value: "Updated from project detail" }
    });
    fireEvent.click(screen.getByRole("button", { name: /save contract/i }));

    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining("/api/v1/contracts/10"),
        expect.objectContaining({
          method: "PATCH"
        })
      );
    });

    expect(await screen.findByRole("link", { name: "Updated SRS" })).toBeInTheDocument();
    expect(screen.getAllByText("Updated from project detail").length).toBeGreaterThan(0);
  });

  test("deletes a document after confirmation and removes it from the project inventory", async () => {
    let documents = [
      buildDocument({
        id: 10,
        project_id: 1,
        title: "Software Requirements Specification",
        document_type: "SRS",
        description: "Primary review document"
      })
    ];

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/projects/1") && method === "GET") {
        return Promise.resolve(jsonResponse(buildProjectPayload()));
      }

      if (url.endsWith("/api/v1/projects/1/contracts") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: documents }));
      }

      if (url.endsWith("/api/v1/projects/1/members") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/projects/1/invitations") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/projects/1/requirements") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/projects/1/test-cases") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/contracts/10") && method === "DELETE") {
        documents = [];
        return Promise.resolve({
          ok: true,
          status: 204,
          json: async () => null
        });
      }

      if (url.endsWith("/activity-logs")) {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderProjectDetail();

    expect(await screen.findByRole("heading", { name: /project workspace/i })).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "Software Requirements Specification" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /^delete$/i }));
    expect(await screen.findByRole("dialog", { name: /delete contract/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /delete contract/i }));

    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining("/api/v1/contracts/10"),
        expect.objectContaining({
          method: "DELETE"
        })
      );
    });

    expect((await screen.findAllByText(/no contracts yet/i)).length).toBeGreaterThan(0);
    expect(screen.queryByText("Software Requirements Specification")).not.toBeInTheDocument();
  });

  test("surfaces active members separately from pending invitations and supports invite revoke", async () => {
    let members = [
      {
        id: 1,
        project_id: 1,
        user_id: 1,
        role: "owner",
        joined_at: "2026-03-26T08:00:00Z",
        user_display_name: "Redline Tester",
        user_email: "reviewer@example.com"
      }
    ];
    let invitations = [];

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/projects/1") && method === "GET") {
        return Promise.resolve(jsonResponse(buildProjectPayload()));
      }

      if (url.endsWith("/api/v1/projects/1/contracts") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/projects/1/members") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: members }));
      }

      if (url.endsWith("/api/v1/projects/1/invitations") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: invitations }));
      }

      if (url.endsWith("/api/v1/projects/1/requirements") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/projects/1/test-cases") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/projects/1/members") && method === "POST") {
        const body = JSON.parse(init.body);
        expect(body.role).toBe("reviewer");
        if (body.user_email === "existing-reviewer@example.com") {
          const createdMember = {
            id: 2,
            project_id: 1,
            user_id: 2,
            role: "reviewer",
            joined_at: "2026-03-26T09:00:00Z",
            user_display_name: "Existing Reviewer",
            user_email: "existing-reviewer@example.com"
          };
          members = [...members, createdMember];
          return Promise.resolve(
            jsonResponse(
              {
                data: {
                  result_type: "member_added",
                  member: createdMember,
                  invitation: null,
                  message: "Project member added."
                }
              },
              201
            )
          );
        }

        const createdInvitation = buildInvitation({
          id: 91,
          project_id: 1,
          email: "future-user@example.com",
          role: "reviewer"
        });
        invitations = [createdInvitation];
        return Promise.resolve(
          jsonResponse(
            {
              data: {
                result_type: "invitation_created",
                member: null,
                invitation: createdInvitation,
                message: "Invitation created for a future account match."
              }
            },
            201
          )
        );
      }

      if (url.endsWith("/api/v1/projects/1/invitations/91") && method === "DELETE") {
        invitations = [];
        return Promise.resolve({
          ok: true,
          status: 204,
          json: async () => null
        });
      }

      if (url.endsWith("/activity-logs")) {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderProjectDetail();

    expect(await screen.findByRole("heading", { name: /project workspace/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: /team/i }));
    expect(await screen.findByRole("heading", { name: /active members/i })).toBeInTheDocument();
    expect(screen.getByText("reviewer@example.com")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /invite.*member/i }));
    fireEvent.change(screen.getByLabelText(/member email/i), {
      target: { value: "existing-reviewer@example.com" }
    });
    fireEvent.click(screen.getByRole("button", { name: /send.*invitation/i }));

    expect(await screen.findByText("existing-reviewer@example.com")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /invite.*member/i }));
    fireEvent.change(screen.getByLabelText(/member email/i), {
      target: { value: "future-user@example.com" }
    });
    fireEvent.click(screen.getByRole("button", { name: /send.*invitation/i }));

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /pending invitations/i })).toBeInTheDocument();
      expect(screen.getByText("future-user@example.com")).toBeInTheDocument();
    });
    expect(screen.getByText(/invitation created for future-user@example.com/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /revoke invitation future-user@example.com/i }));

    await waitFor(() => {
      expect(screen.queryByText("future-user@example.com")).not.toBeInTheDocument();
    });
  });

  test("shows a shareable invite link after inviting and can issue a replacement link", async () => {
    const owner = {
      id: 1,
      project_id: 1,
      user_id: 1,
      role: "owner",
      joined_at: "2026-03-26T08:00:00Z",
      user_display_name: "Redline Tester",
      user_email: "reviewer@example.com"
    };
    let invitations = [];
    const linkRequests = [];

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/projects/1") && method === "GET") {
        return Promise.resolve(jsonResponse(buildProjectPayload()));
      }
      if (url.endsWith("/api/v1/projects/1/members") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [owner] }));
      }
      if (url.endsWith("/api/v1/projects/1/invitations") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: invitations }));
      }
      if (
        (url.endsWith("/api/v1/projects/1/contracts") ||
          url.endsWith("/api/v1/projects/1/requirements") ||
          url.endsWith("/api/v1/projects/1/test-cases") ||
          url.endsWith("/activity-logs")) &&
        method === "GET"
      ) {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      if (url.endsWith("/api/v1/projects/1/members") && method === "POST") {
        const createdInvitation = buildInvitation({ id: 91, project_id: 1, email: "colleague@example.com", role: "reviewer" });
        invitations = [createdInvitation];
        return Promise.resolve(
          jsonResponse(
            {
              data: {
                result_type: "invitation_created",
                member: null,
                invitation: createdInvitation,
                invite_token: "first-token",
                message: "Invitation sent successfully."
              }
            },
            201
          )
        );
      }
      if (url.endsWith("/api/v1/projects/1/invitations/91/link") && method === "POST") {
        const parsedBody = init.body ? JSON.parse(init.body) : null;
        linkRequests.push({ url, body: parsedBody });
        const emailSent = Boolean(parsedBody?.send_email);
        return Promise.resolve(
          jsonResponse({
            data: {
              invitation: invitations[0],
              invite_token: emailSent ? "third-token" : "second-token",
              email_sent: emailSent
            }
          })
        );
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderProjectDetail();

    expect(await screen.findByRole("heading", { name: /project workspace/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: /team/i }));
    expect(await screen.findByRole("heading", { name: /active members/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /invite.*member/i }));
    fireEvent.change(screen.getByLabelText(/member email/i), { target: { value: "colleague@example.com" } });
    fireEvent.click(screen.getByRole("button", { name: /send.*invitation/i }));

    const linkInput = await screen.findByLabelText(/invite link url/i);
    expect(linkInput.value).toMatch(/\/invitations\/[A-Za-z0-9]+#token=first-token$/);
    expect(linkInput.value).not.toContain("?");
    expect(screen.getByText(/share the invite link below/i)).toBeInTheDocument();

    const regenerateButton = await screen.findByRole("button", {
      name: /create new invite link for colleague@example.com/i
    });
    fireEvent.click(regenerateButton);

    await waitFor(() => {
      expect(screen.getByLabelText(/invite link url/i).value).toMatch(/#token=second-token$/);
    });
    expect(linkRequests).toHaveLength(1);
    expect(linkRequests[0].body).toBeNull();
    expect(screen.getByText(/earlier links for this invitation no longer work/i)).toBeInTheDocument();
    // Mail resend button stays hidden when can_send_invite_emails is false/absent.
    expect(
      screen.queryByRole("button", { name: /email the invite again to colleague@example.com/i })
    ).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /dismiss invite link/i }));
    expect(screen.queryByLabelText(/invite link url/i)).not.toBeInTheDocument();
  });

  test("shows Email the invite again button only when user.can_send_invite_emails is true", async () => {
    const invitations = [
      buildInvitation({ id: 91, project_id: 1, email: "colleague@example.com", role: "reviewer" })
    ];
    const linkRequests = [];

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";
      if (url.endsWith("/api/v1/projects/1") && method === "GET") {
        return Promise.resolve(jsonResponse(buildProjectPayload({ current_user_role: "owner" })));
      }
      if (url.endsWith("/api/v1/projects/1/members") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      if (url.endsWith("/api/v1/projects/1/invitations") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: invitations }));
      }
      if (url.endsWith("/api/v1/projects/1/invitations/91/link") && method === "POST") {
        const parsedBody = init.body ? JSON.parse(init.body) : null;
        linkRequests.push(parsedBody);
        return Promise.resolve(
          jsonResponse({
            data: {
              invitation: invitations[0],
              invite_token: "emailed-token",
              email_sent: true
            }
          })
        );
      }
      if (url.includes("/api/v1/projects/1/") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      if (url.includes("/api/v1/auth/my-invitations")) {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    const emailEnabledSession = {
      ...session,
      user: {
        ...session.user,
        email_verified: true,
        can_send_invite_emails: true
      }
    };

    render(
      <AuthProvider initialSession={emailEnabledSession}>
        <ActiveProjectProvider>
          <MemoryRouter initialEntries={["/projects/1"]}>
            <Routes>
              <Route element={<ProjectDetailPage />} path="/projects/:projectId" />
            </Routes>
          </MemoryRouter>
        </ActiveProjectProvider>
      </AuthProvider>
    );

    const teamTab = await screen.findByRole("tab", { name: /team/i });
    fireEvent.click(teamTab);

    const resendEmailButton = await screen.findByRole("button", {
      name: /email the invite again to colleague@example.com/i
    });
    fireEvent.click(resendEmailButton);

    await waitFor(() => {
      expect(screen.getByLabelText(/invite link url/i).value).toMatch(/#token=emailed-token$/);
    });
    expect(linkRequests).toEqual([{ send_email: true }]);
    expect(screen.getByText(/new invite link created and emailed to colleague@example.com/i)).toBeInTheDocument();
  });

  test("manages requirement inventory from the project workspace", async () => {
    let requirements = [
      buildRequirement({
        id: 700,
        document_id: 10,
        requirement_code: "REQ-LOGIN-001",
        title: "Support secure login",
        description: "Initial login requirement"
      })
    ];

    const documents = [
      buildDocument({
        id: 10,
        project_id: 1,
        title: "Software Requirements Specification",
        document_type: "SRS",
        description: "Primary review document"
      })
    ];

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/projects/1") && method === "GET") {
        return Promise.resolve(jsonResponse(buildProjectPayload()));
      }

      if (url.endsWith("/api/v1/projects/1/contracts") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: documents }));
      }

      if (url.endsWith("/api/v1/projects/1/members") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/projects/1/invitations") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/projects/1/requirements") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: requirements }));
      }

      if (url.endsWith("/api/v1/projects/1/requirements") && method === "POST") {
        const body = JSON.parse(init.body);
        const createdRequirement = buildRequirement({
          id: 701,
          document_id: body.document_id,
          requirement_code: body.requirement_code,
          title: body.title,
          description: body.description
        });
        requirements = [...requirements, createdRequirement];
        return Promise.resolve(jsonResponse({ data: createdRequirement }, 201));
      }

      if (url.endsWith("/api/v1/requirements/700") && method === "PATCH") {
        const body = JSON.parse(init.body);
        requirements = requirements.map((item) =>
          item.id === 700
            ? buildRequirement({
              ...item,
              ...body,
              updated_at: "2026-03-26T09:30:00Z"
            })
            : item
        );
        return Promise.resolve(jsonResponse({ data: requirements[0] }));
      }

      if (url.endsWith("/api/v1/requirements/700") && method === "DELETE") {
        requirements = requirements.filter((item) => item.id !== 700);
        return Promise.resolve({
          ok: true,
          status: 204,
          json: async () => null
        });
      }

      if (url.endsWith("/api/v1/projects/1/test-cases") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/activity-logs")) {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderProjectDetail();

    expect(await screen.findByRole("heading", { name: /project workspace/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: /obligations/i }));
    expect(await screen.findByRole("heading", { name: /obligations inventory/i })).toBeInTheDocument();
    expect(screen.getByText("REQ-LOGIN-001")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /new obligation/i }));
    fireEvent.change(screen.getByLabelText(/obligation code/i), {
      target: { value: "REQ-MFA-002" }
    });
    fireEvent.change(screen.getByLabelText(/obligation title/i), {
      target: { value: "Require MFA for admins" }
    });
    fireEvent.click(screen.getByRole("button", { name: /create obligation/i }));

    expect(await screen.findByText("REQ-MFA-002")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /edit obligation req-login-001/i }));
    fireEvent.change(screen.getByLabelText(/obligation title/i), {
      target: { value: "Support stronger login" }
    });
    fireEvent.click(screen.getByRole("button", { name: /save obligation/i }));

    expect(await screen.findByText("Support stronger login")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/search obligations/i), {
      target: { value: "mfa" }
    });

    expect(screen.getByText("REQ-MFA-002")).toBeInTheDocument();
    expect(screen.queryByText("REQ-LOGIN-001")).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/search obligations/i), {
      target: { value: "" }
    });

    fireEvent.click(screen.getByRole("button", { name: /delete obligation req-login-001/i }));
    fireEvent.click(
      within(await screen.findByRole("dialog", { name: /delete obligation/i })).getByRole("button", {
        name: /delete obligation/i
      })
    );

    await waitFor(() => {
      expect(screen.queryByText("REQ-LOGIN-001")).not.toBeInTheDocument();
    });
  });

  test("manages test case inventory from the project workspace", async () => {
    let testCases = [
      buildTestCase({
        id: 800,
        project_id: 1,
        test_case_code: "TC-LOGIN-01",
        title: "Login succeeds with valid credentials",
        description: "Baseline login flow"
      })
    ];

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/projects/1") && method === "GET") {
        return Promise.resolve(jsonResponse(buildProjectPayload()));
      }

      if (url.endsWith("/api/v1/projects/1/contracts") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/projects/1/members") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/projects/1/invitations") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/projects/1/requirements") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/projects/1/test-cases") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: testCases }));
      }

      if (url.endsWith("/api/v1/projects/1/test-cases") && method === "POST") {
        const body = JSON.parse(init.body);
        const createdTestCase = buildTestCase({
          id: 801,
          project_id: 1,
          test_case_code: body.test_case_code,
          title: body.title,
          description: body.description,
          priority: body.priority
        });
        testCases = [...testCases, createdTestCase];
        return Promise.resolve(jsonResponse({ data: createdTestCase }, 201));
      }

      if (url.endsWith("/api/v1/test-cases/800") && method === "PATCH") {
        const body = JSON.parse(init.body);
        testCases = testCases.map((item) =>
          item.id === 800
            ? buildTestCase({
              ...item,
              ...body,
              updated_at: "2026-03-26T09:45:00Z"
            })
            : item
        );
        return Promise.resolve(jsonResponse({ data: testCases[0] }));
      }

      if (url.endsWith("/api/v1/test-cases/800") && method === "DELETE") {
        testCases = testCases.filter((item) => item.id !== 800);
        return Promise.resolve({
          ok: true,
          status: 204,
          json: async () => null
        });
      }

      if (url.endsWith("/activity-logs")) {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderProjectDetail();

    expect(await screen.findByRole("heading", { name: /project workspace/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: /compliance checks/i }));
    expect(await screen.findByRole("heading", { name: /compliance checks inventory/i })).toBeInTheDocument();
    expect(screen.getByText("TC-LOGIN-01")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /new compliance check/i }));
    fireEvent.change(screen.getByLabelText(/compliance check code/i), {
      target: { value: "TC-MFA-02" }
    });
    fireEvent.change(screen.getByLabelText(/compliance check title/i), {
      target: { value: "MFA challenge appears for admin login" }
    });
    fireEvent.click(screen.getByRole("button", { name: /create compliance check/i }));

    expect(await screen.findByText("TC-MFA-02")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /edit compliance check tc-login-01/i }));
    fireEvent.change(screen.getByLabelText(/compliance check title/i), {
      target: { value: "Login succeeds with stronger validation" }
    });
    fireEvent.click(screen.getByRole("button", { name: /save compliance check/i }));

    expect(await screen.findByText("Login succeeds with stronger validation")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/search compliance checks/i), {
      target: { value: "mfa" }
    });

    expect(screen.getByText("TC-MFA-02")).toBeInTheDocument();
    expect(screen.queryByText("TC-LOGIN-01")).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/search compliance checks/i), {
      target: { value: "" }
    });

    fireEvent.click(screen.getByRole("button", { name: /delete compliance check tc-login-01/i }));
    fireEvent.click(
      within(await screen.findByRole("dialog", { name: /delete compliance check/i })).getByRole("button", {
        name: /delete compliance check/i
      })
    );

    await waitFor(() => {
      expect(screen.queryByText("TC-LOGIN-01")).not.toBeInTheDocument();
    });
  });

  test("shows project activity events in the activity tab", async () => {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/projects/1") && method === "GET") {
        return Promise.resolve(jsonResponse(buildProjectPayload()));
      }

      if (url.endsWith("/api/v1/projects/1/contracts") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/projects/1/members") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/projects/1/invitations") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/projects/1/requirements") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/projects/1/test-cases") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/projects/1/activity-logs") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              {
                id: 91,
                project_id: 1,
                user_id: 1,
                action: "compared",
                entity_type: "compare_run",
                entity_id: 44,
                description: 'Created compare run for "SRS"',
                created_at: "2026-04-19T04:00:00Z"
              }
            ]
          })
        );
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderProjectDetail();

    expect(await screen.findByRole("heading", { name: /project workspace/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: /activity/i }));

    expect(await screen.findByRole("heading", { name: /activity log/i })).toBeInTheDocument();
    expect(screen.getByText('Created compare run for "SRS"')).toBeInTheDocument();
    expect(screen.getByText("compared")).toBeInTheDocument();
    expect(screen.getByText("compare_run")).toBeInTheDocument();
  });

  test("rejects invalid project ID without making API calls and disables action triggers", async () => {
    renderProjectDetail("/projects/foobar");

    expect(await screen.findByText(/invalid project id/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /new contract/i })).toBeDisabled();
    fireEvent.click(screen.getByRole("tab", { name: /compliance checks/i }));
    expect(screen.getByRole("button", { name: /new compliance check/i })).toBeDisabled();
    const resourceCalls = fetch.mock.calls.filter(([url]) => !String(url).includes("/api/v1/auth/my-invitations"));
    expect(resourceCalls).toEqual([]);
  });

  test("syncs ActiveProjectContext when deep-linking directly to a project", async () => {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";
      if (url.endsWith("/api/v1/projects/7") && method === "GET") {
        return Promise.resolve(jsonResponse(buildProjectPayload({ id: 7, name: "Deep-Link Workspace" })));
      }
      if (url.includes("/api/v1/projects/7/") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderProjectDetail("/projects/7");

    expect(await screen.findByRole("heading", { name: /deep-link workspace/i })).toBeInTheDocument();
    await waitFor(() => {
      expect(JSON.parse(window.localStorage.getItem(ACTIVE_PROJECT_STORAGE_KEY))).toEqual({
        id: 7,
        name: "Deep-Link Workspace"
      });
    });
  });

  test("ignores SSE events carrying a mismatched project_id", async () => {
    globalThis.EventSource = SpyEventSource;

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";
      if (url.endsWith("/api/v1/projects/1") && method === "GET") {
        return Promise.resolve(jsonResponse(buildProjectPayload()));
      }
      if (url.includes("/api/v1/projects/1/") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      if (url.endsWith("/api/v1/auth/my-invitations")) {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    render(
      <AuthProvider initialSession={session}>
        <ActiveProjectProvider>
          <MemoryRouter initialEntries={["/projects/1"]}>
            <Routes>
              <Route element={<ProjectDetailPage />} path="/projects/:projectId" />
              <Route element={<p>Dashboard Route</p>} path="/dashboard" />
            </Routes>
          </MemoryRouter>
        </ActiveProjectProvider>
      </AuthProvider>
    );

    expect(await screen.findByRole("heading", { name: /starter workspace/i })).toBeInTheDocument();
    await waitFor(() => {
      expect(JSON.parse(window.localStorage.getItem(ACTIVE_PROJECT_STORAGE_KEY))).toEqual({
        id: 1,
        name: "Starter Workspace"
      });
    });

    expect(SpyEventSource.instances).toHaveLength(1);
    const projectFetchCountBefore = fetch.mock.calls.filter(([url]) =>
      String(url).includes("/api/v1/projects/1")
    ).length;

    act(() => {
      SpyEventSource.instances[0].emitProjectUpdate({
        type: "project_deleted",
        project_id: 999
      });
      SpyEventSource.instances[0].emitProjectUpdate({
        type: "member_removed",
        project_id: 999,
        data: { user_id: 1 }
      });
      SpyEventSource.instances[0].emitProjectUpdate({
        type: "document_created",
        project_id: 999,
        actor_display_name: "Mallory",
        data: { title: "Foreign Doc" }
      });
    });

    expect(screen.queryByText("Dashboard Route")).not.toBeInTheDocument();
    expect(screen.queryByText(/foreign doc/i)).not.toBeInTheDocument();
    expect(JSON.parse(window.localStorage.getItem(ACTIVE_PROJECT_STORAGE_KEY))).toEqual({
      id: 1,
      name: "Starter Workspace"
    });
    const projectFetchCountAfter = fetch.mock.calls.filter(([url]) =>
      String(url).includes("/api/v1/projects/1")
    ).length;
    expect(projectFetchCountAfter).toBe(projectFetchCountBefore);
  });

  test("handles member_removed SSE event using up-to-date user.id without stale closure", async () => {
    globalThis.EventSource = SpyEventSource;

    function AuthProfileSwitchButton() {
      const { updateProfile, user } = useAuth();
      return (
        <button
          type="button"
          onClick={() => void updateProfile({ display_name: "Updated Reviewer" })}
        >
          Sync User ({user?.id})
        </button>
      );
    }

    const initialSessionWithStaleUser = {
      token: "token-123",
      user: {
        id: 99,
        email: "old@example.com",
        display_name: "Old User",
        is_active: true
      }
    };

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";
      if (url.endsWith("/api/v1/projects/1") && method === "GET") {
        return Promise.resolve(jsonResponse(buildProjectPayload()));
      }
      if (url.includes("/api/v1/projects/1/") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      if (url.endsWith("/api/v1/auth/me") && method === "PATCH") {
        return Promise.resolve(
          jsonResponse({
            data: {
              id: 1,
              email: "reviewer@example.com",
              display_name: "Updated Reviewer",
              is_active: true
            }
          })
        );
      }
      if (url.endsWith("/api/v1/auth/my-invitations")) {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    render(
      <AuthProvider initialSession={initialSessionWithStaleUser}>
        <ActiveProjectProvider>
          <MemoryRouter initialEntries={["/projects/1"]}>
            <AuthProfileSwitchButton />
            <Routes>
              <Route element={<ProjectDetailPage />} path="/projects/:projectId" />
              <Route element={<p>Dashboard Route</p>} path="/dashboard" />
            </Routes>
          </MemoryRouter>
        </ActiveProjectProvider>
      </AuthProvider>
    );

    expect(await screen.findByRole("heading", { name: /starter workspace/i })).toBeInTheDocument();
    await waitFor(() => {
      expect(JSON.parse(window.localStorage.getItem(ACTIVE_PROJECT_STORAGE_KEY))).toEqual({
        id: 1,
        name: "Starter Workspace"
      });
    });

    fireEvent.click(screen.getByRole("button", { name: /sync user \(99\)/i }));
    expect(await screen.findByRole("button", { name: /sync user \(1\)/i })).toBeInTheDocument();

    act(() => {
      const latestSource = SpyEventSource.instances[SpyEventSource.instances.length - 1];
      latestSource.emitProjectUpdate({
        type: "member_removed",
        project_id: 1,
        data: { user_id: 1 }
      });
    });

    expect(await screen.findByText("Dashboard Route")).toBeInTheDocument();
    expect(window.localStorage.getItem(ACTIVE_PROJECT_STORAGE_KEY)).toBeNull();
  });

  function mockRoleWorkspace(members) {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/projects/1") && method === "GET") {
        return Promise.resolve(jsonResponse(buildProjectPayload()));
      }
      if (url.endsWith("/api/v1/projects/1/contracts") && method === "GET") {
        return Promise.resolve(
          jsonResponse({ data: [buildDocument({ id: 11, project_id: 1, title: "Master Services Agreement" })] })
        );
      }
      if (url.endsWith("/api/v1/projects/1/members") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: members }));
      }
      if (url.endsWith("/api/v1/projects/1/invitations") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      if (url.endsWith("/api/v1/projects/1/requirements") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      if (url.endsWith("/api/v1/projects/1/test-cases") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      if (url.endsWith("/activity-logs")) {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });
  }

  function buildMember(id, role, email) {
    return {
      id,
      project_id: 1,
      user_id: id,
      role,
      joined_at: "2026-03-26T08:00:00Z",
      user_display_name: email.split("@")[0],
      user_email: email
    };
  }

  test("hides content and member actions from viewers and explains their access", async () => {
    mockRoleWorkspace([
      buildMember(1, "viewer", "reviewer@example.com"),
      buildMember(2, "owner", "owner@example.com")
    ]);

    renderProjectDetail();

    expect(await screen.findByText("Master Services Agreement")).toBeInTheDocument();
    expect(await screen.findByRole("note")).toHaveTextContent(/you have viewer access to this project/i);
    expect(screen.queryByRole("button", { name: /new contract/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^edit$/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^delete$/i })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: /team/i }));
    expect(await screen.findByRole("heading", { name: /active members/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /invite.*member/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /remove member/i })).not.toBeInTheDocument();
  });

  test("uses the role from the project payload before the member list loads", async () => {
    mockRoleWorkspace([]);
    const defaultImplementation = fetch.getMockImplementation();
    fetch.mockImplementation((input, init = {}) => {
      if (String(input).endsWith("/api/v1/projects/1") && (init.method || "GET") === "GET") {
        return Promise.resolve(jsonResponse(buildProjectPayload({ current_user_role: "reviewer" })));
      }
      return defaultImplementation(input, init);
    });

    renderProjectDetail();

    expect(await screen.findByText("Master Services Agreement")).toBeInTheDocument();
    expect(await screen.findByRole("note")).toHaveTextContent(/you have reviewer access to this project/i);
    expect(screen.queryByRole("button", { name: /new contract/i })).not.toBeInTheDocument();
  });

  test("lets admins manage members and content but not remove project owners", async () => {
    mockRoleWorkspace([
      buildMember(1, "admin", "reviewer@example.com"),
      buildMember(2, "owner", "owner@example.com"),
      buildMember(3, "reviewer", "teammate@example.com")
    ]);

    renderProjectDetail();

    expect(await screen.findByText("Master Services Agreement")).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /new contract/i })).toBeInTheDocument();
    });
    expect(screen.queryByRole("note")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: /team/i }));
    expect(await screen.findByRole("heading", { name: /active members/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /invite.*member/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /remove member teammate@example.com/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /remove member owner@example.com/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /remove member reviewer@example.com/i })).not.toBeInTheDocument();
  });

  test("loads contracts and members without an error toast when invitations returns 403 for a viewer", async () => {
    globalThis.EventSource = SpyEventSource;
    const members = [
      buildMember(1, "viewer", "reviewer@example.com"),
      buildMember(2, "owner", "owner@example.com")
    ];

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/projects/1") && method === "GET") {
        return Promise.resolve(jsonResponse(buildProjectPayload({ current_user_role: "viewer" })));
      }
      if (url.endsWith("/api/v1/projects/1/contracts") && method === "GET") {
        return Promise.resolve(
          jsonResponse({ data: [buildDocument({ id: 11, project_id: 1, title: "Master Services Agreement" })] })
        );
      }
      if (url.endsWith("/api/v1/projects/1/members") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: members }));
      }
      if (url.endsWith("/api/v1/projects/1/invitations") && method === "GET") {
        return Promise.resolve(jsonResponse({ detail: "Project admin access required" }, 403));
      }
      if (url.endsWith("/api/v1/projects/1/requirements") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      if (url.endsWith("/api/v1/projects/1/test-cases") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      if (url.endsWith("/activity-logs")) {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      if (url.endsWith("/api/v1/auth/my-invitations")) {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderProjectDetail();

    expect(await screen.findByText("Master Services Agreement")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: /team/i }));
    expect(await screen.findByRole("heading", { name: /active members/i })).toBeInTheDocument();
    expect(screen.getByText("owner@example.com")).toBeInTheDocument();
    expect(screen.getByText("reviewer@example.com")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /pending invitations/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();

    const invitationCallsBeforeSse = fetch.mock.calls.filter(([url]) =>
      String(url).endsWith("/api/v1/projects/1/invitations")
    ).length;

    act(() => {
      SpyEventSource.instances[0]?.emitProjectUpdate({
        type: "invitation_created",
        project_id: 1,
        actor_display_name: "Owner",
        data: { email: "secret-invitee@example.com" }
      });
    });

    expect(await screen.findByText(/sent an invitation/i)).toBeInTheDocument();
    expect(screen.queryByText(/do not have permission/i)).not.toBeInTheDocument();
    const invitationCallsAfterSse = fetch.mock.calls.filter(([url]) =>
      String(url).endsWith("/api/v1/projects/1/invitations")
    ).length;
    expect(invitationCallsAfterSse).toBe(invitationCallsBeforeSse);
  });

  test("still surfaces non-403 errors from the invitations endpoint", async () => {
    mockRoleWorkspace([buildMember(1, "owner", "reviewer@example.com")]);
    const defaultImplementation = fetch.getMockImplementation();
    fetch.mockImplementation((input, init = {}) => {
      if (String(input).endsWith("/api/v1/projects/1/invitations") && (init.method || "GET") === "GET") {
        return Promise.resolve(jsonResponse({ detail: "Invitations service unavailable" }, 500));
      }
      return defaultImplementation(input, init);
    });

    renderProjectDetail();

    expect(await screen.findByText("Invitations service unavailable")).toBeInTheDocument();
  });

  test("clears location.state.feedback through react-router navigate instead of window.history.replaceState", async () => {
    const replaceStateSpy = vi.spyOn(window.history, "replaceState");
    mockRoleWorkspace([buildMember(1, "owner", "reviewer@example.com")]);

    function LocationStateProbe() {
      const location = useLocation();
      return (
        <div>
          <span data-testid="probe-path">{`${location.pathname}${location.search}`}</span>
          <span data-testid="probe-state">{JSON.stringify(location.state)}</span>
        </div>
      );
    }

    render(
      <AuthProvider initialSession={session}>
        <ActiveProjectProvider>
          <MemoryRouter
            initialEntries={[
              {
                pathname: "/projects/1",
                search: "?source=invite",
                state: { feedback: "Joined project successfully." }
              }
            ]}
          >
            <LocationStateProbe />
            <Routes>
              <Route element={<ProjectDetailPage />} path="/projects/:projectId" />
            </Routes>
          </MemoryRouter>
        </ActiveProjectProvider>
      </AuthProvider>
    );

    expect(await screen.findByText("Joined project successfully.")).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByTestId("probe-state")).toHaveTextContent("null");
    });
    expect(screen.getByTestId("probe-path")).toHaveTextContent("/projects/1?source=invite");
    expect(replaceStateSpy).not.toHaveBeenCalled();
    replaceStateSpy.mockRestore();
  });

  test("syncs updated current_user_role into ActiveProjectContext when SSE member_added refreshes member role", async () => {
    globalThis.EventSource = SpyEventSource;
    let currentMembers = [buildMember(1, "editor", "reviewer@example.com")];

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";
      if (url.endsWith("/api/v1/projects/1") && method === "GET") {
        return Promise.resolve(jsonResponse(buildProjectPayload({ current_user_role: "editor" })));
      }
      if (url.endsWith("/api/v1/projects/1/members") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: currentMembers }));
      }
      if (url.includes("/api/v1/projects/1/") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      if (url.includes("/api/v1/auth/my-invitations")) {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    function ActiveRoleProbe() {
      const { activeProject } = useActiveProject();
      return <span data-testid="active-role-probe">{activeProject?.current_user_role ?? "none"}</span>;
    }

    render(
      <AuthProvider initialSession={session}>
        <ActiveProjectProvider>
          <ActiveRoleProbe />
          <MemoryRouter initialEntries={["/projects/1"]}>
            <Routes>
              <Route element={<ProjectDetailPage />} path="/projects/:projectId" />
            </Routes>
          </MemoryRouter>
        </ActiveProjectProvider>
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByTestId("active-role-probe")).toHaveTextContent("editor");
    });

    currentMembers = [buildMember(1, "viewer", "reviewer@example.com")];
    act(() => {
      SpyEventSource.instances[0]?.emitProjectUpdate({
        type: "member_added",
        project_id: 1,
        actor_display_name: "Owner",
        data: { updated: true }
      });
    });

    await waitFor(() => {
      expect(screen.getByTestId("active-role-probe")).toHaveTextContent("viewer");
    });
  });

  test("shows Expired badge for expired pending invitations in the admin list", async () => {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";
      if (url.endsWith("/api/v1/projects/1") && method === "GET") {
        return Promise.resolve(jsonResponse(buildProjectPayload({ current_user_role: "owner" })));
      }
      if (url.endsWith("/api/v1/projects/1/members") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [buildMember(1, "owner", "reviewer@example.com")] }));
      }
      if (url.endsWith("/api/v1/projects/1/invitations") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              {
                id: 501,
                project_id: 1,
                email: "expired-user@example.com",
                role: "viewer",
                status: "pending",
                invited_by_display_name: "Owner",
                created_at: "2026-01-01T00:00:00Z",
                updated_at: "2026-01-01T00:00:00Z",
                expires_at: "2026-01-08T00:00:00Z",
                is_expired: true
              },
              {
                id: 502,
                project_id: 1,
                email: "active-user@example.com",
                role: "editor",
                status: "pending",
                invited_by_display_name: "Owner",
                created_at: "2026-12-14T00:00:00Z",
                updated_at: "2026-12-14T00:00:00Z",
                expires_at: "2026-12-21T00:00:00Z",
                is_expired: false
              }
            ]
          })
        );
      }
      if (url.includes("/api/v1/projects/1/") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      if (url.includes("/api/v1/auth/my-invitations")) {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    render(
      <AuthProvider initialSession={session}>
        <ActiveProjectProvider>
          <MemoryRouter initialEntries={["/projects/1"]}>
            <Routes>
              <Route element={<ProjectDetailPage />} path="/projects/:projectId" />
            </Routes>
          </MemoryRouter>
        </ActiveProjectProvider>
      </AuthProvider>
    );

    const teamTab = await screen.findByRole("tab", { name: /team/i });
    fireEvent.click(teamTab);

    expect(await screen.findByText("expired-user@example.com")).toBeInTheDocument();
    expect(screen.getByText("active-user@example.com")).toBeInTheDocument();
    expect(screen.getByText("Expired")).toBeInTheDocument();
    expect(screen.getByText("Pending")).toBeInTheDocument();
  });

  test("paginates activity logs with total count badge and Load more button", async () => {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";
      if (url.endsWith("/api/v1/projects/1") && method === "GET") {
        return Promise.resolve(jsonResponse(buildProjectPayload({ current_user_role: "owner" })));
      }
      if (url.endsWith("/api/v1/projects/1/members") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      if (url.endsWith("/api/v1/projects/1/invitations") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      if (url.includes("/api/v1/projects/1/activity-logs") && method === "GET") {
        if (url.includes("offset=1")) {
          return Promise.resolve(
            jsonResponse({
              data: [
                {
                  id: 201,
                  action: "updated",
                  entity_type: "document",
                  description: "Older activity event",
                  created_at: "2026-03-25T08:00:00Z"
                }
              ],
              meta: { total: 2, limit: 50, offset: 1, has_more: false }
            })
          );
        }
        return Promise.resolve(
          jsonResponse({
            data: [
              {
                id: 202,
                action: "created",
                entity_type: "document",
                description: "Newest activity event",
                created_at: "2026-03-26T08:00:00Z"
              }
            ],
            meta: { total: 2, limit: 50, offset: 0, has_more: true }
          })
        );
      }
      if (url.includes("/api/v1/projects/1/") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      if (url.includes("/api/v1/auth/my-invitations")) {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderProjectDetail();

    const activityTab = await screen.findByRole("tab", { name: /activity/i });
    expect(within(activityTab).getByText("2")).toBeInTheDocument();

    fireEvent.click(activityTab);
    expect(await screen.findByText("Newest activity event")).toBeInTheDocument();
    expect(screen.getByText("2 events")).toBeInTheDocument();

    const loadMoreBtn = screen.getByRole("button", { name: /load more/i });
    fireEvent.click(loadMoreBtn);

    expect(await screen.findByText("Older activity event")).toBeInTheDocument();
    expect(screen.getByText("Newest activity event")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /load more/i })).not.toBeInTheDocument();
  });
});
