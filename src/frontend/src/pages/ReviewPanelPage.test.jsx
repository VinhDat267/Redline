import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { AuthProvider } from "../auth/AuthContext";
import { ActiveProjectProvider, useActiveProject } from "../context/ActiveProjectContext";
import { encodeId } from "../lib/idCodec";
import { ReviewPanelPage } from "./ReviewPanelPage";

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

function buildCompareRunPayload() {
  return {
    data: {
      id: 55,
      compare_version: "v1",
      compare_status: "completed",
      started_at: "2026-03-26T09:05:00Z",
      completed_at: "2026-03-26T09:05:05Z",
      document: {
        id: 10,
        project_id: 1,
        title: "Software Requirements Specification",
        document_type: "SRS",
        description: "Production SRS"
      },
      source_version: {
        id: 101,
        document_id: 10,
        version_label: "v1.0",
        parse_status: "parsed",
        active_parse_run_id: 301,
        warning_count: 0,
        parser_version: "v1"
      },
      target_version: {
        id: 102,
        document_id: 10,
        version_label: "v1.1",
        parse_status: "parsed_with_warnings",
        active_parse_run_id: 302,
        warning_count: 1,
        parser_version: "v1"
      },
      summary: {
        total_changes: 1,
        added: 0,
        removed: 0,
        modified: 1
      },
      selected_change_item_id: 900
    }
  };
}

function buildQueueItem(overrides = {}) {
  return {
    id: 900,
    compare_run_id: 55,
    change_type: "modified",
    review_status: "open",
    section_title: "Requirements",
    surface_type: "body",
    surface_key: "body-main",
    container_type: "text_flow",
    container_key: "body-main",
    table_key: null,
    row_key: null,
    old_content: "The system shall support login.",
    new_content: "The system shall support secure login.",
    summary: "Modified paragraph in body",
    ai_generation_status: "not_requested",
    has_ai_review_draft: false,
    sort_key: "0000:000001:00000001",
    ...overrides
  };
}

function buildQueuePayload(items = [
  buildQueueItem(),
  buildQueueItem({
    id: 901,
    change_type: "added",
    review_status: "in_review",
    section_title: "Security",
    old_content: "",
    new_content: "The system shall enforce MFA for admin users.",
    summary: "Added admin MFA requirement",
    sort_key: "0000:000001:00000002"
  })
]) {
  return {
    data: items
  };
}

function buildChangeItemDetailPayload(overrides = {}) {
  return {
    data: {
      id: 900,
      compare_run_id: 55,
      change_type: "modified",
      review_status: "open",
      assignee_user_id: null,
      assignee_display_name: null,
      section_title: "Requirements",
      surface_type: "body",
      surface_key: "body-main",
      container_type: "text_flow",
      container_key: "body-main",
      table_key: null,
      row_key: null,
      old_content: "The system shall support login.",
      new_content: "The system shall support secure login.",
      summary: "Modified paragraph in body",
      linked_requirements: [],
      impacted_tests: [],
      comments: [],
      ai_review_draft: null,
      ...overrides
    }
  };
}

function buildProjectMembersPayload() {
  return {
    data: [
      {
        id: 1,
        project_id: 1,
        user_id: 1,
        role: "owner",
        joined_at: "2026-03-26T08:00:00Z",
        user_display_name: "Redline Tester",
        user_email: "reviewer@example.com"
      }
    ]
  };
}

function renderReviewPanel(path = "/compare-runs/55/review") {
  return render(
    <AuthProvider initialSession={session}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route element={<ReviewPanelPage />} path="/compare-runs/:compareRunId/review" />
        </Routes>
      </MemoryRouter>
    </AuthProvider>
  );
}

