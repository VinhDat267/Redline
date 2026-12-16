import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { AuthProvider } from "../auth/AuthContext";
import { ActiveProjectProvider, useActiveProject } from "../context/ActiveProjectContext";
import { encodeId } from "../lib/idCodec";
import { ParserWorkspacePage } from "./ParserWorkspacePage";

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

function renderParserWorkspace(path = "/documents/10/parser") {
  return render(
    <AuthProvider initialSession={session}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route element={<ParserWorkspacePage />} path="/documents/:documentId/parser" />
          <Route element={<ParserWorkspacePage />} path="/contracts/:contractId/parser" />
        </Routes>
      </MemoryRouter>
    </AuthProvider>
  );
}

function buildParsedWorkspacePayload() {
  const parsedSnapshot = JSON.stringify({
    parser_version: "v1",
    counts_by_surface_type: {
      body: 1,
      header: 1
    },
    warnings: ["Normalized PAGE field in header-section-1-default"],
    warning_count: 1
  });

  return {
    data: {
      document: {
        id: 10,
        project_id: 1,
        title: "Software Requirements Specification",
        document_type: "SRS",
        description: "Primary review document."
      },
      versions: [
        {
          id: 101,
          document_id: 10,
          version_label: "v1.0",
          file_name: "srs-v1.0.docx",
          file_path: "uploads/document-10/srs-v1.0.docx",
          parse_status: "parsed_with_warnings",
          active_parse_run_id: 301,
          parsed_snapshot: parsedSnapshot,
          uploaded_at: "2026-03-26T08:00:00Z",
          notes: "Ready for parser review",
          uploaded_by_display_name: "Redline Tester",
          warning_count: 1,
          parser_version: "v1"
        },
        {
          id: 102,
          document_id: 10,
          version_label: "v1.1",
          file_name: "srs-v1.1.docx",
          file_path: "uploads/document-10/srs-v1.1.docx",
          parse_status: "parsed",
          active_parse_run_id: 302,
          parsed_snapshot: parsedSnapshot,
          uploaded_at: "2026-03-26T09:00:00Z",
          notes: "Ready for compare",
          uploaded_by_display_name: "Redline Tester",
          warning_count: 0,
          parser_version: "v1"
        }
      ],
      selected_version: {
        id: 101,
        document_id: 10,
        version_label: "v1.0",
        file_name: "srs-v1.0.docx",
        file_path: "uploads/document-10/srs-v1.0.docx",
        parse_status: "parsed_with_warnings",
        active_parse_run_id: 301,
        parsed_snapshot: parsedSnapshot,
        uploaded_at: "2026-03-26T08:00:00Z",
        notes: "Ready for parser review",
        uploaded_by_display_name: "Redline Tester",
        warning_count: 1,
        parser_version: "v1"
      },
      parse_run: {
        id: 301,
        document_version_id: 101,
        parser_version: "v1",
        status: "parsed_with_warnings",
        started_at: "2026-03-26T08:00:00Z",
        completed_at: "2026-03-26T08:02:00Z",
        warning_count: 1,
        error_message: null
      },
      summary: {
        total_surfaces: 2,
        total_blocks: 5,
        table_count: 1,
        row_count: 2,
        warning_count: 1
      },
      surface_groups: {
        body: [
          {
            id: 401,
            surface_key: "body-main",
            surface_type: "body",
            label: "Body",
            item_count: 4
          }
        ],
        headers: [
          {
            id: 402,
            surface_key: "header-section-1-default",
            surface_type: "header",
            label: "Header / section-1",
            item_count: 1
          }
        ],
        footers: [],
        footnotes: [],
        endnotes: []
      },
      compare_readiness: {
        is_ready: true,
        status: "ready",
        message: "Version is parsed and ready for compare setup."
      }
    }
  };
}

function buildParsedWorkspacePayloadForVersion(versionId) {
  const payload = buildParsedWorkspacePayload();

  if (versionId === 102) {
    payload.data.selected_version = payload.data.versions[1];
    payload.data.parse_run = {
      id: 302,
      document_version_id: 102,
      parser_version: "v1",
      status: "parsed",
      started_at: "2026-03-26T09:00:00Z",
      completed_at: "2026-03-26T09:02:00Z",
      warning_count: 0,
      error_message: null
    };
  }

  return payload;
}

function buildBodySurfacePayload() {
  return {
    data: {
      surface: {
        id: 401,
        surface_key: "body-main",
        surface_type: "body",
        label: "Body",
        logical_order_index: 0
      },
      items: [
        {
          kind: "block",
          block_id: 1001,
          block_type: "heading",
          section_title: "Requirements",
          surface_order_index: 0,
          raw_content: "Requirements",
          normalized_content: "Requirements"
        },
        {
          kind: "block",
          block_id: 1002,
          block_type: "paragraph",
          section_title: "Requirements",
          surface_order_index: 1,
          raw_content: "Body paragraph for parser workspace.",
          normalized_content: "Body paragraph for parser workspace."
        },
        {
          kind: "table",
          table_id: 501,
          table_key: "tbl-0000",
          surface_order_index: 2,
          row_count: 2
        }
      ],
      tables: [
        {
          id: 501,
          table_key: "tbl-0000",
          header_strategy: "explicit_first_row",
          section_title: "Requirements",
          columns: [
            {
              column_key: "requirement_id",
              column_index: 0,
              header_text: "Requirement ID"
            },
            {
              column_key: "title",
              column_index: 1,
              header_text: "Title"
            }
          ],
          rows: [
            {
              row_key: "tbl-0000-row-0000",
              row_index: 0,
              is_header_row: true,
              cells: [
                {
                  column_key: "requirement_id",
                  column_index: 0,
                  raw_value: "Requirement ID",
                  normalized_value: "Requirement ID",
                  merge_origin_key: null,
                  row_span: 1,
                  col_span: 1
                },
                {
                  column_key: "title",
                  column_index: 1,
                  raw_value: "Title",
                  normalized_value: "Title",
                  merge_origin_key: null,
                  row_span: 1,
                  col_span: 1
                }
              ]
            },
            {
              row_key: "tbl-0000-row-0001",
              row_index: 1,
              is_header_row: false,
              cells: [
                {
                  column_key: "requirement_id",
                  column_index: 0,
                  raw_value: "REQ-001",
                  normalized_value: "REQ-001",
                  merge_origin_key: null,
                  row_span: 1,
                  col_span: 1
                },
                {
                  column_key: "title",
                  column_index: 1,
                  raw_value: "Login",
                  normalized_value: "Login",
                  merge_origin_key: null,
                  row_span: 1,
                  col_span: 1
                }
              ]
            }
          ]
        }
      ]
    }
  };
}

