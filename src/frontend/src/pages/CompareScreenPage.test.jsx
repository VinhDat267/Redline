import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { AuthProvider } from "../auth/AuthContext";
import { ActiveProjectProvider, useActiveProject } from "../context/ActiveProjectContext";
import { encodeId } from "../lib/idCodec";
import { CompareScreenPage } from "./CompareScreenPage";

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

function buildCompareRunPayload(overrides = {}) {
  return {
    data: {
      id: 55,
      compare_version: "v1",
      compare_status: "completed_with_warnings",
      started_at: "2026-03-26T09:05:00Z",
      completed_at: "2026-03-26T09:05:05Z",
      warning_count: 1,
      warnings: ["Table row alignment fell back for body/body-main tbl-0000."],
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
      selected_change_item_id: 900,
      has_ai_review_drafts: false,
      impact_summary_ready: false,
      active_ai_batch_job: null,
      ai_batch_summary: null,
      ...overrides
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

function buildQueuePayload(items = [buildQueueItem()]) {
  return {
    data: items
  };
}

function buildQueuePagePayload(items = [buildQueueItem()], overrides = {}) {
  return {
    data: {
      items,
      total_count: items.length,
      limit: 4,
      offset: 0,
      ...overrides
    }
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
      change_context_json: "{\"block_type\":\"table_row\"}",
      structured_diff_json:
        "{\"changed_columns\":[{\"column_key\":\"title\",\"header_text\":\"Title\",\"old_value\":\"Login\",\"new_value\":\"Secure Login\"}]}",
      ...overrides
    }
  };
}

function renderCompareScreen(path = "/compare-runs/55") {
  return render(
    <AuthProvider initialSession={session}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route element={<CompareScreenPage />} path="/compare-runs/:compareRunId" />
        </Routes>
      </MemoryRouter>
    </AuthProvider>
  );
}

describe("CompareScreenPage", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn());
    window.localStorage.clear();
  });

  afterEach(() => {
    cleanup();
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  test("renders compare queue and selected change from api data", async () => {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);

      if (url.endsWith("/api/v1/compare-runs/55")) {
        return Promise.resolve(jsonResponse(buildCompareRunPayload()));
      }

      if (url.includes("/api/v1/compare-runs/55/change-items")) {
        return Promise.resolve(jsonResponse(buildQueuePagePayload()));
      }

      if (url.endsWith("/api/v1/change-items/900")) {
        return Promise.resolve(jsonResponse(buildChangeItemDetailPayload()));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${init.method || "GET"}`));
    });

    renderCompareScreen();

    expect(await screen.findByRole("heading", { name: /compare workspace/i })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /change queue/i })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /ai review/i })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /run health/i })).toBeInTheDocument();
    /* Version labels are visible */
    expect(await screen.findByText(/v1\.0/)).toBeInTheDocument();
    expect(await screen.findByText(/v1\.1/)).toBeInTheDocument();
    expect((await screen.findAllByText(/modified paragraph in body/i)).length).toBeGreaterThan(0);
    // With InlineDiff, content may be split across diff-token spans, so match flexibly
    expect(await screen.findByText((_, element) => element?.textContent === "The system shall support login.")).toBeInTheDocument();
    expect(await screen.findByText((_, element) => element?.textContent === "The system shall support secure login.")).toBeInTheDocument();
    expect(await screen.findByText(/completed with warnings/i)).toBeInTheDocument();
    expect(await screen.findByText(/title: login/i)).toBeInTheDocument();
    const queueRequest = fetch.mock.calls.find(([requestUrl]) =>
      String(requestUrl).includes("/api/v1/compare-runs/55/change-items")
    );
    expect(String(queueRequest?.[0])).toContain("limit=4");
    expect(String(queueRequest?.[0])).toContain("offset=0");
  });

  test("creates an ai batch job, polls progress, and refreshes the queue when the job completes", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let aiGenerated = false;
    let pollCount = 0;

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/compare-runs/55") && method === "GET") {
        const payload = buildCompareRunPayload({
          active_ai_batch_job: aiGenerated
            ? null
            : null,
          ai_batch_summary: aiGenerated
            ? {
              job_id: 301,
              compare_run_id: 55,
              status: "completed",
              requested_count: 1,
              processed_count: 1,
              generated_count: 1,
              failed_count: 0,
              force_regenerate: false,
              active: false,
              started_at: "2026-04-02T08:10:00Z",
              completed_at: "2026-04-02T08:10:05Z",
              error_message: null
            }
            : null
        });
        payload.data.has_ai_review_drafts = aiGenerated;
        return Promise.resolve(jsonResponse(payload));
      }

      if (url.includes("/api/v1/compare-runs/55/change-items") && method === "GET") {
        const payload = buildQueuePayload();
        if (aiGenerated) {
          payload.data[0].ai_generation_status = "generated";
          payload.data[0].has_ai_review_draft = true;
        }
        return Promise.resolve(jsonResponse(payload));
      }

      if (url.endsWith("/api/v1/change-items/900") && method === "GET") {
        return Promise.resolve(
          jsonResponse(
            buildChangeItemDetailPayload(
              {
                ai_review_draft: aiGenerated
                  ? {
                    id: 77,
                    suggested_assignee_user_id: 1,
                    recommended_review_status: "in_review",
                    explanation: "The new wording increases authentication scope.",
                    risk_level: "medium",
                    draft_comment: "Please confirm the MFA requirement.",
                    suggested_checks: "Run authentication regression tests.",
                    confidence: 0.82,
                    generation_status: "generated",
                    provider_used: "gemini",
                    fallback_used: false,
                    error_message: null,
                    generated_at: "2026-04-02T08:10:00Z"
                  }
                  : null
              }
            )
          )
        );
      }

      if (url.endsWith("/api/v1/compare-runs/55/ai-review-drafts/generate") && method === "POST") {
        return Promise.resolve(
          jsonResponse({
            data: {
              job_id: 301,
              compare_run_id: 55,
              status: "queued",
              requested_count: 1,
              processed_count: 0,
              generated_count: 0,
              failed_count: 0,
              force_regenerate: false,
              active: true,
              started_at: null,
              completed_at: null,
              error_message: null
            }
          })
        );
      }

      if (url.endsWith("/api/v1/ai-batch-jobs/301") && method === "GET") {
        pollCount += 1;
        if (pollCount === 1) {
          return Promise.resolve(
            jsonResponse({
              data: {
                job_id: 301,
                compare_run_id: 55,
                status: "running",
                requested_count: 1,
                processed_count: 0,
                generated_count: 0,
                failed_count: 0,
                force_regenerate: false,
                active: true,
                started_at: "2026-04-02T08:10:00Z",
                completed_at: null,
                error_message: null
              }
            })
          );
        }

        aiGenerated = true;
        return Promise.resolve(
          jsonResponse({
            data: {
              job_id: 301,
              compare_run_id: 55,
              status: "completed",
              requested_count: 1,
              processed_count: 1,
              generated_count: 1,
              failed_count: 0,
              force_regenerate: false,
              active: false,
              started_at: "2026-04-02T08:10:00Z",
              completed_at: "2026-04-02T08:10:05Z",
              error_message: null
            }
          })
        );
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderCompareScreen();

    const generateAiButton = await screen.findByRole("button", { name: /generate ai/i });
    await waitFor(() => expect(generateAiButton).toBeEnabled());
    fireEvent.click(generateAiButton);

    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining("/api/v1/compare-runs/55/ai-review-drafts/generate"),
        expect.objectContaining({
          method: "POST"
        })
      );
    });

    await vi.advanceTimersByTimeAsync(2000);
    await vi.advanceTimersByTimeAsync(2000);

    expect(await screen.findByText(/ai analysis complete/i)).toBeInTheDocument();
    expect(await screen.findByText(/1 \/ 1 processed/i)).toBeInTheDocument();
    expect((await screen.findAllByText(/ai ready/i)).length).toBeGreaterThan(0);
    expect(await screen.findByText(/gemini/i)).toBeInTheDocument();
  });

  test("resumes polling when the compare run already has an active ai batch job", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let aiGenerated = false;

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/compare-runs/55") && method === "GET") {
        return Promise.resolve(
          jsonResponse(
            buildCompareRunPayload({
              active_ai_batch_job: aiGenerated
                ? null
                : {
                  job_id: 301,
                  compare_run_id: 55,
                  status: "running",
                  requested_count: 1,
                  processed_count: 0,
                  generated_count: 0,
                  failed_count: 0,
                  force_regenerate: false,
                  active: true,
                  started_at: "2026-04-02T08:10:00Z",
                  completed_at: null,
                  error_message: null
                },
              ai_batch_summary: aiGenerated
                ? {
                  job_id: 301,
                  compare_run_id: 55,
                  status: "completed",
                  requested_count: 1,
                  processed_count: 1,
                  generated_count: 1,
                  failed_count: 0,
                  force_regenerate: false,
                  active: false,
                  started_at: "2026-04-02T08:10:00Z",
                  completed_at: "2026-04-02T08:10:05Z",
                  error_message: null
                }
                : null,
              has_ai_review_drafts: aiGenerated
            })
          )
        );
      }

      if (url.includes("/api/v1/compare-runs/55/change-items") && method === "GET") {
        const payload = buildQueuePayload();
        if (aiGenerated) {
          payload.data[0].ai_generation_status = "generated";
          payload.data[0].has_ai_review_draft = true;
        } else {
          payload.data[0].ai_generation_status = "pending";
          payload.data[0].has_ai_review_draft = true;
        }
        return Promise.resolve(jsonResponse(payload));
      }

      if (url.endsWith("/api/v1/change-items/900") && method === "GET") {
        return Promise.resolve(
          jsonResponse(
            buildChangeItemDetailPayload(
              {
                ai_review_draft: aiGenerated
                  ? {
                    id: 77,
                    suggested_assignee_user_id: 1,
                    recommended_review_status: "in_review",
                    explanation: "The new wording increases authentication scope.",
                    risk_level: "medium",
                    draft_comment: "Please confirm the MFA requirement.",
                    suggested_checks: "Run authentication regression tests.",
                    confidence: 0.82,
                    generation_status: "generated",
                    provider_used: "gemini",
                    fallback_used: false,
                    error_message: null,
                    generated_at: "2026-04-02T08:10:00Z"
                  }
                  : null
              }
            )
          )
        );
      }

      if (url.endsWith("/api/v1/ai-batch-jobs/301") && method === "GET") {
        aiGenerated = true;
        return Promise.resolve(
          jsonResponse({
            data: {
              job_id: 301,
              compare_run_id: 55,
              status: "completed",
              requested_count: 1,
              processed_count: 1,
              generated_count: 1,
              failed_count: 0,
              force_regenerate: false,
              active: false,
              started_at: "2026-04-02T08:10:00Z",
              completed_at: "2026-04-02T08:10:05Z",
              error_message: null
            }
          })
        );
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderCompareScreen();

    expect(await screen.findByText(/0 \/ 1 processed/i)).toBeInTheDocument();

    await vi.advanceTimersByTimeAsync(2000);

    expect(await screen.findByText(/ai analysis complete/i)).toBeInTheDocument();
    expect((await screen.findAllByText(/ai ready/i)).length).toBeGreaterThan(0);
  });

  test("explains when ai review is limited to a prioritized subset", async () => {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/compare-runs/55") && method === "GET") {
        return Promise.resolve(
          jsonResponse(
            buildCompareRunPayload({
              ai_batch_summary: {
                job_id: 301,
                compare_run_id: 55,
                status: "completed",
                requested_count: 2,
                processed_count: 2,
                generated_count: 2,
                failed_count: 0,
                force_regenerate: false,
                active: false,
                started_at: "2026-04-02T08:10:00Z",
                completed_at: "2026-04-02T08:10:05Z",
                error_message: null
              }
            })
          )
        );
      }

      if (url.includes("/api/v1/compare-runs/55/change-items") && method === "GET") {
        return Promise.resolve(
          jsonResponse(
            buildQueuePayload([
              buildQueueItem(),
              buildQueueItem({ id: 901, change_type: "added", summary: "Added paragraph in body" }),
              buildQueueItem({ id: 902, change_type: "removed", summary: "Removed paragraph in body" })
            ])
          )
        );
      }

      if (url.endsWith("/api/v1/change-items/900") && method === "GET") {
        return Promise.resolve(jsonResponse(buildChangeItemDetailPayload()));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderCompareScreen();

    expect(
      await screen.findByText(
        /ai review is limited to 2 prioritized changes\. full compare contains 3 changes\./i
      )
    ).toBeInTheDocument();
  });

  test("logs out when polling cannot refresh the selected change because the session expired", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let changeDetailRequests = 0;

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/compare-runs/55") && method === "GET") {
        return Promise.resolve(
          jsonResponse(
            buildCompareRunPayload({
              active_ai_batch_job: {
                job_id: 301,
                compare_run_id: 55,
                status: "running",
                requested_count: 2,
                processed_count: 0,
                generated_count: 0,
                failed_count: 0,
                force_regenerate: false,
                active: true,
                started_at: "2026-04-02T08:10:00Z",
                completed_at: null,
                error_message: null
              }
            })
          )
        );
      }

      if (url.includes("/api/v1/compare-runs/55/change-items") && method === "GET") {
        return Promise.resolve(
          jsonResponse(
            buildQueuePayload([
              buildQueueItem({
                ai_generation_status: "pending",
                has_ai_review_draft: true
              })
            ])
          )
        );
      }

      if (url.endsWith("/api/v1/change-items/900") && method === "GET") {
        changeDetailRequests += 1;
        if (changeDetailRequests === 1) {
          return Promise.resolve(jsonResponse(buildChangeItemDetailPayload()));
        }
        return Promise.resolve(jsonResponse({ detail: "Not authenticated" }, 401));
      }

      if (url.endsWith("/api/v1/ai-batch-jobs/301") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: {
              job_id: 301,
              compare_run_id: 55,
              status: "running",
              requested_count: 2,
              processed_count: 1,
              generated_count: 1,
              failed_count: 0,
              force_regenerate: false,
              active: true,
              started_at: "2026-04-02T08:10:00Z",
              completed_at: null,
              error_message: null
            }
          })
        );
      }

      if (url.endsWith("/api/v1/auth/logout") && method === "POST") {
        return Promise.resolve(jsonResponse({ data: { ok: true } }));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderCompareScreen();

    expect(await screen.findByText(/0 \/ 2 processed/i)).toBeInTheDocument();

    await vi.advanceTimersByTimeAsync(2000);

    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining("/api/v1/auth/logout"),
        expect.objectContaining({ method: "POST" })
      );
    });
  });

  test("filters and paginates the compare queue while keeping the selected item visible", async () => {
    const queueItems = [
      buildQueueItem({
        id: 900,
        summary: "Modified paragraph in body",
        review_status: "open",
        ai_generation_status: "not_requested",
        has_ai_review_draft: false
      }),
      buildQueueItem({
        id: 901,
        change_type: "added",
        review_status: "in_review",
        section_title: "Security",
        summary: "Added admin MFA requirement",
        old_content: "",
        new_content: "The system shall enforce MFA for admin users.",
        ai_generation_status: "generated",
        has_ai_review_draft: true,
        sort_key: "0000:000001:00000002"
      }),
      buildQueueItem({
        id: 902,
        change_type: "removed",
        review_status: "resolved",
        section_title: "Appendix",
        summary: "Removed password reset appendix",
        old_content: "Password reset appendix",
        new_content: "",
        ai_generation_status: "failed",
        has_ai_review_draft: true,
        sort_key: "0000:000001:00000003"
      }),
      buildQueueItem({
        id: 903,
        change_type: "modified",
        review_status: "open",
        section_title: "Audit",
        summary: "Modified audit logging requirement",
        old_content: "Keep audit logs for 90 days.",
        new_content: "Keep audit logs for 180 days.",
        ai_generation_status: "pending",
        has_ai_review_draft: true,
        sort_key: "0000:000001:00000004"
      }),
      buildQueueItem({
        id: 904,
        change_type: "added",
        review_status: "open",
        section_title: "Sessions",
        summary: "Added session timeout policy",
        old_content: "",
        new_content: "Idle sessions expire after 15 minutes.",
        ai_generation_status: "generated",
        has_ai_review_draft: true,
        sort_key: "0000:000001:00000005"
      }),
      buildQueueItem({
        id: 905,
        change_type: "modified",
        review_status: "resolved",
        section_title: "Retention",
        summary: "Modified data retention window",
        old_content: "Retain records for 3 years.",
        new_content: "Retain records for 5 years.",
        ai_generation_status: "not_requested",
        has_ai_review_draft: false,
        sort_key: "0000:000001:00000006"
      })
    ];

    const changeDetailsById = new Map(
      queueItems.map((item) => [
        item.id,
        buildChangeItemDetailPayload({
          ...item,
          change_context_json: JSON.stringify({ block_type: "paragraph" })
        })
      ])
    );

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);

      if (url.endsWith("/api/v1/compare-runs/55")) {
        return Promise.resolve(
          jsonResponse(
            buildCompareRunPayload({
              summary: {
                total_changes: queueItems.length,
                added: 2,
                removed: 1,
                modified: 3
              },
              selected_change_item_id: 904
            })
          )
        );
      }

      if (url.includes("/api/v1/compare-runs/55/change-items")) {
        const requestUrl = new URL(url, "http://localhost");
        const params = requestUrl.searchParams;
        const search = String(params.get("search") ?? "").toLowerCase();
        const changeType = params.get("change_type");
        const reviewStatus = params.get("review_status");
        const aiStatus = params.get("ai_status");
        const limit = Number(params.get("limit") ?? 4);
        const offset = Number(params.get("offset") ?? 0);
        const filteredItems = queueItems.filter((item) => {
          const haystack = [
            item.section_title,
            item.surface_key,
            item.summary,
            item.old_content,
            item.new_content
          ].filter(Boolean).join(" ").toLowerCase();
          return (
            (!search || haystack.includes(search)) &&
            (!changeType || item.change_type === changeType) &&
            (!reviewStatus || item.review_status === reviewStatus) &&
            (!aiStatus || item.ai_generation_status === aiStatus)
          );
        });
        return Promise.resolve(
          jsonResponse(
            buildQueuePagePayload(
              filteredItems.slice(offset, offset + limit),
              {
                total_count: filteredItems.length,
                limit,
                offset
              }
            )
          )
        );
      }

      const changeItemMatch = url.match(/\/api\/v1\/change-items\/(\d+)$/);
      if (changeItemMatch) {
        const changeItemId = Number(changeItemMatch[1]);
        return Promise.resolve(jsonResponse(changeDetailsById.get(changeItemId)));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${init.method || "GET"}`));
    });

    renderCompareScreen("/compare-runs/55?page=2&change=904");

    const queueSection = (await screen.findByRole("heading", { name: /change queue/i })).closest("section");
    expect(queueSection).not.toBeNull();
    expect(within(queueSection).getByLabelText(/search queue/i)).toBeInTheDocument();
    expect(within(queueSection).getByRole("button", { name: /filter added changes/i })).toHaveTextContent("+");
    expect(within(queueSection).getByRole("button", { name: /filter modified changes/i })).toHaveTextContent("~");
    expect(within(queueSection).getByRole("button", { name: /filter removed changes/i })).toHaveTextContent("−");
    expect(await within(queueSection).findByText(/page 2 of 2/i)).toBeInTheDocument();
    expect(within(queueSection).getByRole("button", { name: /added session timeout policy/i })).toBeInTheDocument();
    expect(within(queueSection).queryByRole("button", { name: /modified paragraph in body/i })).not.toBeInTheDocument();

    fireEvent.click(within(queueSection).getByRole("button", { name: /previous page/i }));

    await waitFor(() => {
      expect(within(queueSection).getByText(/page 1 of 2/i)).toBeInTheDocument();
    });
    // The page label updates before the page's items arrive.
    expect(await within(queueSection).findByRole("button", { name: /modified paragraph in body/i })).toBeInTheDocument();
    expect(within(queueSection).queryByRole("button", { name: /added session timeout policy/i })).not.toBeInTheDocument();

    fireEvent.change(within(queueSection).getByLabelText(/search queue/i), {
      target: { value: "session" }
    });

    await waitFor(() => {
      expect(within(queueSection).getByText(/1 item/i)).toBeInTheDocument();
    });
    expect(within(queueSection).getByRole("button", { name: /added session timeout policy/i })).toBeInTheDocument();

    fireEvent.change(within(queueSection).getByLabelText(/search queue/i), {
      target: { value: "" }
    });
    fireEvent.change(within(queueSection).getByLabelText(/change type/i), {
      target: { value: "removed" }
    });
    fireEvent.change(within(queueSection).getByLabelText(/review status/i), {
      target: { value: "resolved" }
    });
    fireEvent.change(within(queueSection).getByLabelText(/ai status/i), {
      target: { value: "failed" }
    });

    await waitFor(() => {
      expect(within(queueSection).getByRole("button", { name: /removed password reset appendix/i })).toBeInTheDocument();
    });
    expect(within(queueSection).queryByRole("button", { name: /modified data retention window/i })).not.toBeInTheDocument();
  });

  test("rejects invalid comparison run ID without making API calls", async () => {
    renderCompareScreen("/compare-runs/foobar?change=900");

    expect(await screen.findByText(/invalid comparison run id/i)).toBeInTheDocument();
    const resourceCalls = fetch.mock.calls.filter(([url]) => !String(url).includes("/api/v1/auth/my-invitations"));
    expect(resourceCalls).toEqual([]);
    const compareRunLinks = screen
      .queryAllByRole("link")
      .filter((link) => (link.getAttribute("href") || "").includes("/compare-runs/"));
    expect(compareRunLinks).toEqual([]);
  });

  test("syncs ActiveProjectContext when deep-linking directly to compare workspace", async () => {
    function ActiveProjectProbe() {
      const { activeProject } = useActiveProject();
      return <span data-testid="active-project-probe">{activeProject ? `${activeProject.id}:${activeProject.name}` : "none"}</span>;
    }

    fetch.mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/api/v1/compare-runs/55")) {
        const payload = buildCompareRunPayload();
        payload.data.document.project_id = 11;
        return Promise.resolve(jsonResponse(payload));
      }
      if (url.includes("/api/v1/compare-runs/55/change-items")) {
        return Promise.resolve(jsonResponse(buildQueuePagePayload()));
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
          <MemoryRouter initialEntries={["/compare-runs/55"]}>
            <Routes>
              <Route element={<CompareScreenPage />} path="/compare-runs/:compareRunId" />
            </Routes>
          </MemoryRouter>
        </ActiveProjectProvider>
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByTestId("active-project-probe")).toHaveTextContent("11:Project #11");
    });
  });

  test("does not refetch compare run or queue when clicking another item on the current queue page", async () => {
    const queueItems = [
      buildQueueItem({
        id: 900,
        summary: "Modified paragraph in body",
        old_content: "Original paragraph.",
        new_content: "Updated paragraph."
      }),
      buildQueueItem({
        id: 901,
        change_type: "added",
        section_title: "Security",
        summary: "Added admin MFA requirement",
        old_content: "",
        new_content: "The system shall enforce MFA for admin users.",
        sort_key: "0000:000001:00000002"
      })
    ];

    fetch.mockImplementation((input) => {
      const url = String(input);

      if (url.endsWith("/api/v1/compare-runs/55")) {
        return Promise.resolve(
          jsonResponse(
            buildCompareRunPayload({
              summary: { total_changes: 2, added: 1, removed: 0, modified: 1 },
              selected_change_item_id: 900
            })
          )
        );
      }

      if (url.includes("/api/v1/compare-runs/55/change-items")) {
        return Promise.resolve(jsonResponse(buildQueuePagePayload(queueItems)));
      }

      if (url.endsWith("/api/v1/change-items/900")) {
        return Promise.resolve(jsonResponse(buildChangeItemDetailPayload(queueItems[0])));
      }

      if (url.endsWith("/api/v1/change-items/901")) {
        return Promise.resolve(jsonResponse(buildChangeItemDetailPayload(queueItems[1])));
      }

      return Promise.reject(new Error(`Unhandled request: ${url}`));
    });

    renderCompareScreen("/compare-runs/55");

    expect(await screen.findByText((_, el) => el?.textContent === "Updated paragraph.")).toBeInTheDocument();

    const compareRunCallsBefore = fetch.mock.calls.filter(([url]) =>
      String(url).endsWith("/api/v1/compare-runs/55")
    ).length;
    const queueCallsBefore = fetch.mock.calls.filter(([url]) =>
      String(url).includes("/api/v1/compare-runs/55/change-items")
    ).length;

    fireEvent.click(screen.getByRole("button", { name: /added admin mfa requirement/i }));

    expect(
      await screen.findByText((_, el) => el?.textContent === "The system shall enforce MFA for admin users.")
    ).toBeInTheDocument();

    const compareRunCallsAfter = fetch.mock.calls.filter(([url]) =>
      String(url).endsWith("/api/v1/compare-runs/55")
    ).length;
    const queueCallsAfter = fetch.mock.calls.filter(([url]) =>
      String(url).includes("/api/v1/compare-runs/55/change-items")
    ).length;

    expect(compareRunCallsAfter).toBe(compareRunCallsBefore);
    expect(queueCallsAfter).toBe(queueCallsBefore);
    expect(
      fetch.mock.calls.filter(([url]) => String(url).endsWith("/api/v1/change-items/901")).length
    ).toBe(1);
  });

  test("clamps pageStartIndex to valid page when filters shrink queueTotalCount below requested page", async () => {
    const matchingItem = buildQueueItem({
      id: 904,
      change_type: "added",
      section_title: "Sessions",
      summary: "Added session timeout policy",
      old_content: "",
      new_content: "Idle sessions expire after 15 minutes."
    });

    fetch.mockImplementation((input) => {
      const url = String(input);

      if (url.endsWith("/api/v1/compare-runs/55")) {
        return Promise.resolve(
          jsonResponse(
            buildCompareRunPayload({
              summary: { total_changes: 6, added: 2, removed: 1, modified: 3 },
              selected_change_item_id: 900
            })
          )
        );
      }

      if (url.includes("/api/v1/compare-runs/55/change-items")) {
        const requestUrl = new URL(url, "http://localhost");
        const offset = Number(requestUrl.searchParams.get("offset") ?? 0);
        const limit = Number(requestUrl.searchParams.get("limit") ?? 4);
        const filtered = [matchingItem];
        return Promise.resolve(
          jsonResponse(
            buildQueuePagePayload(filtered.slice(offset, offset + limit), {
              total_count: filtered.length,
              limit,
              offset
            })
          )
        );
      }

      if (url.endsWith("/api/v1/change-items/904")) {
        return Promise.resolve(jsonResponse(buildChangeItemDetailPayload(matchingItem)));
      }

      return Promise.reject(new Error(`Unhandled request: ${url}`));
    });

    renderCompareScreen("/compare-runs/55?page=2&search=session");

    expect(
      await screen.findByRole("button", { name: /added session timeout policy/i })
    ).toBeInTheDocument();
  });

  test("locates off-page deep-linked change respecting active filters", async () => {
    const allItems = [
      buildQueueItem({ id: 900, change_type: "modified", summary: "Mod 1" }),
      buildQueueItem({ id: 901, change_type: "added", summary: "Add 1", sort_key: "02" }),
      buildQueueItem({ id: 902, change_type: "added", summary: "Add 2", sort_key: "03" }),
      buildQueueItem({ id: 903, change_type: "added", summary: "Add 3", sort_key: "04" }),
      buildQueueItem({ id: 904, change_type: "added", summary: "Add 4", sort_key: "05" }),
      buildQueueItem({ id: 905, change_type: "added", summary: "Add 5 target", sort_key: "06" })
    ];

    fetch.mockImplementation((input) => {
      const url = String(input);

      if (url.endsWith("/api/v1/compare-runs/55")) {
        return Promise.resolve(
          jsonResponse(
            buildCompareRunPayload({
              summary: { total_changes: allItems.length, added: 5, removed: 0, modified: 1 },
              selected_change_item_id: 900
            })
          )
        );
      }

      if (url.includes("/api/v1/compare-runs/55/change-items")) {
        const requestUrl = new URL(url, "http://localhost");
        const params = requestUrl.searchParams;
        const changeType = params.get("change_type");
        const filtered = changeType ? allItems.filter((item) => item.change_type === changeType) : allItems;
        if (!params.has("limit")) {
          return Promise.resolve(jsonResponse(buildQueuePayload(filtered)));
        }
        const limit = Number(params.get("limit"));
        const offset = Number(params.get("offset") ?? 0);
        return Promise.resolve(
          jsonResponse(
            buildQueuePagePayload(filtered.slice(offset, offset + limit), {
              total_count: filtered.length,
              limit,
              offset
            })
          )
        );
      }

      const match = url.match(/\/api\/v1\/change-items\/(\d+)$/);
      if (match) {
        const id = Number(match[1]);
        const item = allItems.find((i) => i.id === id) ?? allItems[0];
        return Promise.resolve(jsonResponse(buildChangeItemDetailPayload(item)));
      }

      return Promise.reject(new Error(`Unhandled request: ${url}`));
    });

    // Item 905 is at index 4 (page 2) under changeType=added, and would also be index 5 (page 2) unfiltered;
    // What makes this test prove active filter forwarding is asserting change_type=added on the lookup call!
    renderCompareScreen("/compare-runs/55?changeType=added&change=905");

    expect(await screen.findByRole("button", { name: /add 5 target/i })).toBeInTheDocument();
    expect(screen.getByText(/page 2 of 2/i)).toBeInTheDocument();

    const lookupCall = fetch.mock.calls.find(([url]) => {
      const u = String(url);
      return u.includes("/api/v1/compare-runs/55/change-items") && !u.includes("limit=");
    });
    expect(lookupCall).toBeTruthy();
    expect(String(lookupCall[0])).toContain("change_type=added");
  });

  test("fetches offset=4 directly without transient offset=0 clamping on filter and run transitions to ?page=2", async () => {
    const run55Items = [
      buildQueueItem({ id: 900, summary: "Rare match", sort_key: "01" }),
      buildQueueItem({ id: 901, summary: "Common item 2", sort_key: "02" }),
      buildQueueItem({ id: 902, summary: "Common item 3", sort_key: "03" }),
      buildQueueItem({ id: 903, summary: "Common item 4", sort_key: "04" }),
      buildQueueItem({ id: 904, summary: "Common item 5", sort_key: "05" }),
      buildQueueItem({ id: 905, summary: "Common item 6", sort_key: "06" })
    ];
    const run56Items = [
      buildQueueItem({ id: 950, compare_run_id: 56, summary: "Run 56 item 1", sort_key: "01" }),
      buildQueueItem({ id: 951, compare_run_id: 56, summary: "Run 56 item 2", sort_key: "02" }),
      buildQueueItem({ id: 952, compare_run_id: 56, summary: "Run 56 item 3", sort_key: "03" }),
      buildQueueItem({ id: 953, compare_run_id: 56, summary: "Run 56 item 4", sort_key: "04" }),
      buildQueueItem({ id: 954, compare_run_id: 56, summary: "Run 56 page 2 item", sort_key: "05" }),
      buildQueueItem({ id: 955, compare_run_id: 56, summary: "Run 56 item 6", sort_key: "06" })
    ];

    function NavigationHarness() {
      const navigate = useNavigate();
      return (
        <div>
          <button type="button" onClick={() => navigate("/compare-runs/55?page=2")}>
            Clear filter to page 2
          </button>
          <button type="button" onClick={() => navigate("/compare-runs/56?page=2")}>
            Switch to run 56 page 2
          </button>
        </div>
      );
    }

    fetch.mockImplementation((input) => {
      const url = String(input);

      if (url.endsWith("/api/v1/compare-runs/55")) {
        return Promise.resolve(
          jsonResponse(
            buildCompareRunPayload({
              id: 55,
              summary: { total_changes: 6, added: 0, removed: 0, modified: 6 },
              selected_change_item_id: 900
            })
          )
        );
      }

      if (url.endsWith("/api/v1/compare-runs/56")) {
        return Promise.resolve(
          jsonResponse(
            buildCompareRunPayload({
              id: 56,
              summary: { total_changes: 6, added: 0, removed: 0, modified: 6 },
              selected_change_item_id: 950
            })
          )
        );
      }

      if (url.includes("/api/v1/compare-runs/55/change-items")) {
        const requestUrl = new URL(url, "http://localhost");
        const search = requestUrl.searchParams.get("search") ?? "";
        const limit = Number(requestUrl.searchParams.get("limit") ?? 4);
        const offset = Number(requestUrl.searchParams.get("offset") ?? 0);
        const filtered = search === "rare" ? [run55Items[0]] : run55Items;
        return Promise.resolve(
          jsonResponse(
            buildQueuePagePayload(filtered.slice(offset, offset + limit), {
              total_count: filtered.length,
              limit,
              offset
            })
          )
        );
      }

      if (url.includes("/api/v1/compare-runs/56/change-items")) {
        const requestUrl = new URL(url, "http://localhost");
        const limit = Number(requestUrl.searchParams.get("limit") ?? 4);
        const offset = Number(requestUrl.searchParams.get("offset") ?? 0);
        return Promise.resolve(
          jsonResponse(
            buildQueuePagePayload(run56Items.slice(offset, offset + limit), {
              total_count: run56Items.length,
              limit,
              offset
            })
          )
        );
      }

      const match = url.match(/\/api\/v1\/change-items\/(\d+)$/);
      if (match) {
        const id = Number(match[1]);
        const item = [...run55Items, ...run56Items].find((entry) => entry.id === id) ?? run55Items[0];
        return Promise.resolve(jsonResponse(buildChangeItemDetailPayload(item)));
      }

      return Promise.reject(new Error(`Unhandled request: ${url}`));
    });

    render(
      <AuthProvider initialSession={session}>
        <MemoryRouter initialEntries={["/compare-runs/55?search=rare"]}>
          <NavigationHarness />
          <Routes>
            <Route element={<CompareScreenPage />} path="/compare-runs/:compareRunId" />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    );

    expect(await screen.findByRole("button", { name: /rare match/i })).toBeInTheDocument();

    const callsBeforeFilterTransition = fetch.mock.calls.length;
    fireEvent.click(screen.getByRole("button", { name: /clear filter to page 2/i }));

    expect(await screen.findByRole("button", { name: /common item 5/i })).toBeInTheDocument();
    expect(screen.getByText(/page 2 of 2/i)).toBeInTheDocument();

    const filterTransitionQueueOffsets = fetch.mock.calls
      .slice(callsBeforeFilterTransition)
      .filter(([u]) => String(u).includes("/api/v1/compare-runs/55/change-items"))
      .map(([u]) => new URL(String(u), "http://localhost").searchParams.get("offset"));
    expect(filterTransitionQueueOffsets).toEqual(["4"]);

    // Navigate back to a 1-item filter first, then switch compareRunId to 56?page=2
    fireEvent.click(screen.getByRole("button", { name: /clear filter to page 2/i }));
    const searchInput = screen.getByRole("searchbox", { name: /search queue/i });
    fireEvent.change(searchInput, { target: { value: "rare" } });
    expect(await screen.findByRole("button", { name: /rare match/i })).toBeInTheDocument();

    const callsBeforeRunTransition = fetch.mock.calls.length;
    fireEvent.click(screen.getByRole("button", { name: /switch to run 56 page 2/i }));

    expect(await screen.findByRole("button", { name: /run 56 page 2 item/i })).toBeInTheDocument();
    expect(screen.getByText(/page 2 of 2/i)).toBeInTheDocument();

    const runTransitionQueueOffsets = fetch.mock.calls
      .slice(callsBeforeRunTransition)
      .filter(([u]) => String(u).includes("/api/v1/compare-runs/56/change-items"))
      .map(([u]) => new URL(String(u), "http://localhost").searchParams.get("offset"));
    expect(runTransitionQueueOffsets).toEqual(["4"]);
  });

  test("does not reload compare workspace on 30s invitation poll ticks", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let pollCalls = 0;

    fetch.mockImplementation((input) => {
      const url = String(input);

      if (url.includes("/api/v1/auth/my-invitations")) {
        pollCalls += 1;
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      if (url.endsWith("/api/v1/compare-runs/55")) {
        return Promise.resolve(jsonResponse(buildCompareRunPayload()));
      }
      if (url.includes("/api/v1/compare-runs/55/change-items")) {
        return Promise.resolve(jsonResponse(buildQueuePagePayload()));
      }
      if (url.endsWith("/api/v1/change-items/900")) {
        return Promise.resolve(jsonResponse(buildChangeItemDetailPayload()));
      }
      return Promise.reject(new Error(`Unhandled request: ${url}`));
    });

    renderCompareScreen();
    expect(await screen.findByRole("heading", { name: /compare workspace/i })).toBeInTheDocument();

    const compareRunCallsBefore = fetch.mock.calls.filter(([u]) =>
      String(u).endsWith("/api/v1/compare-runs/55")
    ).length;

    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });

    expect(pollCalls).toBeGreaterThanOrEqual(2);
    expect(
      fetch.mock.calls.filter(([u]) => String(u).endsWith("/api/v1/compare-runs/55")).length
    ).toBe(compareRunCallsBefore);
  });

  test("encodes the ?change= query parameter with encodeId when selecting items via click or keyboard", async () => {
    const queueItems = [
      buildQueueItem({ id: 900, summary: "First clause change" }),
      buildQueueItem({ id: 901, summary: "Second clause change" })
    ];

    fetch.mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/api/v1/compare-runs/55")) {
        return Promise.resolve(jsonResponse(buildCompareRunPayload({ selected_change_item_id: 900 })));
      }
      if (url.includes("/api/v1/compare-runs/55/change-items")) {
        return Promise.resolve(jsonResponse(buildQueuePagePayload(queueItems)));
      }
      if (url.endsWith("/api/v1/change-items/900")) {
        return Promise.resolve(jsonResponse(buildChangeItemDetailPayload(queueItems[0])));
      }
      if (url.endsWith("/api/v1/change-items/901")) {
        return Promise.resolve(jsonResponse(buildChangeItemDetailPayload(queueItems[1])));
      }
      return Promise.reject(new Error(`Unhandled request: ${url}`));
    });

    function SearchProbe() {
      const location = useLocation();
      return <span data-testid="search-probe">{location.search}</span>;
    }

    render(
      <AuthProvider initialSession={session}>
        <MemoryRouter initialEntries={["/compare-runs/55"]}>
          <SearchProbe />
          <Routes>
            <Route element={<CompareScreenPage />} path="/compare-runs/:compareRunId" />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    );

    const secondBtn = await screen.findByRole("button", { name: /second clause change/i });
    fireEvent.click(secondBtn);

    await waitFor(() => {
      const params = new URLSearchParams(screen.getByTestId("search-probe").textContent || "");
      expect(params.get("change")).toBe(encodeId(901));
    });

    fireEvent.keyDown(window, { key: "k" });

    await waitFor(() => {
      const params = new URLSearchParams(screen.getByTestId("search-probe").textContent || "");
      expect(params.get("change")).toBe(encodeId(900));
    });
  });

  test("uses J for next and K for previous while ignoring modifier keys and editable elements", async () => {
    const queueItems = [
      buildQueueItem({ id: 900, summary: "First clause change" }),
      buildQueueItem({ id: 901, summary: "Second clause change" })
    ];

    fetch.mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/api/v1/compare-runs/55")) {
        return Promise.resolve(jsonResponse(buildCompareRunPayload({ selected_change_item_id: 900 })));
      }
      if (url.includes("/api/v1/compare-runs/55/change-items")) {
        return Promise.resolve(jsonResponse(buildQueuePagePayload(queueItems)));
      }
      if (url.endsWith("/api/v1/change-items/900")) {
        return Promise.resolve(jsonResponse(buildChangeItemDetailPayload(queueItems[0])));
      }
      if (url.endsWith("/api/v1/change-items/901")) {
        return Promise.resolve(jsonResponse(buildChangeItemDetailPayload(queueItems[1])));
      }
      return Promise.reject(new Error(`Unhandled request: ${url}`));
    });

    function SearchProbe() {
      const location = useLocation();
      return <span data-testid="search-probe">{location.search}</span>;
    }

    render(
      <AuthProvider initialSession={session}>
        <MemoryRouter initialEntries={["/compare-runs/55"]}>
          <SearchProbe />
          <div data-testid="editable-div" contentEditable suppressContentEditableWarning>
            note
          </div>
          <Routes>
            <Route element={<CompareScreenPage />} path="/compare-runs/:compareRunId" />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    );

    expect(await screen.findByRole("heading", { name: /compare workspace/i })).toBeInTheDocument();

    // Modifier keys must be ignored
    fireEvent.keyDown(window, { key: "j", ctrlKey: true });
    fireEvent.keyDown(window, { key: "j", metaKey: true });
    fireEvent.keyDown(window, { key: "j", altKey: true });
    expect(screen.getByTestId("search-probe")).toHaveTextContent("");

    // Focus inside input or contentEditable must be ignored
    const searchInput = screen.getByRole("searchbox", { name: /search queue/i });
    searchInput.focus();
    fireEvent.keyDown(searchInput, { key: "j" });
    expect(screen.getByTestId("search-probe")).toHaveTextContent("");
    searchInput.blur();

    const editable = screen.getByTestId("editable-div");
    fireEvent.keyDown(editable, { key: "j" });
    expect(screen.getByTestId("search-probe")).toHaveTextContent("");

    // Plain J moves to next (901), plain K moves back to previous (900)
    fireEvent.keyDown(window, { key: "j" });
    await waitFor(() => {
      const params = new URLSearchParams(screen.getByTestId("search-probe").textContent || "");
      expect(params.get("change")).toBe(encodeId(901));
    });

    fireEvent.keyDown(window, { key: "k" });
    await waitFor(() => {
      const params = new URLSearchParams(screen.getByTestId("search-probe").textContent || "");
      expect(params.get("change")).toBe(encodeId(900));
    });
  });

  function mockCompareRoleWorkspace(role) {
    fetch.mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/api/v1/projects/1")) {
        return Promise.resolve(
          jsonResponse({ data: { id: 1, name: "Alpha Project", current_user_role: role } })
        );
      }
      if (url.endsWith("/api/v1/compare-runs/55")) {
        return Promise.resolve(jsonResponse(buildCompareRunPayload()));
      }
      if (url.includes("/api/v1/compare-runs/55/change-items")) {
        return Promise.resolve(jsonResponse(buildQueuePagePayload()));
      }
      if (url.endsWith("/api/v1/change-items/900")) {
        return Promise.resolve(jsonResponse(buildChangeItemDetailPayload()));
      }
      return Promise.reject(new Error(`Unhandled request: ${url}`));
    });
  }

  test("hides re-run and AI generation actions from viewers while keeping Export visible", async () => {
    mockCompareRoleWorkspace("viewer");

    renderCompareScreen();

    expect(await screen.findByRole("heading", { name: /compare workspace/i })).toBeInTheDocument();
    expect(await screen.findByRole("note")).toHaveTextContent(/you have viewer access to this project/i);
    expect(screen.queryByRole("button", { name: /re-run/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /generate ai/i })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /export/i })).toBeInTheDocument();
  });

  test("hides re-run from reviewers while keeping Generate AI visible, and shows all actions for editors", async () => {
    mockCompareRoleWorkspace("reviewer");

    renderCompareScreen();

    expect(await screen.findByRole("heading", { name: /compare workspace/i })).toBeInTheDocument();
    expect(await screen.findByRole("note")).toHaveTextContent(/you have reviewer access to this project/i);
    expect(screen.queryByRole("button", { name: /re-run/i })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^generate ai$/i })).toBeInTheDocument();

    cleanup();
    mockCompareRoleWorkspace("editor");
    renderCompareScreen();

    expect(await screen.findByRole("heading", { name: /compare workspace/i })).toBeInTheDocument();
    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining("/api/v1/projects/1"),
        expect.anything()
      );
    });
    expect(screen.getByRole("button", { name: /re-run/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^generate ai$/i })).toBeInTheDocument();
    expect(screen.queryByRole("note")).not.toBeInTheDocument();
  });

  test("renders contract header link, clause stepper, structured field diff table, and traceability discussion strip", async () => {
    const queueItems = [
      buildQueueItem({ id: 900, summary: "First clause change" }),
      buildQueueItem({ id: 901, summary: "Second clause change", section_title: "Security", sort_key: "0002" })
    ];

    const detail900 = buildChangeItemDetailPayload({
      assignee_display_name: "Đạt Vinh",
      linked_requirements: [
        { requirement_id: 12, requirement_code: "OBL-LIA-007", title: "12-month minimum cap", link_type: "violates", mapped_test_cases: [] }
      ],
      impacted_tests: [
        { test_case_id: 41, test_case_code: "CHK-LEGAL-04", title: "Verify gross negligence carve-out", priority: "high", status: "open" }
      ],
      comments: [
        { id: 1, author_user_id: 1, author_display_name: "Đạt Vinh", content: "Escalate before signing.", created_at: "2026-12-16T09:20:00Z" }
      ]
    });

    fetch.mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/api/v1/compare-runs/55")) {
        return Promise.resolve(
          jsonResponse(
            buildCompareRunPayload({
              summary: { total_changes: 2, added: 0, removed: 0, modified: 2 },
              selected_change_item_id: 900
            })
          )
        );
      }
      if (url.includes("/api/v1/compare-runs/55/change-items")) {
        return Promise.resolve(jsonResponse(buildQueuePagePayload(queueItems)));
      }
      if (url.endsWith("/api/v1/change-items/900")) {
        return Promise.resolve(jsonResponse(detail900));
      }
      if (url.endsWith("/api/v1/change-items/901")) {
        return Promise.resolve(jsonResponse(buildChangeItemDetailPayload(queueItems[1])));
      }
      return Promise.reject(new Error(`Unhandled request: ${url}`));
    });

    function SearchProbe() {
      const location = useLocation();
      return <span data-testid="search-probe">{location.search}</span>;
    }

    render(
      <AuthProvider initialSession={session}>
        <MemoryRouter initialEntries={["/compare-runs/55"]}>
          <SearchProbe />
          <Routes>
            <Route element={<CompareScreenPage />} path="/compare-runs/:compareRunId" />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    );

    const backLink = await screen.findByRole("link", { name: /back to contract/i });
    expect(backLink.getAttribute("href")).toBe(`/contracts/${encodeId(10)}`);
    expect(screen.getByText("Software Requirements Specification")).toBeInTheDocument();

    // Structured field diff table renders visual columns while keeping accessible summary text
    const fieldTable = await screen.findByRole("table", { name: /row-level diff/i });
    expect(within(fieldTable).getByText("Baseline")).toBeInTheDocument();
    expect(within(fieldTable).getByText("Updated")).toBeInTheDocument();
    expect(screen.getByText(/title: login/i)).toBeInTheDocument();

    // Traceability & discussion strip surfaces linked obligations, impacted tests, and latest comment
    expect(screen.getByText("OBL-LIA-007")).toBeInTheDocument();
    expect(screen.getByText("CHK-LEGAL-04")).toBeInTheDocument();
    expect(screen.getByText(/escalate before signing\./i)).toBeInTheDocument();

    // Inline clause stepper advances to item 901
    fireEvent.click(screen.getByRole("button", { name: /next clause change/i }));
    await waitFor(() => {
      const params = new URLSearchParams(screen.getByTestId("search-probe").textContent || "");
      expect(params.get("change")).toBe(encodeId(901));
    });
  });

  test("renders AI Review risk pill, confidence percent, suggested checks, and copies suggested redline", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true
    });

    fetch.mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/api/v1/compare-runs/55")) {
        return Promise.resolve(jsonResponse(buildCompareRunPayload()));
      }
      if (url.includes("/api/v1/compare-runs/55/change-items")) {
        return Promise.resolve(jsonResponse(buildQueuePagePayload()));
      }
      if (url.endsWith("/api/v1/change-items/900")) {
        return Promise.resolve(
          jsonResponse(
            buildChangeItemDetailPayload({
              ai_review_draft: {
                id: 77,
                recommended_review_status: "in_review",
                explanation: "Cap halved from 12 to 6 months.",
                risk_level: "high",
                draft_comment: "Restore 12-month cap.",
                suggested_checks: "Verify against cyber liability policy.",
                confidence: 0.93,
                generation_status: "generated",
                provider_used: "gemini",
                fallback_used: false,
                error_message: null
              }
            })
          )
        );
      }
      return Promise.reject(new Error(`Unhandled request: ${url}`));
    });

    renderCompareScreen();

    expect(await screen.findByText("High risk")).toBeInTheDocument();
    expect(screen.getByText("93%")).toBeInTheDocument();
    expect(screen.getByText("Verify against cyber liability policy.")).toBeInTheDocument();

    const copyBtn = screen.getByRole("button", { name: /copy redline/i });
    fireEvent.click(copyBtn);

    await waitFor(() => {
      expect(writeText).toHaveBeenCalledWith("Restore 12-month cap.");
    });
    expect(await screen.findByText(/copied/i)).toBeInTheDocument();
  });
});