describe("ReviewPanelPage", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn());
    window.localStorage.clear();
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  test("shows empty ai state, saves review status, and adds a comment", async () => {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/compare-runs/55") && method === "GET") {
        return Promise.resolve(jsonResponse(buildCompareRunPayload()));
      }

      if (url.endsWith("/api/v1/compare-runs/55/change-items") && method === "GET") {
        return Promise.resolve(jsonResponse(buildQueuePayload()));
      }

      if (url.endsWith("/api/v1/change-items/900") && method === "GET") {
        return Promise.resolve(jsonResponse(buildChangeItemDetailPayload()));
      }

      if (url.endsWith("/api/v1/projects/1/members") && method === "GET") {
        return Promise.resolve(jsonResponse(buildProjectMembersPayload()));
      }

      if (url.endsWith("/api/v1/change-items/900") && method === "PATCH") {
        // Echo the saved status. Answering "resolved" here made the page auto-advance to
        // item 901 after 600ms, so on a slow run the comment posted below landed on an
        // item that was no longer selected and the test failed intermittently.
        const body = JSON.parse(init.body);
        return Promise.resolve(
          jsonResponse(
            buildChangeItemDetailPayload({
              review_status: body.review_status,
              assignee_user_id: 1,
              assignee_display_name: "Redline Tester"
            })
          )
        );
      }

      if (url.endsWith("/api/v1/change-items/900/comments") && method === "POST") {
        return Promise.resolve(
          jsonResponse(
            {
              data: {
                id: 301,
                author_user_id: 1,
                author_display_name: "Redline Tester",
                content: "Need a security regression check before resolving this item.",
                created_at: "2026-03-26T09:07:00Z"
              }
            },
            201
          )
        );
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderReviewPanel();

    expect(await screen.findByRole("heading", { name: /review workspace/i })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: /human review command/i })).toBeInTheDocument();

    /* The bottom bar section IS the "human review" section */
    const reviewActionsSection = screen.getByRole("region", { name: /human review command/i });
    expect(reviewActionsSection).not.toBeNull();

    fireEvent.change(within(reviewActionsSection).getByLabelText(/assignee/i), {
      target: { value: "1" }
    });
    const saveButton = within(reviewActionsSection).getByRole("button", { name: /save/i });
    // Save stays disabled until the selected change item has loaded.
    await waitFor(() => expect(saveButton).not.toBeDisabled());
    fireEvent.click(saveButton);

    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining("/api/v1/change-items/900"),
        expect.objectContaining({
          method: "PATCH"
        })
      );
    });
    expect(await screen.findByText(/review saved successfully/i)).toBeInTheDocument();

    /* Open the comments drawer first */
    fireEvent.click(screen.getByRole("button", { name: /toggle comments/i }));

    fireEvent.change(screen.getByLabelText(/add comment/i), {
      target: { value: "Need a security regression check before resolving this item." }
    });
    const postButton = screen.getByRole("button", { name: /post/i });
    await waitFor(() => expect(postButton).not.toBeDisabled());
    fireEvent.click(postButton);

    expect(
      await screen.findByText("Need a security regression check before resolving this item.")
    ).toBeInTheDocument();
  });

  test("honors the query-selected change when it differs from compare run default selection", async () => {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/compare-runs/55") && method === "GET") {
        return Promise.resolve(jsonResponse(buildCompareRunPayload()));
      }

      if (url.endsWith("/api/v1/compare-runs/55/change-items") && method === "GET") {
        return Promise.resolve(jsonResponse(buildQueuePayload()));
      }

      if (url.endsWith("/api/v1/change-items/901") && method === "GET") {
        return Promise.resolve(
          jsonResponse(
            buildChangeItemDetailPayload({
              id: 901,
              change_type: "added",
              review_status: "in_review",
              section_title: "Security",
              new_content: "The system shall enforce MFA for admin users.",
              summary: "Added admin MFA requirement"
            })
          )
        );
      }

      if (url.endsWith("/api/v1/projects/1/members") && method === "GET") {
        return Promise.resolve(jsonResponse(buildProjectMembersPayload()));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderReviewPanel("/compare-runs/55/review?change=901");

    expect(await screen.findByRole("heading", { name: /review workspace/i })).toBeInTheDocument();
    expect(
      await screen.findByRole("heading", { name: /added admin mfa requirement/i })
    ).toBeInTheDocument();
    expect(fetch).toHaveBeenCalledWith(
      expect.stringContaining("/api/v1/change-items/901"),
      expect.objectContaining({
        method: "GET"
      })
    );
  });

  test("renders generated ai draft metadata and allows regenerate", async () => {
    let regenerated = false;

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/compare-runs/55") && method === "GET") {
        return Promise.resolve(jsonResponse(buildCompareRunPayload()));
      }

      if (url.endsWith("/api/v1/compare-runs/55/change-items") && method === "GET") {
        const payload = buildQueuePayload();
        payload.data[0].ai_generation_status = regenerated ? "failed" : "generated";
        payload.data[0].has_ai_review_draft = true;
        return Promise.resolve(jsonResponse(payload));
      }

      if (url.endsWith("/api/v1/change-items/900") && method === "GET") {
        return Promise.resolve(
          jsonResponse(
            buildChangeItemDetailPayload({
              ai_review_draft: {
                id: 77,
                suggested_assignee_user_id: 1,
                recommended_review_status: "in_review",
                explanation: "The security requirement now expects MFA.",
                risk_level: "medium",
                draft_comment: "Confirm the MFA requirement in scope.",
                suggested_checks: "Run authentication regression tests.",
                confidence: 0.82,
                generation_status: regenerated ? "failed" : "generated",
                provider_used: regenerated ? "openai" : "gemini",
                fallback_used: regenerated,
                error_message: regenerated ? "fallback provider unavailable" : null,
                generated_at: "2026-04-02T08:10:00Z"
              }
            })
          )
        );
      }

      if (url.endsWith("/api/v1/projects/1/members") && method === "GET") {
        return Promise.resolve(jsonResponse(buildProjectMembersPayload()));
      }

      if (url.endsWith("/api/v1/change-items/900/ai-review-draft/generate") && method === "POST") {
        regenerated = true;
        return Promise.resolve(
          jsonResponse({
            data: {
              change_item_id: 900,
              ai_review_draft: {
                id: 77,
                suggested_assignee_user_id: 1,
                recommended_review_status: "in_review",
                explanation: "The security requirement now expects MFA.",
                risk_level: "medium",
                draft_comment: "Confirm the MFA requirement in scope.",
                suggested_checks: "Run authentication regression tests.",
                confidence: 0.82,
                generation_status: "failed",
                provider_used: "openai",
                fallback_used: true,
                error_message: "fallback provider unavailable",
                generated_at: "2026-04-02T08:10:00Z"
              }
            }
          })
        );
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderReviewPanel();

    expect(await screen.findByText(/medium/i)).toBeInTheDocument();
    expect(screen.getByText(/82%/i)).toBeInTheDocument();
    expect(screen.getByText(/gemini/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /refresh ai|ai review/i }));

    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining("/api/v1/change-items/900/ai-review-draft/generate"),
        expect.objectContaining({
          method: "POST"
        })
      );
    });

    expect(await screen.findByText(/openai/i)).toBeInTheDocument();
    expect(await screen.findByText(/fallback used/i)).toBeInTheDocument();
    expect(await screen.findByText(/ai error: fallback provider unavailable/i)).toBeInTheDocument();
    expect(screen.queryByText(/ai draft refreshed\./i)).not.toBeInTheDocument();
  });

  test("sends null values when the reviewer clears assignee and summary", async () => {
    const patchBodies = [];

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/compare-runs/55") && method === "GET") {
        return Promise.resolve(jsonResponse(buildCompareRunPayload()));
      }

      if (url.endsWith("/api/v1/compare-runs/55/change-items") && method === "GET") {
        return Promise.resolve(jsonResponse(buildQueuePayload()));
      }

      if (url.endsWith("/api/v1/change-items/900") && method === "GET") {
        return Promise.resolve(
          jsonResponse(
            buildChangeItemDetailPayload({
              assignee_user_id: 1,
              assignee_display_name: "Redline Tester",
              summary: "Keep this note only if clear fails."
            })
          )
        );
      }

      if (url.endsWith("/api/v1/projects/1/members") && method === "GET") {
        return Promise.resolve(jsonResponse(buildProjectMembersPayload()));
      }

      if (url.endsWith("/api/v1/change-items/900") && method === "PATCH") {
        patchBodies.push(JSON.parse(init.body));
        return Promise.resolve(
          jsonResponse(
            buildChangeItemDetailPayload({
              assignee_user_id: null,
              assignee_display_name: null,
              summary: null
            })
          )
        );
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderReviewPanel();

    expect(await screen.findByDisplayValue("Redline Tester")).toBeInTheDocument();
    expect(screen.getByDisplayValue("Keep this note only if clear fails.")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/assignee/i), {
      target: { value: "" }
    });
    fireEvent.change(screen.getByLabelText(/review summary/i), {
      target: { value: "   " }
    });
    fireEvent.click(screen.getByRole("button", { name: /save/i }));

    await waitFor(() => {
      expect(patchBodies).toHaveLength(1);
    });

    expect(patchBodies[0]).toMatchObject({
      assignee_user_id: null,
      summary: null
    });
  });

  test("filters, paginates, and navigates the review queue without leaving the workspace", async () => {
    const queueItems = [
      buildQueueItem({
        id: 900,
        summary: "Modified paragraph in body",
        review_status: "open"
      }),
      buildQueueItem({
        id: 901,
        change_type: "added",
        review_status: "in_review",
        section_title: "Security",
        old_content: "",
        new_content: "The system shall enforce MFA for admin users.",
        summary: "Added admin MFA requirement",
        ai_generation_status: "generated",
        has_ai_review_draft: true,
        sort_key: "0000:000001:00000002"
      }),
      buildQueueItem({
        id: 902,
        change_type: "removed",
        review_status: "resolved",
        section_title: "Appendix",
        old_content: "Password reset appendix",
        new_content: "",
        summary: "Removed password reset appendix",
        ai_generation_status: "failed",
        has_ai_review_draft: true,
        sort_key: "0000:000001:00000003"
      }),
      buildQueueItem({
        id: 903,
        change_type: "modified",
        review_status: "open",
        section_title: "Audit",
        old_content: "Keep audit logs for 90 days.",
        new_content: "Keep audit logs for 180 days.",
        summary: "Modified audit logging requirement",
        ai_generation_status: "pending",
        has_ai_review_draft: true,
        sort_key: "0000:000001:00000004"
      }),
      buildQueueItem({
        id: 904,
        change_type: "added",
        review_status: "open",
        section_title: "Sessions",
        old_content: "",
        new_content: "Idle sessions expire after 15 minutes.",
        summary: "Added session timeout policy",
        ai_generation_status: "generated",
        has_ai_review_draft: true,
        sort_key: "0000:000001:00000005"
      }),
      buildQueueItem({
        id: 905,
        change_type: "modified",
        review_status: "resolved",
        section_title: "Retention",
        old_content: "Retain records for 3 years.",
        new_content: "Retain records for 5 years.",
        summary: "Modified data retention window",
        ai_generation_status: "not_requested",
        has_ai_review_draft: false,
        sort_key: "0000:000001:00000006"
      }),
      buildQueueItem({
        id: 906,
        change_type: "added",
        review_status: "open",
        section_title: "Encryption",
        old_content: "",
        new_content: "All data at rest must be encrypted with AES-256.",
        summary: "Added encryption requirement",
        ai_generation_status: "generated",
        has_ai_review_draft: true,
        sort_key: "0000:000001:00000007"
      }),
      buildQueueItem({
        id: 907,
        change_type: "modified",
        review_status: "in_review",
        section_title: "Backup",
        old_content: "Backups every 24 hours.",
        new_content: "Backups every 12 hours.",
        summary: "Modified backup frequency",
        ai_generation_status: "generated",
        has_ai_review_draft: true,
        sort_key: "0000:000001:00000008"
      }),
      buildQueueItem({
        id: 908,
        change_type: "added",
        review_status: "open",
        section_title: "Sessions 2",
        old_content: "",
        new_content: "Force logout after password change.",
        summary: "Added session timeout policy 2",
        ai_generation_status: "generated",
        has_ai_review_draft: true,
        sort_key: "0000:000001:00000009"
      })
    ];

    const changeDetailsById = new Map(
      queueItems.map((item) => [
        item.id,
        buildChangeItemDetailPayload({
          ...item,
          ai_review_draft: item.has_ai_review_draft
            ? {
              id: item.id + 1000,
              suggested_assignee_user_id: 1,
              recommended_review_status: item.review_status,
              explanation: `${item.summary} explanation`,
              risk_level: "medium",
              draft_comment: `${item.summary} comment`,
              suggested_checks: `${item.summary} checks`,
              confidence: 0.75,
              generation_status: item.ai_generation_status === "not_requested" ? "generated" : item.ai_generation_status,
              provider_used: "gemini",
              fallback_used: false,
              error_message: item.ai_generation_status === "failed" ? "draft failed" : null,
              generated_at: "2026-04-02T08:10:00Z"
            }
            : null
        })
      ])
    );

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/compare-runs/55") && method === "GET") {
        const payload = buildCompareRunPayload();
        payload.data.summary.total_changes = queueItems.length;
        payload.data.summary.added = 4;
        payload.data.summary.removed = 1;
        payload.data.summary.modified = 4;
        payload.data.selected_change_item_id = 908;
        return Promise.resolve(jsonResponse(payload));
      }

      if (url.endsWith("/api/v1/compare-runs/55/change-items") && method === "GET") {
        return Promise.resolve(jsonResponse(buildQueuePayload(queueItems)));
      }

      const changeItemMatch = url.match(/\/api\/v1\/change-items\/(\d+)$/);
      if (changeItemMatch && method === "GET") {
        return Promise.resolve(jsonResponse(changeDetailsById.get(Number(changeItemMatch[1]))));
      }

      if (url.endsWith("/api/v1/projects/1/members") && method === "GET") {
        return Promise.resolve(jsonResponse(buildProjectMembersPayload()));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderReviewPanel("/compare-runs/55/review?change=908");

    const queueSection = (await screen.findByRole("heading", { name: /clause changes/i })).closest("section");
    expect(queueSection).not.toBeNull();
    expect(within(queueSection).getByLabelText(/search clause changes/i)).toBeInTheDocument();
    /* With 9 items and page size 8 → 2 pages; item 908 is on page 2 */
    expect(await within(queueSection).findByText(/page 2 of 2/i)).toBeInTheDocument();
    expect(within(queueSection).getByRole("button", { name: /added session timeout policy 2/i })).toBeInTheDocument();
    expect(within(queueSection).queryByRole("button", { name: /modified paragraph in body/i })).not.toBeInTheDocument();

    fireEvent.click(within(queueSection).getByRole("button", { name: /previous page/i }));

    await waitFor(() => {
      expect(within(queueSection).getByText(/page 1 of 2/i)).toBeInTheDocument();
    });
    expect(within(queueSection).getByRole("button", { name: /modified paragraph in body/i })).toBeInTheDocument();

    fireEvent.change(within(queueSection).getByLabelText(/search clause changes/i), {
      target: { value: "mfa" }
    });

    await waitFor(() => {
      expect(within(queueSection).getByRole("button", { name: /added admin mfa requirement/i })).toBeInTheDocument();
    });
    expect(within(queueSection).queryByRole("button", { name: /modified paragraph in body/i })).not.toBeInTheDocument();

    fireEvent.change(within(queueSection).getByLabelText(/search clause changes/i), {
      target: { value: "" }
    });
    /* The queue uses button-based status filters, not a select */
    fireEvent.click(within(queueSection).getByRole("button", { name: /filter resolved/i }));

    await waitFor(() => {
      expect(within(queueSection).getByRole("button", { name: /removed password reset appendix/i })).toBeInTheDocument();
    });

    fireEvent.click(within(queueSection).getByRole("button", { name: /removed password reset appendix/i }));

    expect(
      await screen.findByRole("heading", { name: /removed password reset appendix/i })
    ).toBeInTheDocument();
    expect(fetch).toHaveBeenCalledWith(
      expect.stringContaining("/api/v1/change-items/902"),
      expect.objectContaining({
        method: "GET"
      })
    );
  });

  test("rejects invalid comparison run ID without making API calls", async () => {
    renderReviewPanel("/compare-runs/foobar/review");

    expect(await screen.findByText(/invalid comparison run id/i)).toBeInTheDocument();
    const compareRunLinks = screen
      .queryAllByRole("link")
      .filter((link) => (link.getAttribute("href") || "").includes("/compare-runs/"));
    expect(compareRunLinks).toEqual([]);
    const resourceCalls = fetch.mock.calls.filter(([url]) => !String(url).includes("/api/v1/auth/my-invitations"));
    expect(resourceCalls).toEqual([]);
  });

  test("syncs ActiveProjectContext when deep-linking directly to review workspace", async () => {
    function ActiveProjectProbe() {
      const { activeProject } = useActiveProject();
      return <span data-testid="active-project-probe">{activeProject ? `${activeProject.id}:${activeProject.name}` : "none"}</span>;
    }

    fetch.mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/api/v1/compare-runs/55")) {
        const payload = buildCompareRunPayload();
        payload.data.document.project_id = 12;
        return Promise.resolve(jsonResponse(payload));
      }
      if (url.endsWith("/api/v1/compare-runs/55/change-items")) {
        return Promise.resolve(jsonResponse(buildQueuePayload([buildQueueItem()])));
      }
      if (url.endsWith("/api/v1/projects/12/members")) {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      if (url.endsWith("/api/v1/change-items/900")) {
        return Promise.resolve(jsonResponse(buildChangeItemDetailPayload()));
      }
      return Promise.reject(new Error(`Unhandled request: ${url}`));
    });

    render(
      <AuthProvider initialSession={session}>
        <ActiveProjectProvider>
          <ActiveProjectProbe />
          <MemoryRouter initialEntries={["/compare-runs/55/review"]}>
            <Routes>
              <Route element={<ReviewPanelPage />} path="/compare-runs/:compareRunId/review" />
            </Routes>
          </MemoryRouter>
        </ActiveProjectProvider>
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByTestId("active-project-probe")).toHaveTextContent("12:Project #12");
    });
  });

  test("shows workspace load error toast even when no change item is ready", async () => {
    fetch.mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/api/v1/compare-runs/55")) {
        return Promise.resolve(jsonResponse({ detail: "Compare run temporarily unavailable" }, 500));
      }
      return Promise.reject(new Error(`Unhandled request: ${url}`));
    });

    renderReviewPanel();

    expect(await screen.findByRole("alert")).toHaveTextContent("Compare run temporarily unavailable");
    expect(screen.queryByRole("region", { name: /human review command/i })).not.toBeInTheDocument();
  });

  test("uses J for next and K for previous, ignores modifier keys except Ctrl/Cmd+S, and ignores input focus", async () => {
    const patchCalls = [];

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/compare-runs/55") && method === "GET") {
        return Promise.resolve(jsonResponse(buildCompareRunPayload()));
      }
      if (url.endsWith("/api/v1/compare-runs/55/change-items") && method === "GET") {
        return Promise.resolve(jsonResponse(buildQueuePayload()));
      }
      if (url.endsWith("/api/v1/change-items/900") && method === "GET") {
        return Promise.resolve(jsonResponse(buildChangeItemDetailPayload({ id: 900, review_status: "open" })));
      }
      if (url.endsWith("/api/v1/change-items/901") && method === "GET") {
        return Promise.resolve(
          jsonResponse(
            buildChangeItemDetailPayload({
              id: 901,
              change_type: "added",
              review_status: "in_review",
              summary: "Added admin MFA requirement"
            })
          )
        );
      }
      if (url.endsWith("/api/v1/projects/1/members") && method === "GET") {
        return Promise.resolve(jsonResponse(buildProjectMembersPayload()));
      }
      if (url.endsWith("/api/v1/change-items/900") && method === "PATCH") {
        const body = JSON.parse(init.body);
        patchCalls.push(body);
        return Promise.resolve(jsonResponse(buildChangeItemDetailPayload({ id: 900, review_status: body.review_status })));
      }
      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    function SearchProbe() {
      const location = useLocation();
      return <span data-testid="review-search-probe">{location.search}</span>;
    }

    render(
      <AuthProvider initialSession={session}>
        <MemoryRouter initialEntries={["/compare-runs/55/review"]}>
          <SearchProbe />
          <Routes>
            <Route element={<ReviewPanelPage />} path="/compare-runs/:compareRunId/review" />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    );

    expect(await screen.findByRole("heading", { name: /review workspace/i })).toBeInTheDocument();

    // Ctrl+1 / Meta+3 / Alt+2 must NOT change review status; Ctrl+J must NOT navigate
    fireEvent.keyDown(window, { key: "3", ctrlKey: true });
    fireEvent.keyDown(window, { key: "2", metaKey: true });
    fireEvent.keyDown(window, { key: "j", ctrlKey: true });
    fireEvent.keyDown(window, { key: "j", altKey: true });
    expect(screen.getByTestId("review-search-probe")).toHaveTextContent("");

    // Ctrl+S MUST still save (keeping review_status === "open" since Ctrl+3 was ignored)
    fireEvent.keyDown(window, { key: "s", ctrlKey: true });
    await waitFor(() => {
      expect(patchCalls).toHaveLength(1);
    });
    expect(patchCalls[0].review_status).toBe("open");

    // Focus inside input ignores J/K
    const summaryInput = screen.getByLabelText(/review summary/i);
    summaryInput.focus();
    fireEvent.keyDown(summaryInput, { key: "j" });
    expect(screen.getByTestId("review-search-probe")).toHaveTextContent("");
    summaryInput.blur();

    // Plain J goes to NEXT (901), plain K goes back to PREVIOUS (900)
    fireEvent.keyDown(window, { key: "j" });
    await waitFor(() => {
      const params = new URLSearchParams(screen.getByTestId("review-search-probe").textContent || "");
      expect(params.get("change")).toBe(encodeId(901));
    });

    fireEvent.keyDown(window, { key: "k" });
    await waitFor(() => {
      const params = new URLSearchParams(screen.getByTestId("review-search-probe").textContent || "");
      expect(params.get("change")).toBe(encodeId(900));
    });
  });

  function mockReviewRoleWorkspace(role) {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";
      if (url.endsWith("/api/v1/projects/1") && method === "GET") {
        return Promise.resolve(
          jsonResponse({ data: { id: 1, name: "Alpha Project", current_user_role: role } })
        );
      }
      if (url.endsWith("/api/v1/compare-runs/55") && method === "GET") {
        return Promise.resolve(jsonResponse(buildCompareRunPayload()));
      }
      if (url.endsWith("/api/v1/compare-runs/55/change-items") && method === "GET") {
        return Promise.resolve(jsonResponse(buildQueuePayload()));
      }
      if (url.endsWith("/api/v1/change-items/900") && method === "GET") {
        return Promise.resolve(
          jsonResponse(
            buildChangeItemDetailPayload({
              comments: [
                {
                  id: 301,
                  author_user_id: 2,
                  author_display_name: "Lead Reviewer",
                  content: "Existing review comment",
                  created_at: "2026-03-26T09:07:00Z"
                }
              ],
              ai_review_draft: {
                id: 77,
                explanation: "Security scope expanded.",
                risk_level: "medium",
                draft_comment: "Confirm MFA requirement.",
                generation_status: "generated",
                provider_used: "gemini"
              }
            })
          )
        );
      }
      if (url.endsWith("/api/v1/projects/1/members") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              {
                id: 1,
                project_id: 1,
                user_id: 1,
                role,
                joined_at: "2026-03-26T08:00:00Z",
                user_display_name: "Redline Tester",
                user_email: "reviewer@example.com"
              }
            ]
          })
        );
      }
      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });
  }

  test("hides review status, save, AI draft, and comment posting actions from viewers", async () => {
    mockReviewRoleWorkspace("viewer");

    renderReviewPanel();

    expect(await screen.findByRole("heading", { name: /review workspace/i })).toBeInTheDocument();
    expect(await screen.findByRole("note")).toHaveTextContent(/you have viewer access to this project/i);
    const reviewBar = screen.getByRole("region", { name: /human review command/i });
    expect(within(reviewBar).queryByRole("button", { name: /^save$/i })).not.toBeInTheDocument();
    expect(within(reviewBar).queryByRole("button", { name: /refresh ai|ai review/i })).not.toBeInTheDocument();
    expect(within(reviewBar).queryByRole("button", { name: /resolved/i })).not.toBeInTheDocument();
    expect(within(reviewBar).queryByLabelText(/assignee/i)).not.toBeInTheDocument();
    expect(within(reviewBar).queryByLabelText(/review summary/i)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /apply as review note/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /use as comment draft/i })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /export/i })).toBeInTheDocument();

    // Ctrl+S shortcut must not trigger a PATCH for viewers
    fireEvent.keyDown(window, { key: "s", ctrlKey: true });
    expect(fetch.mock.calls.filter(([, init]) => init?.method === "PATCH")).toHaveLength(0);

    // Viewer can still read existing comments, but cannot post a new comment
    fireEvent.click(screen.getByRole("button", { name: /toggle comments/i }));
    expect(await screen.findByText("Existing review comment")).toBeInTheDocument();
    expect(screen.queryByLabelText(/add comment/i)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^post$/i })).not.toBeInTheDocument();
  });

  test("shows review, comment, and AI draft controls for editors without a role notice", async () => {
    mockReviewRoleWorkspace("editor");

    renderReviewPanel();

    expect(await screen.findByRole("heading", { name: /review workspace/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^save$/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /refresh ai|ai review/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /apply as review note/i })).toBeInTheDocument();
    expect(screen.queryByRole("note")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /toggle comments/i }));
    expect(screen.getByLabelText(/add comment/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^post$/i })).toBeInTheDocument();
  });

  test("syncs current_user_role from project members into ActiveProjectContext without a redundant getProject call", async () => {
    function ActiveRoleProbe() {
      const { activeProject } = useActiveProject();
      return <span data-testid="active-role-probe">{activeProject?.current_user_role ?? "none"}</span>;
    }

    fetch.mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/api/v1/compare-runs/55")) {
        return Promise.resolve(jsonResponse(buildCompareRunPayload()));
      }
      if (url.endsWith("/api/v1/compare-runs/55/change-items")) {
        return Promise.resolve(jsonResponse(buildQueuePayload()));
      }
      if (url.endsWith("/api/v1/change-items/900")) {
        return Promise.resolve(jsonResponse(buildChangeItemDetailPayload()));
      }
      if (url.endsWith("/api/v1/projects/1/members")) {
        return Promise.resolve(
          jsonResponse({
            data: [
              {
                id: 1,
                project_id: 1,
                user_id: 1,
                role: "viewer",
                joined_at: "2026-03-26T08:00:00Z",
                user_display_name: "Redline Tester",
                user_email: "reviewer@example.com"
              }
            ]
          })
        );
      }
      if (url.includes("/api/v1/auth/my-invitations")) {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      return Promise.reject(new Error(`Unhandled request: ${url}`));
    });

    render(
      <AuthProvider initialSession={session}>
        <ActiveProjectProvider>
          <ActiveRoleProbe />
          <MemoryRouter initialEntries={["/compare-runs/55/review"]}>
            <Routes>
              <Route element={<ReviewPanelPage />} path="/compare-runs/:compareRunId/review" />
            </Routes>
          </MemoryRouter>
        </ActiveProjectProvider>
      </AuthProvider>
    );

    expect(await screen.findByRole("note")).toHaveTextContent(/you have viewer access to this project/i);
    await waitFor(() => {
      expect(screen.getByTestId("active-role-probe")).toHaveTextContent("viewer");
    });
    const projectGetCalls = fetch.mock.calls.filter(([url]) => String(url).endsWith("/api/v1/projects/1"));
    expect(projectGetCalls).toEqual([]);
  });
});