function buildHeaderSurfacePayload() {
  return {
    data: {
      surface: {
        id: 402,
        surface_key: "header-section-1-default",
        surface_type: "header",
        label: "Header / section-1",
        logical_order_index: 1
      },
      items: [
        {
          kind: "block",
          block_id: 1101,
          block_type: "paragraph",
          section_title: null,
          surface_order_index: 0,
          raw_content: "Release Notes",
          normalized_content: "Release Notes"
        }
      ],
      tables: []
    }
  };
}

function buildEmptyCandidatePayload() {
  return {
    data: {
      summary: {
        total: 0,
        pending: 0,
        accepted: 0,
        rejected: 0
      },
      provider_used: null,
      fallback_used: false,
      error_message: null,
      candidates: []
    }
  };
}

describe("ParserWorkspacePage", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn());
    window.localStorage.clear();
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  test("renders parsed preview, warnings, and header surface switching", async () => {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);

      if (url.includes("/api/v1/documents/10/parser-workspace")) {
        return Promise.resolve(jsonResponse(buildParsedWorkspacePayload()));
      }

      if (url.endsWith("/api/v1/document-versions/101/parser-surfaces/401")) {
        return Promise.resolve(jsonResponse(buildBodySurfacePayload()));
      }

      if (url.endsWith("/api/v1/document-versions/101/parser-surfaces/402")) {
        return Promise.resolve(jsonResponse(buildHeaderSurfacePayload()));
      }

      if (url.endsWith("/api/v1/document-versions/101/requirement-candidates")) {
        return Promise.resolve(jsonResponse(buildEmptyCandidatePayload()));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${init.method || "GET"}`));
    });

    renderParserWorkspace();

    expect(await screen.findByRole("heading", { name: /parser workspace/i })).toBeInTheDocument();
    expect(await screen.findByText("Body paragraph for parser workspace.")).toBeInTheDocument();
    expect(screen.getAllByText("Requirement ID").length).toBeGreaterThan(0);
    expect(screen.getByText(/normalized page field in header-section-1-default/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: /headers1/i }));

    expect(await screen.findByText("Release Notes")).toBeInTheDocument();
  });

  test("parses a pending version directly from the workspace", async () => {
    const pendingWorkspace = {
      data: {
        document: {
          id: 10,
          project_id: 1,
          title: "Software Requirements Specification",
          description: "Primary review document."
        },
        versions: [
          {
            id: 201,
            document_id: 10,
            version_label: "v2.0",
            file_name: "srs-v2.0.docx",
            file_path: "uploads/document-10/srs-v2.0.docx",
            parse_status: "pending",
            active_parse_run_id: null,
            parsed_snapshot: null,
            uploaded_at: "2026-03-26T10:00:00Z",
            notes: "Waiting for parse",
            uploaded_by_display_name: "Redline Tester",
            warning_count: 0,
            parser_version: null
          }
        ],
        selected_version: {
          id: 201,
          document_id: 10,
          version_label: "v2.0",
          file_name: "srs-v2.0.docx",
          file_path: "uploads/document-10/srs-v2.0.docx",
          parse_status: "pending",
          active_parse_run_id: null,
          parsed_snapshot: null,
          uploaded_at: "2026-03-26T10:00:00Z",
          notes: "Waiting for parse",
          uploaded_by_display_name: "Redline Tester",
          warning_count: 0,
          parser_version: null
        },
        parse_run: null,
        summary: {
          total_surfaces: 0,
          total_blocks: 0,
          table_count: 0,
          row_count: 0,
          warning_count: 0
        },
        surface_groups: {
          body: [],
          headers: [],
          footers: [],
          footnotes: [],
          endnotes: []
        },
        compare_readiness: {
          is_ready: false,
          status: "not_ready",
          message: "Version must be parsed before compare setup."
        }
      }
    };

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.includes("/api/v1/documents/10/parser-workspace?version_id=201")) {
        return Promise.resolve(jsonResponse(buildParsedWorkspacePayload()));
      }

      if (url.includes("/api/v1/documents/10/parser-workspace")) {
        return Promise.resolve(jsonResponse(pendingWorkspace));
      }

      if (url.endsWith("/api/v1/document-versions/201/parse") && method === "POST") {
        return Promise.resolve(
          jsonResponse({
            data: {
              id: 201,
              document_id: 10,
              version_label: "v2.0",
              file_name: "srs-v2.0.docx",
              file_path: "uploads/document-10/srs-v2.0.docx",
              parse_status: "parsed",
              active_parse_run_id: 301,
              parsed_snapshot: "{}",
              uploaded_at: "2026-03-26T10:00:00Z",
              notes: "Waiting for parse",
              uploaded_by_display_name: "Redline Tester",
              warning_count: 0,
              parser_version: "v1"
            }
          })
        );
      }

      if (url.endsWith("/api/v1/document-versions/101/parser-surfaces/401")) {
        return Promise.resolve(jsonResponse(buildBodySurfacePayload()));
      }

      if (url.endsWith("/api/v1/document-versions/101/requirement-candidates")) {
        return Promise.resolve(jsonResponse(buildEmptyCandidatePayload()));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderParserWorkspace();

    expect(await screen.findByText(/not parsed yet/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /parse v2\.0/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /parse v2\.0/i }));

    expect(await screen.findByText("Body paragraph for parser workspace.")).toBeInTheDocument();

    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining("/api/v1/document-versions/201/parse"),
        expect.objectContaining({
          method: "POST",
          credentials: "include",
          headers: expect.objectContaining({
            "X-CSRF-Token": "token-123"
          })
        })
      );
    });
  });

  test("routes compare readiness back to document compare setup instead of a hardcoded compare run", async () => {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);

      if (url.includes("/api/v1/documents/10/parser-workspace")) {
        return Promise.resolve(jsonResponse(buildParsedWorkspacePayload()));
      }

      if (url.endsWith("/api/v1/document-versions/101/parser-surfaces/401")) {
        return Promise.resolve(jsonResponse(buildBodySurfacePayload()));
      }

      if (url.endsWith("/api/v1/document-versions/101/requirement-candidates")) {
        return Promise.resolve(jsonResponse(buildEmptyCandidatePayload()));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${init.method || "GET"}`));
    });

    renderParserWorkspace();

    expect(await screen.findByRole("heading", { name: /parser workspace/i })).toBeInTheDocument();

    const compareLink = await screen.findByRole("link", { name: /go to compare setup/i });
    expect(compareLink.getAttribute("href")).toBe("/documents/98FqgR");
  });

  test("keeps contract facade links when opened from a contract parser route", async () => {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);

      if (url.includes("/api/v1/documents/10/parser-workspace?version_id=102")) {
        return Promise.resolve(jsonResponse(buildParsedWorkspacePayloadForVersion(102)));
      }

      if (url.endsWith("/api/v1/document-versions/102/parser-surfaces/401")) {
        return Promise.resolve(jsonResponse(buildBodySurfacePayload()));
      }

      if (url.endsWith("/api/v1/document-versions/102/requirement-candidates")) {
        return Promise.resolve(jsonResponse(buildEmptyCandidatePayload()));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${init.method || "GET"}`));
    });

    renderParserWorkspace("/contracts/10/parser?version=102");

    expect(await screen.findByRole("heading", { name: /parser workspace/i })).toBeInTheDocument();

    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining("/api/v1/documents/10/parser-workspace?version_id=102"),
        expect.objectContaining({ credentials: "include" })
      );
    });

    // The request has been sent, but the workspace may not have rendered its response yet.
    expect((await screen.findByLabelText(/back to contract/i)).getAttribute("href")).toBe("/contracts/98FqgR");
    expect((await screen.findByRole("link", { name: /go to compare setup/i })).getAttribute("href")).toBe("/contracts/98FqgR");
  });

  test("honors the version query parameter when opening parser workspace from a version-specific entry point", async () => {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);

      if (url.includes("/api/v1/documents/10/parser-workspace?version_id=102")) {
        return Promise.resolve(jsonResponse(buildParsedWorkspacePayloadForVersion(102)));
      }

      if (url.endsWith("/api/v1/document-versions/102/parser-surfaces/401")) {
        return Promise.resolve(jsonResponse(buildBodySurfacePayload()));
      }

      if (url.endsWith("/api/v1/document-versions/102/requirement-candidates")) {
        return Promise.resolve(jsonResponse(buildEmptyCandidatePayload()));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${init.method || "GET"}`));
    });

    renderParserWorkspace(`/documents/10/parser?version=${encodeId(102)}`);

    expect(await screen.findByRole("heading", { name: /parser workspace/i })).toBeInTheDocument();
    expect((await screen.findAllByText("v1.1")).length).toBeGreaterThan(0);

    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining("/api/v1/documents/10/parser-workspace?version_id=102"),
        expect.objectContaining({
          credentials: "include"
        })
      );
    });
    const parserWorkspaceCall = fetch.mock.calls.find(([url]) =>
      String(url).includes("/api/v1/documents/10/parser-workspace?version_id=102")
    );
    expect(parserWorkspaceCall?.[1]?.headers.Authorization).toBeUndefined();
  });

  test("generates, accepts, and rejects AI requirement candidates", async () => {
    let candidates = [];
    const buildCandidatePayload = () => ({
      data: {
        summary: {
          total: candidates.length,
          pending: candidates.filter((candidate) => candidate.status === "pending").length,
          accepted: candidates.filter((candidate) => candidate.status === "accepted").length,
          rejected: candidates.filter((candidate) => candidate.status === "rejected").length
        },
        provider_used: candidates.length ? "fake" : null,
        fallback_used: false,
        error_message: null,
        candidates
      }
    });

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.includes("/api/v1/documents/10/parser-workspace")) {
        return Promise.resolve(jsonResponse(buildParsedWorkspacePayload()));
      }

      if (url.endsWith("/api/v1/document-versions/101/parser-surfaces/401")) {
        return Promise.resolve(jsonResponse(buildBodySurfacePayload()));
      }

      if (url.endsWith("/api/v1/document-versions/101/requirement-candidates") && method === "GET") {
        return Promise.resolve(jsonResponse(buildCandidatePayload()));
      }

      if (url.endsWith("/api/v1/document-versions/101/requirement-candidates/generate") && method === "POST") {
        candidates = [
          {
            id: 900,
            document_version_id: 101,
            parse_run_id: 301,
            document_block_id: 1002,
            accepted_requirement_id: null,
            requirement_code: "REQ-AUTH-001",
            title: "Administrator MFA",
            description: "The system shall require MFA for administrator login.",
            source_section: "Requirements",
            source_block_key: "body-main-block-0001",
            confidence: 0.91,
            status: "pending",
            provider_used: "fake",
            fallback_used: false,
            error_message: null,
            generated_at: "2026-04-16T08:00:00Z",
            decided_at: null,
            rejection_reason: null
          },
          {
            id: 901,
            document_version_id: 101,
            parse_run_id: 301,
            document_block_id: 1003,
            accepted_requirement_id: null,
            requirement_code: "REQ-AUDIT-002",
            title: "Audit retention",
            description: "The system shall retain audit logs for 365 days.",
            source_section: "Requirements",
            source_block_key: "body-main-block-0002",
            confidence: 0.84,
            status: "pending",
            provider_used: "fake",
            fallback_used: false,
            error_message: null,
            generated_at: "2026-04-16T08:00:00Z",
            decided_at: null,
            rejection_reason: null
          }
        ];
        return Promise.resolve(jsonResponse(buildCandidatePayload()));
      }

      if (url.endsWith("/api/v1/requirement-candidates/900/accept") && method === "POST") {
        candidates = candidates.map((candidate) =>
          candidate.id === 900
            ? { ...candidate, status: "accepted", accepted_requirement_id: 700, decided_at: "2026-04-16T08:02:00Z" }
            : candidate
        );
        return Promise.resolve(jsonResponse({ data: candidates[0] }));
      }

      if (url.endsWith("/api/v1/requirement-candidates/901/reject") && method === "POST") {
        candidates = candidates.map((candidate) =>
          candidate.id === 901
            ? { ...candidate, status: "rejected", rejection_reason: "Rejected from parser workspace", decided_at: "2026-04-16T08:03:00Z" }
            : candidate
        );
        return Promise.resolve(jsonResponse({ data: candidates[1] }));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderParserWorkspace();

    expect(await screen.findByRole("heading", { name: /ai obligation extraction/i })).toBeInTheDocument();

    // Candidate actions stay disabled while the workspace finishes loading; a click on a
    // disabled button is silently ignored, which made this test fail on slow runs.
    const extractButton = screen.getByRole("button", { name: /extract obligations with ai/i });
    await waitFor(() => expect(extractButton).not.toBeDisabled());
    fireEvent.click(extractButton);

    expect(await screen.findByText("REQ-AUTH-001")).toBeInTheDocument();
    expect(screen.getByText("REQ-AUDIT-002")).toBeInTheDocument();

    const confirmButton = screen.getByRole("button", { name: /confirm req-auth-001/i });
    await waitFor(() => expect(confirmButton).not.toBeDisabled());
    fireEvent.click(confirmButton);

    await waitFor(() => {
      expect(screen.getByLabelText(/accepted 1/i)).toBeInTheDocument();
    });

    // Reject with dialog
    const rejectButton = screen.getByRole("button", { name: /reject req-audit-002/i });
    await waitFor(() => expect(rejectButton).not.toBeDisabled());
    fireEvent.click(rejectButton);

    // Rejection dialog should appear
    const dialog = await screen.findByRole("dialog", { name: /rejection reason/i });
    expect(dialog).toBeInTheDocument();
    expect(screen.getByText(/reject req-audit-002/i)).toBeInTheDocument();

    // Enter reason and confirm
    fireEvent.change(screen.getByPlaceholderText(/why is this being rejected/i), {
      target: { value: "Not a real requirement" }
    });
    fireEvent.click(screen.getByRole("button", { name: /^reject$/i }));

    await waitFor(() => {
      expect(screen.getByLabelText(/rejected 1/i)).toBeInTheDocument();
    });

    expect(fetch).toHaveBeenCalledWith(
      expect.stringContaining("/api/v1/requirement-candidates/900/accept"),
      expect.objectContaining({ method: "POST" })
    );
    expect(fetch).toHaveBeenCalledWith(
      expect.stringContaining("/api/v1/requirement-candidates/901/reject"),
      expect.objectContaining({ method: "POST" })
    );

    // Verify reason was sent in the body
    const rejectCall = fetch.mock.calls.find(
      ([url, opts]) => String(url).includes("/901/reject") && opts?.method === "POST"
    );
    expect(rejectCall).toBeTruthy();
    const rejectBody = JSON.parse(rejectCall[1].body);
    expect(rejectBody.reason).toBe("Not a real requirement");
  });

  test("shows error when AI generation fails", async () => {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.includes("/api/v1/documents/10/parser-workspace")) {
        return Promise.resolve(jsonResponse(buildParsedWorkspacePayload()));
      }

      if (url.endsWith("/api/v1/document-versions/101/parser-surfaces/401")) {
        return Promise.resolve(jsonResponse(buildBodySurfacePayload()));
      }

      if (url.endsWith("/api/v1/document-versions/101/requirement-candidates") && method === "GET") {
        return Promise.resolve(jsonResponse({
          data: {
            summary: { total: 0, pending: 0, accepted: 0, rejected: 0 },
            provider_used: null,
            fallback_used: false,
            error_message: null,
            candidates: []
          }
        }));
      }

      if (url.endsWith("/requirement-candidates/generate") && method === "POST") {
        return Promise.resolve(jsonResponse(
          { detail: "AI provider unavailable" },
          503
        ));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderParserWorkspace();

    await screen.findByRole("heading", { name: /ai obligation extraction/i });

    // The button is disabled until the workspace finishes loading; an early click is ignored.
    const extractButton = screen.getByRole("button", { name: /extract obligations with ai/i });
    await waitFor(() => expect(extractButton).not.toBeDisabled());
    fireEvent.click(extractButton);

    await waitFor(() => {
      expect(screen.getByText(/ai provider unavailable/i)).toBeInTheDocument();
    });
  });

  test("rejects invalid document or contract IDs without making API calls", async () => {
    renderParserWorkspace("/documents/foobar/parser");
    expect(await screen.findByText(/invalid document id/i)).toBeInTheDocument();
    expect(fetch.mock.calls.filter(([url]) => !String(url).includes("/api/v1/auth/my-invitations"))).toEqual([]);

    cleanup();
    fetch.mockClear();
    renderParserWorkspace("/contracts/foobar/parser");
    expect(await screen.findByText(/invalid document id/i)).toBeInTheDocument();
    expect(fetch.mock.calls.filter(([url]) => !String(url).includes("/api/v1/auth/my-invitations"))).toEqual([]);
  });

  test("syncs ActiveProjectContext when deep-linking directly to parser workspace", async () => {
    function ActiveProjectProbe() {
      const { activeProject } = useActiveProject();
      return <span data-testid="active-project-probe">{activeProject ? `${activeProject.id}:${activeProject.name}` : "none"}</span>;
    }

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";
      if (url.includes("/api/v1/documents/10/parser-workspace")) {
        const payload = buildParsedWorkspacePayload();
        payload.data.document.project_id = 8;
        return Promise.resolve(jsonResponse(payload));
      }
      if (url.endsWith("/api/v1/document-versions/101/parser-surfaces/401")) {
        return Promise.resolve(jsonResponse(buildBodySurfacePayload()));
      }
      if (url.endsWith("/api/v1/document-versions/101/requirement-candidates") && method === "GET") {
        return Promise.resolve(jsonResponse({
          data: {
            summary: { total: 0, pending: 0, accepted: 0, rejected: 0 },
            provider_used: null, fallback_used: false, error_message: null, candidates: []
          }
        }));
      }
      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    render(
      <AuthProvider initialSession={session}>
        <ActiveProjectProvider>
          <ActiveProjectProbe />
          <MemoryRouter initialEntries={["/documents/10/parser"]}>
            <Routes>
              <Route element={<ParserWorkspacePage />} path="/documents/:documentId/parser" />
            </Routes>
          </MemoryRouter>
        </ActiveProjectProvider>
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByTestId("active-project-probe")).toHaveTextContent("8:Project #8");
    });
  });

  test("renders clean empty state without TypeError when document has zero versions", async () => {
    const emptyWorkspacePayload = {
      data: {
        document: {
          id: 10,
          project_id: 1,
          title: "Zero Version Specification",
          document_type: "SRS",
          description: "Empty document."
        },
        versions: [],
        selected_version: null,
        parse_run: null,
        summary: {
          total_surfaces: 0,
          total_blocks: 0,
          table_count: 0,
          row_count: 0,
          warning_count: 0
        },
        surface_groups: {
          body: [],
          headers: [],
          footers: [],
          footnotes: [],
          endnotes: []
        },
        compare_readiness: {
          is_ready: false,
          status: "not_ready",
          message: "No versions uploaded yet."
        }
      }
    };

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      if (url.includes("/api/v1/documents/10/parser-workspace")) {
        return Promise.resolve(jsonResponse(emptyWorkspacePayload));
      }
      return Promise.reject(new Error(`Unhandled request: ${url} ${init.method || "GET"}`));
    });

    renderParserWorkspace();

    expect(await screen.findByText("Zero Version Specification")).toBeInTheDocument();
    expect(screen.queryByText(/cannot read/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/typeerror/i)).not.toBeInTheDocument();
    expect(screen.getByText(/not parsed yet|no versions/i)).toBeInTheDocument();
  });

  test("discards stale version and surface responses that resolve out of order", async () => {
    function createDeferred() {
      let resolve;
      let reject;
      const promise = new Promise((res, rej) => {
        resolve = res;
        reject = rej;
      });
      return { promise, resolve, reject };
    }

    const deferredWorkspace102 = createDeferred();
    const deferredWorkspace101Second = createDeferred();
    const deferredHeader402 = createDeferred();
    const deferredBody401Second = createDeferred();
    let workspace101Calls = 0;
    let body401Calls = 0;

    const payload101 = buildParsedWorkspacePayloadForVersion(101);
    const payload102 = buildParsedWorkspacePayloadForVersion(102);

    const body101Initial = buildBodySurfacePayload();
    body101Initial.data.items[1].raw_content = "Initial v1.0 body text";

    const body101Latest = buildBodySurfacePayload();
    body101Latest.data.items[1].raw_content = "Fresh v1.0 body text";

    const body102Stale = buildBodySurfacePayload();
    body102Stale.data.items[1].raw_content = "Stale v1.1 body text";

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);

      if (url.endsWith("/api/v1/documents/10/parser-workspace")) {
        return Promise.resolve(jsonResponse(payload101));
      }

      if (url.includes("/api/v1/documents/10/parser-workspace?version_id=102")) {
        return deferredWorkspace102.promise;
      }

      if (url.includes("/api/v1/documents/10/parser-workspace?version_id=101")) {
        workspace101Calls += 1;
        return deferredWorkspace101Second.promise;
      }

      if (url.endsWith("/api/v1/document-versions/101/parser-surfaces/401")) {
        body401Calls += 1;
        if (body401Calls === 1) {
          return Promise.resolve(jsonResponse(body101Initial));
        }
        return deferredBody401Second.promise;
      }

      if (url.endsWith("/api/v1/document-versions/101/parser-surfaces/402")) {
        return deferredHeader402.promise;
      }

      if (url.endsWith("/api/v1/document-versions/102/parser-surfaces/401")) {
        return Promise.resolve(jsonResponse(body102Stale));
      }

      if (url.endsWith("/requirement-candidates")) {
        return Promise.resolve(jsonResponse(buildEmptyCandidatePayload()));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${init.method || "GET"}`));
    });

    renderParserWorkspace();

    expect(await screen.findByText("Initial v1.0 body text")).toBeInTheDocument();

    // 1. Rapidly switch surface: click Headers (402), then Body (401), resolve Body first, Header second
    fireEvent.click(screen.getByRole("tab", { name: /headers1/i }));
    fireEvent.click(screen.getByRole("tab", { name: /body4/i }));

    await act(async () => {
      deferredBody401Second.resolve(jsonResponse(body101Latest));
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(await screen.findByText("Fresh v1.0 body text")).toBeInTheDocument();

    await act(async () => {
      deferredHeader402.resolve(jsonResponse(buildHeaderSurfacePayload()));
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(screen.queryByText("Release Notes")).not.toBeInTheDocument();
    expect(screen.getByText("Fresh v1.0 body text")).toBeInTheDocument();

    // 2. Rapidly switch version: click v1.1 (102), then v1.0 (101), resolve v1.0 first, v1.1 second
    fireEvent.click(screen.getByRole("button", { name: /v1\.1/i }));
    fireEvent.click(screen.getByRole("button", { name: /v1\.0/i }));

    expect(workspace101Calls).toBe(1);
    await act(async () => {
      deferredWorkspace101Second.resolve(jsonResponse(payload101));
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(await screen.findByText("Fresh v1.0 body text")).toBeInTheDocument();

    await act(async () => {
      deferredWorkspace102.resolve(jsonResponse(payload102));
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(screen.queryByText("Stale v1.1 body text")).not.toBeInTheDocument();
    expect(screen.getByText("Fresh v1.0 body text")).toBeInTheDocument();
  });

  test("discards stale requirement candidate responses when switching versions", async () => {
    function createDeferred() {
      let resolve;
      let reject;
      const promise = new Promise((res, rej) => {
        resolve = res;
        reject = rej;
      });
      return { promise, resolve, reject };
    }

    const deferredCandidates102 = createDeferred();
    const payload101 = buildParsedWorkspacePayloadForVersion(101);
    const payload102 = buildParsedWorkspacePayloadForVersion(102);

    const fresh101Candidates = {
      data: {
        summary: { total: 1, pending: 1, accepted: 0, rejected: 0 },
        provider_used: "fake",
        fallback_used: false,
        error_message: null,
        candidates: [
          {
            id: 1001,
            requirement_code: "REQ-FRESH-101",
            title: "Fresh v1.0 Obligation",
            description: "Belongs to v1.0",
            status: "pending",
            confidence: 0.9
          }
        ]
      }
    };

    const stale102Candidates = {
      data: {
        summary: { total: 1, pending: 1, accepted: 0, rejected: 0 },
        provider_used: "fake",
        fallback_used: false,
        error_message: null,
        candidates: [
          {
            id: 2001,
            requirement_code: "REQ-STALE-102",
            title: "Stale v1.1 Obligation",
            description: "Belongs to v1.1",
            status: "pending",
            confidence: 0.85
          }
        ]
      }
    };

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);

      if (url.includes("/api/v1/documents/10/parser-workspace?version_id=102")) {
        return Promise.resolve(jsonResponse(payload102));
      }

      if (url.includes("/api/v1/documents/10/parser-workspace")) {
        return Promise.resolve(jsonResponse(payload101));
      }

      if (url.includes("/parser-surfaces/")) {
        return Promise.resolve(jsonResponse(buildBodySurfacePayload()));
      }

      if (url.endsWith("/api/v1/document-versions/101/requirement-candidates")) {
        return Promise.resolve(jsonResponse(fresh101Candidates));
      }

      if (url.endsWith("/api/v1/document-versions/102/requirement-candidates")) {
        return deferredCandidates102.promise;
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${init.method || "GET"}`));
    });

    renderParserWorkspace();

    expect(await screen.findByText("REQ-FRESH-101")).toBeInTheDocument();

    // Switch to v1.1 so loadRequirementCandidates(102) starts and stays pending
    fireEvent.click(screen.getByRole("button", { name: /v1\.1/i }));
    await waitFor(() => {
      expect(
        fetch.mock.calls.some(([url]) =>
          String(url).endsWith("/api/v1/document-versions/102/requirement-candidates")
        )
      ).toBe(true);
    });

    // Switch back to v1.0 before v1.1 candidates resolve
    fireEvent.click(screen.getByRole("button", { name: /v1\.0/i }));
    expect(await screen.findByText("REQ-FRESH-101")).toBeInTheDocument();

    // Now resolve stale v1.1 candidates response
    await act(async () => {
      deferredCandidates102.resolve(jsonResponse(stale102Candidates));
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(screen.queryByText("REQ-STALE-102")).not.toBeInTheDocument();
    expect(screen.getByText("REQ-FRESH-101")).toBeInTheDocument();
  });

  test("ignores invalid ?version= query parameters such as bad-token and scientific notation 1e2", async () => {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);

      if (url.includes("/api/v1/documents/10/parser-workspace")) {
        return Promise.resolve(jsonResponse(buildParsedWorkspacePayload()));
      }

      if (url.endsWith("/api/v1/document-versions/101/parser-surfaces/401")) {
        return Promise.resolve(jsonResponse(buildBodySurfacePayload()));
      }

      if (url.endsWith("/api/v1/document-versions/101/requirement-candidates")) {
        return Promise.resolve(jsonResponse(buildEmptyCandidatePayload()));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${init.method || "GET"}`));
    });

    renderParserWorkspace("/documents/10/parser?version=1e2");

    expect(await screen.findByRole("heading", { name: /parser workspace/i })).toBeInTheDocument();
    const firstWorkspaceCall = fetch.mock.calls.find(([url]) =>
      String(url).includes("/api/v1/documents/10/parser-workspace")
    );
    expect(String(firstWorkspaceCall?.[0])).toMatch(/\/api\/v1\/documents\/10\/parser-workspace$/);

    cleanup();
    fetch.mockClear();

    renderParserWorkspace("/documents/10/parser?version=bad-token");

    expect(await screen.findByRole("heading", { name: /parser workspace/i })).toBeInTheDocument();
    const secondWorkspaceCall = fetch.mock.calls.find(([url]) =>
      String(url).includes("/api/v1/documents/10/parser-workspace")
    );
    expect(String(secondWorkspaceCall?.[0])).toMatch(/\/api\/v1\/documents\/10\/parser-workspace$/);
  });

  function mockParserRoleWorkspace(role) {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      if (url.endsWith("/api/v1/projects/1")) {
        return Promise.resolve(
          jsonResponse({ data: { id: 1, name: "Alpha Project", current_user_role: role } })
        );
      }
      if (url.includes("/api/v1/documents/10/parser-workspace")) {
        return Promise.resolve(jsonResponse(buildParsedWorkspacePayload()));
      }
      if (url.endsWith("/api/v1/document-versions/101/parser-surfaces/401")) {
        return Promise.resolve(jsonResponse(buildBodySurfacePayload()));
      }
      if (url.endsWith("/api/v1/document-versions/101/requirement-candidates")) {
        return Promise.resolve(
          jsonResponse({
            data: {
              summary: { total: 1, pending: 1, accepted: 0, rejected: 0 },
              candidates: [
                {
                  id: 501,
                  requirement_code: "OBL-001",
                  title: "Maintain confidentiality",
                  description: "Keep data private.",
                  source_section: "Section 1",
                  source_block_key: "blk-1",
                  confidence: 0.9,
                  status: "pending",
                  rejection_reason: null
                }
              ],
              provider_used: "gemini",
              fallback_used: false,
              error_message: null
            }
          })
        );
      }
      return Promise.reject(new Error(`Unhandled request: ${url} ${init.method || "GET"}`));
    });
  }

  test("hides parse and AI candidate mutation buttons from viewers and shows a role notice", async () => {
    mockParserRoleWorkspace("viewer");

    renderParserWorkspace();

    expect(await screen.findByText("OBL-001")).toBeInTheDocument();
    expect(await screen.findByRole("note")).toHaveTextContent(/you have viewer access to this project/i);
    expect(screen.queryByRole("button", { name: /re-parse v1\.0/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /extract obligations with ai/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /confirm obl-001/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /reject obl-001/i })).not.toBeInTheDocument();
  });

  test("shows parse and AI candidate mutation buttons for editors without a role notice", async () => {
    mockParserRoleWorkspace("editor");

    renderParserWorkspace();

    expect(await screen.findByText("OBL-001")).toBeInTheDocument();
    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining("/api/v1/projects/1"),
        expect.anything()
      );
    });
    expect(screen.getByRole("button", { name: /re-parse v1\.0/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /extract obligations with ai/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /confirm obl-001/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /reject obl-001/i })).toBeInTheDocument();
    expect(screen.queryByRole("note")).not.toBeInTheDocument();
  });

  test("renders document outline, avoids repeated section prefixes on child blocks, and jumps on outline click", async () => {
    const multiSectionBody = {
      data: {
        surface: {
          id: 401,
          surface_key: "body-main",
          surface_type: "body",
          label: "Body",
          logical_order_index: 0
        },
        items: [
          {
            kind: "block",
            block_id: 1001,
            block_type: "heading",
            section_title: "Requirements",
            surface_order_index: 0,
            raw_content: "Requirements",
            normalized_content: "Requirements"
          },
          {
            kind: "block",
            block_id: 1002,
            block_type: "paragraph",
            section_title: "Requirements",
            surface_order_index: 1,
            raw_content: "Body paragraph for parser workspace.",
            normalized_content: "Body paragraph for parser workspace."
          },
          {
            kind: "block",
            block_id: 1003,
            block_type: "list_item",
            section_title: "Requirements",
            surface_order_index: 2,
            raw_content: "Audit logs retained for 365 days.",
            normalized_content: "Audit logs retained for 365 days."
          },
          {
            kind: "block",
            block_id: 1004,
            block_type: "heading",
            section_title: "Pricing Schedule",
            surface_order_index: 3,
            raw_content: "Pricing Schedule",
            normalized_content: "Pricing Schedule"
          },
          {
            kind: "block",
            block_id: 1005,
            block_type: "paragraph",
            section_title: "Pricing Schedule",
            surface_order_index: 4,
            raw_content: "Monthly fee is USD 12,500.",
            normalized_content: "Monthly fee is USD 12,500."
          }
        ],
        tables: []
      }
    };

    const scrollSpy = vi.fn();
    window.HTMLElement.prototype.scrollIntoView = scrollSpy;

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      if (url.includes("/api/v1/documents/10/parser-workspace")) {
        return Promise.resolve(jsonResponse(buildParsedWorkspacePayload()));
      }
      if (url.endsWith("/api/v1/document-versions/101/parser-surfaces/401")) {
        return Promise.resolve(jsonResponse(multiSectionBody));
      }
      if (url.endsWith("/api/v1/document-versions/101/requirement-candidates")) {
        return Promise.resolve(jsonResponse(buildEmptyCandidatePayload()));
      }
      return Promise.reject(new Error(`Unhandled request: ${url} ${init.method || "GET"}`));
    });

    renderParserWorkspace();

    const outlineNav = await screen.findByRole("navigation", { name: /document outline/i });
    expect(within(outlineNav).getByRole("button", { name: /requirements/i })).toBeInTheDocument();
    expect(within(outlineNav).getByRole("button", { name: /pricing schedule/i })).toBeInTheDocument();

    // Section title is rendered once as the heading block, not repeated on child blocks
    expect(screen.queryAllByText("§ Requirements")).toHaveLength(0);

    fireEvent.click(within(outlineNav).getByRole("button", { name: /pricing schedule/i }));

    const targetRow = screen.getByTestId("parser-item-block-1004");
    expect(targetRow).toHaveAttribute("data-selected", "true");
    expect(scrollSpy).toHaveBeenCalled();
  });

  test("filters blocks by search query and type, shows empty filter reset, and ignores J/K while typing", async () => {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      if (url.includes("/api/v1/documents/10/parser-workspace")) {
        return Promise.resolve(jsonResponse(buildParsedWorkspacePayload()));
      }
      if (url.endsWith("/api/v1/document-versions/101/parser-surfaces/401")) {
        return Promise.resolve(jsonResponse(buildBodySurfacePayload()));
      }
      if (url.endsWith("/api/v1/document-versions/101/requirement-candidates")) {
        return Promise.resolve(jsonResponse(buildEmptyCandidatePayload()));
      }
      return Promise.reject(new Error(`Unhandled request: ${url} ${init.method || "GET"}`));
    });

    renderParserWorkspace();
    expect(await screen.findByText("Body paragraph for parser workspace.")).toBeInTheDocument();

    const searchInput = screen.getByRole("searchbox", { name: /filter parsed blocks/i });
    fireEvent.change(searchInput, { target: { value: "parser workspace" } });

    expect(screen.getByText("Body paragraph for parser workspace.")).toBeInTheDocument();
    expect(screen.queryByTestId("parser-item-block-1001")).not.toBeInTheDocument();
    expect(screen.getByText(/showing 1 of 3 items/i)).toBeInTheDocument();

    // Pressing J inside search input must not select a block
    fireEvent.keyDown(searchInput, { key: "j" });
    expect(screen.getByTestId("parser-item-block-1002")).toHaveAttribute("data-selected", "false");

    fireEvent.change(searchInput, { target: { value: "no-matching-clause-xyz" } });
    expect(screen.getByText(/no matching blocks/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /clear filters/i }));
    expect(screen.getByTestId("parser-item-block-1001")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /^tables/i }));
    expect(screen.getByTestId("parser-item-table-501")).toBeInTheDocument();
    expect(screen.queryByTestId("parser-item-block-1002")).not.toBeInTheDocument();
  });

  test("toggles Document/Ledger modes, deduplicates table header rows, and inspects selected block in Inspector tab", async () => {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      if (url.includes("/api/v1/documents/10/parser-workspace")) {
        return Promise.resolve(jsonResponse(buildParsedWorkspacePayload()));
      }
      if (url.endsWith("/api/v1/document-versions/101/parser-surfaces/401")) {
        return Promise.resolve(jsonResponse(buildBodySurfacePayload()));
      }
      if (url.endsWith("/api/v1/document-versions/101/requirement-candidates")) {
        return Promise.resolve(jsonResponse(buildEmptyCandidatePayload()));
      }
      return Promise.reject(new Error(`Unhandled request: ${url} ${init.method || "GET"}`));
    });

    renderParserWorkspace();
    expect(await screen.findByText("Body paragraph for parser workspace.")).toBeInTheDocument();

    const docBtn = screen.getByRole("button", { name: /^document$/i });
    const ledgerBtn = screen.getByRole("button", { name: /^ledger$/i });
    expect(docBtn).toHaveAttribute("aria-pressed", "true");
    expect(ledgerBtn).toHaveAttribute("aria-pressed", "false");

    fireEvent.click(ledgerBtn);
    expect(ledgerBtn).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByTestId("parser-doc-sheet")).toHaveAttribute("data-mode", "ledger");

    // Table tbody must omit the duplicated is_header_row while thead keeps column headers
    const tableElement = within(screen.getByTestId("parser-item-table-501")).getByRole("table");
    const tbodyRows = tableElement.querySelectorAll("tbody tr");
    expect(tbodyRows).toHaveLength(1);
    expect(tbodyRows[0]).toHaveTextContent("REQ-001");

    // Select a block and switch to Inspector tab
    fireEvent.click(screen.getByTestId("parser-item-block-1002"));
    fireEvent.click(screen.getByRole("tab", { name: /inspector/i }));

    const inspectorPanel = screen.getByRole("tabpanel", { name: /inspector/i });
    expect(within(inspectorPanel).getByText(/slot #1/i)).toBeInTheDocument();
    expect(within(inspectorPanel).getByText(/normalized page field in header-section-1-default/i)).toBeInTheDocument();
  });

  test("links AI obligation candidates bidirectionally with source blocks and filters candidates by status", async () => {
    window.HTMLElement.prototype.scrollIntoView = vi.fn();

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      if (url.includes("/api/v1/documents/10/parser-workspace")) {
        return Promise.resolve(jsonResponse(buildParsedWorkspacePayload()));
      }
      if (url.endsWith("/api/v1/document-versions/101/parser-surfaces/401")) {
        return Promise.resolve(jsonResponse(buildBodySurfacePayload()));
      }
      if (url.endsWith("/api/v1/document-versions/101/requirement-candidates")) {
        return Promise.resolve(
          jsonResponse({
            data: {
              summary: { total: 2, pending: 1, accepted: 1, rejected: 0 },
              provider_used: "gemini",
              fallback_used: false,
              error_message: null,
              candidates: [
                {
                  id: 900,
                  document_block_id: 1002,
                  requirement_code: "REQ-AUTH-001",
                  title: "Administrator MFA",
                  description: "Require MFA for admins.",
                  source_section: "Requirements",
                  source_block_key: "body-main-block-0001",
                  confidence: 0.92,
                  status: "pending",
                  rejection_reason: null
                },
                {
                  id: 901,
                  document_block_id: 1001,
                  requirement_code: "REQ-AUDIT-002",
                  title: "Audit retention",
                  description: "Retain logs for 365 days.",
                  source_section: "Requirements",
                  source_block_key: "body-main-block-0000",
                  confidence: 0.88,
                  status: "accepted",
                  rejection_reason: null
                }
              ]
            }
          })
        );
      }
      return Promise.reject(new Error(`Unhandled request: ${url} ${init.method || "GET"}`));
    });

    renderParserWorkspace();

    expect(await screen.findByText("REQ-AUTH-001")).toBeInTheDocument();
    expect(within(screen.getByTestId("parser-item-block-1002")).getByText(/1 obligation/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /locate source block for req-auth-001/i }));
    expect(screen.getByTestId("parser-item-block-1002")).toHaveAttribute("data-selected", "true");

    const statusGroup = screen.getByRole("group", { name: /filter obligations by status/i });
    fireEvent.click(within(statusGroup).getByRole("button", { name: /accepted/i }));
    expect(screen.getByText("REQ-AUDIT-002")).toBeInTheDocument();
    expect(screen.queryByText("REQ-AUTH-001")).not.toBeInTheDocument();
  });
});
