import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useNavigate } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { AuthProvider } from "../auth/AuthContext";
import { ActiveProjectProvider, useActiveProject } from "../context/ActiveProjectContext";
import { ContractChatPage } from "./ContractChatPage";

function jsonResponse(payload, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => payload
  };
}

function streamResponse(chunks) {
  const encoder = new TextEncoder();
  return {
    ok: true,
    status: 200,
    body: new ReadableStream({
      start(controller) {
        for (const chunk of chunks) {
          controller.enqueue(encoder.encode(chunk));
        }
        controller.close();
      }
    })
  };
}

function cancellableStreamResponse(chunks, signal) {
  const encoder = new TextEncoder();
  return {
    ok: true,
    status: 200,
    body: new ReadableStream({
      start(controller) {
        for (const chunk of chunks) {
          controller.enqueue(encoder.encode(chunk));
        }

        signal?.addEventListener("abort", () => {
          const abortError = new Error("Aborted");
          abortError.name = "AbortError";
          controller.error(abortError);
        });
      }
    })
  };
}

function isContractCompareRunsRequest(url) {
  const parsedUrl = new URL(String(url), "http://localhost");
  return parsedUrl.pathname === "/api/v1/contracts/10/compare-runs";
}

function contractCompareRunsSearchParams(url) {
  return new URL(String(url), "http://localhost").searchParams;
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

function buildContractPayload(overrides = {}) {
  return {
    data: {
      id: 10,
      project_id: 1,
      title: "Vendor NDA",
      contract_type: "NDA",
      description: "Vendor confidentiality agreement",
      created_at: "2026-03-26T08:00:00Z",
      updated_at: "2026-03-26T08:00:00Z",
      ...overrides
    }
  };
}

function buildContractDraft(overrides = {}) {
  return {
    id: 501,
    contract_id: 10,
    draft_label: "vendor-v1",
    file_name: "vendor-v1.docx",
    file_path: "uploads/document-10/vendor-v1.docx",
    parse_status: "parsed",
    parsed_snapshot: null,
    uploaded_at: "2026-03-26T08:00:00Z",
    notes: "Initial vendor draft",
    uploaded_by_display_name: "Redline Tester",
    active_parse_run_id: 401,
    warning_count: 0,
    parser_version: "v1",
    ...overrides
  };
}

function buildContractCompareRun(overrides = {}) {
  return {
    id: 77,
    compare_version: "v1",
    compare_status: "completed",
    started_at: "2026-03-26T09:00:00Z",
    completed_at: "2026-03-26T09:00:01Z",
    source_parse_run_id: 401,
    target_parse_run_id: 402,
    is_stale: false,
    is_superseded: false,
    warning_count: 0,
    warnings: [],
    contract: buildContractPayload().data,
    source_draft: buildContractDraft({ id: 501, draft_label: "vendor-v1", active_parse_run_id: 401 }),
    target_draft: buildContractDraft({ id: 502, draft_label: "vendor-v2", active_parse_run_id: 402 }),
    summary: { total: 1, added: 0, removed: 0, modified: 1 },
    selected_clause_change_id: 990,
    has_ai_clause_risk_analyses: false,
    ...overrides
  };
}

function renderContractChat(path = "/contracts/10/chat") {
  return render(
    <AuthProvider initialSession={session}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route element={<ContractChatPage />} path="/contracts/:contractId/chat" />
          <Route element={<p>Contract Workspace Route</p>} path="/contracts/:contractId" />
        </Routes>
      </MemoryRouter>
    </AuthProvider>
  );
}

async function clickSendMessage() {
  const sendButton = screen.getByRole("button", { name: /send message/i });
  // Send stays disabled until the chat session and draft have loaded; an early click is ignored.
  await waitFor(() => expect(sendButton).not.toBeDisabled());
  fireEvent.click(sendButton);
}

describe("ContractChatPage", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn());
    window.localStorage.clear();
    window.sessionStorage.clear();
    Element.prototype.scrollIntoView = vi.fn();
  });

  afterEach(() => {
    cleanup();
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
  });

  test("creates a contract chat session and renders grounded answer citations", async () => {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/contracts/10") && method === "GET") {
        return Promise.resolve(jsonResponse(buildContractPayload()));
      }

      if (url.endsWith("/api/v1/contracts/10/drafts") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [buildContractDraft()] }));
      }

      if (isContractCompareRunsRequest(url) && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions") && method === "POST") {
        return Promise.resolve(
          jsonResponse(
            {
              data: {
                id: 701,
                contract_id: 10,
                draft_id: 501,
                title: "Vendor NDA Q&A",
                created_by_user_id: 1,
                created_at: "2026-03-26T09:00:00Z",
                updated_at: "2026-03-26T09:00:00Z"
              }
            },
            201
          )
        );
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions/701/attempts") && method === "POST") {
        return Promise.resolve(
          jsonResponse(
            {
              data: {
                session_id: 701,
                user_message: {
                  id: 801,
                  role: "user",
                  content: "What is the liability cap?",
                  citations: [],
                  provider_used: "local-rag",
                  created_at: "2026-03-26T09:00:05Z",
                  updated_at: "2026-03-26T09:00:05Z"
                },
                attempt: {
                  id: 901,
                  session_id: 701,
                  draft_id: 501,
                  user_message_id: 801,
                  supersedes_attempt_id: null,
                  status: "starting",
                  provider_used: null,
                  client_request_id: "req-test",
                  error_code: null,
                  error_detail: null,
                  created_at: "2026-03-26T09:00:05Z",
                  updated_at: "2026-03-26T09:00:05Z"
                },
                stream_endpoint: "/api/v1/contracts/10/chat/sessions/701/attempts/901/stream",
                cancel_endpoint: "/api/v1/contracts/10/chat/sessions/701/attempts/901/cancel"
              }
            },
            201
          )
        );
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions/701/attempts/901/stream") && method === "POST") {
        return Promise.resolve(
          streamResponse([
            "event: metadata\ndata: {\"attempt_id\":901,\"session_id\":701,\"sequence\":1}\n\n",
            "event: status\ndata: {\"attempt_id\":901,\"session_id\":701,\"sequence\":2,\"status\":\"grounding\"}\n\n",
            "event: delta\ndata: {\"attempt_id\":901,\"session_id\":701,\"sequence\":3,\"content\":\"The liability cap\"}\n\n",
            "event: delta\ndata: {\"attempt_id\":901,\"session_id\":701,\"sequence\":4,\"content\":\" is limited to $1,000,000.\"}\n\n",
            "event: citations\ndata: {\"attempt_id\":901,\"session_id\":701,\"sequence\":5,\"citations\":[{\"block_id\":9901,\"block_key\":\"blk-0001\",\"section_title\":\"Limitation of Liability\",\"surface_type\":\"body\",\"surface_key\":\"body-main\",\"content\":\"The liability cap is limited to $1,000,000.\"}]}\n\n",
            "event: done\ndata: {\"attempt_id\":901,\"session_id\":701,\"sequence\":6,\"assistant_message\":{\"id\":802,\"role\":\"assistant\",\"content\":\"The liability cap is limited to $1,000,000.\",\"citations\":[{\"block_id\":9901,\"block_key\":\"blk-0001\",\"section_title\":\"Limitation of Liability\",\"surface_type\":\"body\",\"surface_key\":\"body-main\",\"content\":\"The liability cap is limited to $1,000,000.\"}],\"provider_used\":\"local-rag\",\"created_at\":\"2026-03-26T09:00:06Z\",\"updated_at\":\"2026-03-26T09:00:06Z\"}}\n\n"
          ])
        );
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderContractChat();

    expect(await screen.findByRole("heading", { name: /contract chat/i })).toBeInTheDocument();
    expect(screen.getByRole("complementary", { name: /chat sessions/i })).toBeInTheDocument();
    expect(screen.getByRole("main", { name: /contract conversation/i })).toBeInTheDocument();
    expect(screen.getByRole("complementary", { name: /source evidence/i })).toBeInTheDocument();
    expect(screen.getByText(/ready for grounded q&a/i)).toBeInTheDocument();
    expect(screen.getByText(/session memory/i)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /source evidence/i })).toBeInTheDocument();
    expect(screen.getByLabelText(/back to contract/i)).toHaveAttribute("href", "/contracts/98FqgR");
    expect(await screen.findByRole("option", { name: "vendor-v1" })).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/ask about this contract/i), {
      target: { value: "What is the liability cap?" }
    });
    await clickSendMessage();

    await waitFor(() => {
      expect(screen.getAllByText(/limited to \$1,000,000/i).length).toBeGreaterThan(0);
      expect(screen.getAllByText(/limitation of liability/i).length).toBeGreaterThan(0);
    });
    expect(screen.getByText(/local · current draft/i)).toBeInTheDocument();

    await waitFor(() => {
      const sessionCall = fetch.mock.calls.find(
        ([requestUrl, requestInit = {}]) =>
          String(requestUrl).endsWith("/api/v1/contracts/10/chat/sessions") &&
          (requestInit.method || "GET") === "POST"
      );
      expect(sessionCall).toBeTruthy();
    });

    const attemptCall = fetch.mock.calls.find(
      ([requestUrl, requestInit = {}]) =>
        String(requestUrl).endsWith("/api/v1/contracts/10/chat/sessions/701/attempts") &&
        (requestInit.method || "GET") === "POST"
    );
    expect(attemptCall).toBeTruthy();
    const [, requestInit] = attemptCall;
    const requestBody = JSON.parse(requestInit.body);
    expect(requestBody).toEqual({
      query: "What is the liability cap?",
      draft_id: 501,
      client_request_id: expect.any(String)
    });

    const streamCall = fetch.mock.calls.find(
      ([requestUrl, requestInit = {}]) =>
        String(requestUrl).endsWith("/api/v1/contracts/10/chat/sessions/701/attempts/901/stream") &&
        (requestInit.method || "GET") === "POST"
    );
    expect(streamCall).toBeTruthy();
  });

  test("creates compare-scoped chat sessions for questions across two drafts", async () => {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/contracts/10") && method === "GET") {
        return Promise.resolve(jsonResponse(buildContractPayload()));
      }

      if (url.endsWith("/api/v1/contracts/10/drafts") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              buildContractDraft({ id: 501, draft_label: "vendor-v1" }),
              buildContractDraft({ id: 502, draft_label: "vendor-v2" })
            ]
          })
        );
      }

      if (isContractCompareRunsRequest(url) && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [buildContractCompareRun()] }));
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions") && method === "POST") {
        return Promise.resolve(
          jsonResponse(
            {
              data: {
                id: 771,
                contract_id: 10,
                draft_id: 502,
                compare_run_id: 77,
                scope_type: "compare_run",
                title: "vendor-v1 -> vendor-v2 Q&A",
                created_by_user_id: 1,
                created_at: "2026-03-26T09:00:00Z",
                updated_at: "2026-03-26T09:00:00Z"
              }
            },
            201
          )
        );
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions/771/attempts") && method === "POST") {
        return Promise.resolve(
          jsonResponse(
            {
              data: {
                session_id: 771,
                user_message: {
                  id: 881,
                  role: "user",
                  content: "What changed in the liability cap?",
                  citations: [],
                  provider_used: null,
                  created_at: "2026-03-26T09:00:05Z",
                  updated_at: "2026-03-26T09:00:05Z"
                },
                attempt: {
                  id: 981,
                  session_id: 771,
                  draft_id: 502,
                  user_message_id: 881,
                  supersedes_attempt_id: null,
                  status: "starting",
                  provider_used: null,
                  client_request_id: "req-compare",
                  error_code: null,
                  error_detail: null,
                  created_at: "2026-03-26T09:00:05Z",
                  updated_at: "2026-03-26T09:00:05Z"
                },
                stream_endpoint: "/api/v1/contracts/10/chat/sessions/771/attempts/981/stream",
                cancel_endpoint: "/api/v1/contracts/10/chat/sessions/771/attempts/981/cancel"
              }
            },
            201
          )
        );
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions/771/attempts/981/stream") && method === "POST") {
        return Promise.resolve(
          streamResponse([
            "event: metadata\ndata: {\"attempt_id\":981,\"session_id\":771,\"sequence\":1}\n\n",
            "event: delta\ndata: {\"attempt_id\":981,\"session_id\":771,\"sequence\":2,\"content\":\"The liability cap changed from $100,000 to $250,000.\"}\n\n",
            "event: citations\ndata: {\"attempt_id\":981,\"session_id\":771,\"sequence\":3,\"citations\":[{\"block_id\":9901,\"block_key\":\"src-1\",\"section_title\":\"Liability\",\"surface_type\":\"body\",\"surface_key\":\"body-main\",\"content\":\"The liability cap is $100,000.\",\"source_label\":\"source\",\"compare_run_id\":77,\"change_item_id\":990},{\"block_id\":9902,\"block_key\":\"tgt-1\",\"section_title\":\"Liability\",\"surface_type\":\"body\",\"surface_key\":\"body-main\",\"content\":\"The liability cap is $250,000.\",\"source_label\":\"target\",\"compare_run_id\":77,\"change_item_id\":990}]}\n\n",
            "event: done\ndata: {\"attempt_id\":981,\"session_id\":771,\"sequence\":4,\"assistant_message\":{\"id\":882,\"role\":\"assistant\",\"content\":\"The liability cap changed from $100,000 to $250,000.\",\"citations\":[{\"block_id\":9901,\"block_key\":\"src-1\",\"section_title\":\"Liability\",\"surface_type\":\"body\",\"surface_key\":\"body-main\",\"content\":\"The liability cap is $100,000.\",\"source_label\":\"source\",\"compare_run_id\":77,\"change_item_id\":990},{\"block_id\":9902,\"block_key\":\"tgt-1\",\"section_title\":\"Liability\",\"surface_type\":\"body\",\"surface_key\":\"body-main\",\"content\":\"The liability cap is $250,000.\",\"source_label\":\"target\",\"compare_run_id\":77,\"change_item_id\":990}],\"provider_used\":\"gemini:contract-chat\",\"created_at\":\"2026-03-26T09:00:06Z\",\"updated_at\":\"2026-03-26T09:00:06Z\"}}\n\n"
          ])
        );
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderContractChat();

    const compareChangesButton = await screen.findByRole("button", { name: /compare changes/i });
    await waitFor(() => expect(compareChangesButton).toBeEnabled());
    fireEvent.click(compareChangesButton);
    expect(screen.getByRole("combobox", { name: /compare run/i })).toHaveValue("77");

    fireEvent.change(screen.getByLabelText(/ask about this contract/i), {
      target: { value: "What changed in the liability cap?" }
    });
    await clickSendMessage();

    expect(await screen.findByText(/changed from \$100,000 to \$250,000/i)).toBeInTheDocument();
    expect(screen.getByText(/gemini · compare changes/i)).toBeInTheDocument();
    expect(screen.getAllByText(/source/i).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/target/i).length).toBeGreaterThan(0);

    const sessionCall = fetch.mock.calls.find(
      ([requestUrl, requestInit = {}]) =>
        String(requestUrl).endsWith("/api/v1/contracts/10/chat/sessions") &&
        (requestInit.method || "GET") === "POST"
    );
    expect(JSON.parse(sessionCall[1].body)).toEqual({
      draft_id: 502,
      compare_run_id: 77,
      title: "vendor-v1 -> vendor-v2 Q&A"
    });

    const attemptCall = fetch.mock.calls.find(
      ([requestUrl, requestInit = {}]) =>
        String(requestUrl).endsWith("/api/v1/contracts/10/chat/sessions/771/attempts") &&
        (requestInit.method || "GET") === "POST"
    );
    expect(JSON.parse(attemptCall[1].body)).toMatchObject({
      query: "What changed in the liability cap?",
      draft_id: 502
    });
  });

  test("shows only the latest compare run for each draft pair", async () => {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/contracts/10") && method === "GET") {
        return Promise.resolve(jsonResponse(buildContractPayload()));
      }

      if (url.endsWith("/api/v1/contracts/10/drafts") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              buildContractDraft({ id: 501, draft_label: "vendor-v1" }),
              buildContractDraft({ id: 502, draft_label: "vendor-v2" })
            ]
          })
        );
      }

      if (isContractCompareRunsRequest(url) && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              buildContractCompareRun({ id: 77 }),
              buildContractCompareRun({ id: 78 })
            ]
          })
        );
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderContractChat();

    const compareChangesButton = await screen.findByRole("button", { name: /compare changes/i });
    await waitFor(() => expect(compareChangesButton).toBeEnabled());
    fireEvent.click(compareChangesButton);

    const compareRunSelect = screen.getByRole("combobox", { name: /compare run/i });
    const options = within(compareRunSelect).getAllByRole("option");
    expect(options.map(option => option.textContent)).toEqual(["Choose compare run", "vendor-v1 -> vendor-v2"]);
    expect(options.map(option => option.value)).toEqual(["", "78"]);
    expect(screen.getByText(/latest fresh compare changes for each draft pair/i)).toBeInTheDocument();

    const compareRunsCall = fetch.mock.calls.find(([requestUrl]) => isContractCompareRunsRequest(requestUrl));
    expect(contractCompareRunsSearchParams(compareRunsCall[0]).get("latest_per_pair")).toBe("true");
    expect(contractCompareRunsSearchParams(compareRunsCall[0]).get("fresh_only")).toBe("true");
  });

  test("hides stale compare runs from new compare Q&A selection", async () => {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/contracts/10") && method === "GET") {
        return Promise.resolve(jsonResponse(buildContractPayload()));
      }

      if (url.endsWith("/api/v1/contracts/10/drafts") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              buildContractDraft({ id: 501, draft_label: "vendor-v1", active_parse_run_id: 401 }),
              buildContractDraft({ id: 502, draft_label: "vendor-v2", active_parse_run_id: 402 })
            ]
          })
        );
      }

      if (isContractCompareRunsRequest(url) && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              buildContractCompareRun({ id: 77 }),
              buildContractCompareRun({ id: 78, is_stale: true, target_parse_run_id: 399 })
            ]
          })
        );
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderContractChat();

    const compareChangesButton = await screen.findByRole("button", { name: /compare changes/i });
    await waitFor(() => expect(compareChangesButton).toBeEnabled());
    fireEvent.click(compareChangesButton);

    const compareRunSelect = screen.getByRole("combobox", { name: /compare run/i });
    const options = within(compareRunSelect).getAllByRole("option");
    expect(options.map(option => option.value)).toEqual(["", "77"]);
    expect(screen.queryByRole("option", { name: /run #78/i })).not.toBeInTheDocument();
  });

  test("keeps stale historical compare sessions readable but blocks new questions", async () => {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/contracts/10") && method === "GET") {
        return Promise.resolve(jsonResponse(buildContractPayload()));
      }

      if (url.endsWith("/api/v1/contracts/10/drafts") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              buildContractDraft({ id: 501, draft_label: "vendor-v1", active_parse_run_id: 401 }),
              buildContractDraft({ id: 502, draft_label: "vendor-v2", active_parse_run_id: 402 })
            ]
          })
        );
      }

      if (isContractCompareRunsRequest(url) && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              buildContractCompareRun({ id: 78 })
            ]
          })
        );
      }

      if (url.endsWith("/api/v1/contract-compare-runs/77") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: buildContractCompareRun({ id: 77, is_stale: true, target_parse_run_id: 399 })
          })
        );
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              {
                id: 771,
                contract_id: 10,
                draft_id: 502,
                compare_run_id: 77,
                scope_type: "compare_run",
                title: "vendor-v1 -> vendor-v2 Q&A",
                created_by_user_id: 1,
                created_at: "2026-03-26T09:00:00Z",
                updated_at: "2026-03-26T09:00:00Z"
              }
            ]
          })
        );
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions/771/messages") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              {
                id: 881,
                role: "assistant",
                content: "Earlier compare answer from the old parse snapshot.",
                citations: [],
                provider_used: "local-compare",
                created_at: "2026-03-26T09:00:05Z",
                updated_at: "2026-03-26T09:00:05Z"
              }
            ]
          })
        );
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderContractChat();

    expect(await screen.findByText(/earlier compare answer/i)).toBeInTheDocument();
    expect(screen.getByText(/local · compare fallback/i)).toBeInTheDocument();
    const compareRunSelect = screen.getByRole("combobox", { name: /compare run/i });
    expect(compareRunSelect).toHaveValue("77");
    expect(screen.getByRole("option", { name: /stale, run #77/i })).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/ask about this contract/i), {
      target: { value: "What changed now?" }
    });
    await clickSendMessage();

    expect(await screen.findByText(/asking compare questions/i)).toBeInTheDocument();
    expect(fetch.mock.calls.some(([requestUrl, requestInit = {}]) =>
      String(requestUrl).endsWith("/api/v1/contracts/10/chat/sessions/771/attempts") &&
      (requestInit.method || "GET") === "POST"
    )).toBe(false);
  });

  test("keeps superseded historical compare sessions readable but blocks new questions", async () => {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/contracts/10") && method === "GET") {
        return Promise.resolve(jsonResponse(buildContractPayload()));
      }

      if (url.endsWith("/api/v1/contracts/10/drafts") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              buildContractDraft({ id: 501, draft_label: "vendor-v1", active_parse_run_id: 401 }),
              buildContractDraft({ id: 502, draft_label: "vendor-v2", active_parse_run_id: 402 })
            ]
          })
        );
      }

      if (isContractCompareRunsRequest(url) && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [buildContractCompareRun({ id: 78 })] }));
      }

      if (url.endsWith("/api/v1/contract-compare-runs/77") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: buildContractCompareRun({ id: 77, is_superseded: true })
          })
        );
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              {
                id: 771,
                contract_id: 10,
                draft_id: 502,
                compare_run_id: 77,
                scope_type: "compare_run",
                title: "vendor-v1 -> vendor-v2 Q&A",
                created_by_user_id: 1,
                created_at: "2026-03-26T09:00:00Z",
                updated_at: "2026-03-26T09:00:00Z"
              }
            ]
          })
        );
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions/771/messages") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              {
                id: 881,
                role: "assistant",
                content: "Earlier compare answer from the superseded run.",
                citations: [],
                provider_used: "local-compare",
                created_at: "2026-03-26T09:00:05Z",
                updated_at: "2026-03-26T09:00:05Z"
              }
            ]
          })
        );
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderContractChat();

    expect(await screen.findByText(/earlier compare answer from the superseded run/i)).toBeInTheDocument();
    const compareRunSelect = screen.getByRole("combobox", { name: /compare run/i });
    expect(compareRunSelect).toHaveValue("77");
    expect(screen.getByRole("option", { name: /superseded, run #77/i })).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/ask about this contract/i), {
      target: { value: "What changed now?" }
    });
    await clickSendMessage();

    expect(await screen.findByText(/before asking compare questions/i)).toBeInTheDocument();
    expect(fetch.mock.calls.some(([requestUrl, requestInit = {}]) =>
      String(requestUrl).endsWith("/api/v1/contracts/10/chat/sessions/771/attempts") &&
      (requestInit.method || "GET") === "POST"
    )).toBe(false);
  });

  test("uses production session memory copy", async () => {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/contracts/10") && method === "GET") {
        return Promise.resolve(jsonResponse(buildContractPayload()));
      }

      if (url.endsWith("/api/v1/contracts/10/drafts") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [buildContractDraft()] }));
      }

      if (isContractCompareRunsRequest(url) && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderContractChat();

    expect(await screen.findByText("Session memory")).toBeInTheDocument();
    expect(screen.queryByText("Test session memory")).not.toBeInTheDocument();
  });

  test("stops an active stream and retries in the same answer bubble", async () => {
    let attemptCreateCount = 0;

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/contracts/10") && method === "GET") {
        return Promise.resolve(jsonResponse(buildContractPayload()));
      }

      if (url.endsWith("/api/v1/contracts/10/drafts") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [buildContractDraft()] }));
      }

      if (isContractCompareRunsRequest(url) && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions") && method === "POST") {
        return Promise.resolve(
          jsonResponse(
            {
              data: {
                id: 701,
                contract_id: 10,
                draft_id: 501,
                title: "Vendor NDA Q&A",
                created_by_user_id: 1,
                created_at: "2026-03-26T09:00:00Z",
                updated_at: "2026-03-26T09:00:00Z"
              }
            },
            201
          )
        );
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions/701/attempts") && method === "POST") {
        attemptCreateCount += 1;
        const isRetry = attemptCreateCount === 2;
        const attemptId = isRetry ? 902 : 901;
        return Promise.resolve(
          jsonResponse(
            {
              data: {
                session_id: 701,
                user_message: {
                  id: isRetry ? 803 : 801,
                  role: "user",
                  content: "What is the liability cap?",
                  citations: [],
                  provider_used: null,
                  created_at: "2026-03-26T09:00:05Z",
                  updated_at: "2026-03-26T09:00:05Z"
                },
                attempt: {
                  id: attemptId,
                  session_id: 701,
                  draft_id: 501,
                  user_message_id: isRetry ? 803 : 801,
                  supersedes_attempt_id: isRetry ? 901 : null,
                  status: "starting",
                  provider_used: null,
                  client_request_id: isRetry ? "req-retry" : "req-stop",
                  error_code: null,
                  error_detail: null,
                  created_at: "2026-03-26T09:00:05Z",
                  updated_at: "2026-03-26T09:00:05Z"
                },
                stream_endpoint: `/api/v1/contracts/10/chat/sessions/701/attempts/${attemptId}/stream`,
                cancel_endpoint: `/api/v1/contracts/10/chat/sessions/701/attempts/${attemptId}/cancel`
              }
            },
            201
          )
        );
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions/701/attempts/901/stream") && method === "POST") {
        return Promise.resolve(
          cancellableStreamResponse(
            [
              "event: metadata\ndata: {\"attempt_id\":901,\"session_id\":701,\"sequence\":1}\n\n",
              "event: status\ndata: {\"attempt_id\":901,\"session_id\":701,\"sequence\":2,\"status\":\"answering\"}\n\n",
              "event: delta\ndata: {\"attempt_id\":901,\"session_id\":701,\"sequence\":3,\"content\":\"The liability cap\"}\n\n"
            ],
            init.signal
          )
        );
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions/701/attempts/901/cancel") && method === "POST") {
        return Promise.resolve(
          jsonResponse({
            data: {
              id: 901,
              session_id: 701,
              draft_id: 501,
              user_message_id: 801,
              supersedes_attempt_id: null,
              status: "cancelling",
              provider_used: null,
              client_request_id: "req-stop",
              error_code: null,
              error_detail: null,
              created_at: "2026-03-26T09:00:05Z",
              updated_at: "2026-03-26T09:00:06Z"
            }
          })
        );
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions/701/attempts/902/stream") && method === "POST") {
        return Promise.resolve(
          streamResponse([
            "event: metadata\ndata: {\"attempt_id\":902,\"session_id\":701,\"sequence\":1}\n\n",
            "event: delta\ndata: {\"attempt_id\":902,\"session_id\":701,\"sequence\":2,\"content\":\"The liability cap is capped at monthly fees.\"}\n\n",
            "event: done\ndata: {\"attempt_id\":902,\"session_id\":701,\"sequence\":3,\"assistant_message\":{\"id\":804,\"role\":\"assistant\",\"content\":\"The liability cap is capped at monthly fees.\",\"citations\":[],\"provider_used\":\"local-rag\",\"created_at\":\"2026-03-26T09:00:07Z\",\"updated_at\":\"2026-03-26T09:00:07Z\"}}\n\n"
          ])
        );
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderContractChat();

    fireEvent.change(await screen.findByLabelText(/ask about this contract/i), {
      target: { value: "What is the liability cap?" }
    });
    await clickSendMessage();

    expect(await screen.findByText("The liability cap")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /new session/i })).toBeDisabled();
    expect(screen.getByRole("combobox", { name: /parsed draft/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /vendor nda q&a/i })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: /stop/i }));

    await waitFor(() => {
      const cancelCall = fetch.mock.calls.find(
        ([requestUrl, requestInit = {}]) =>
          String(requestUrl).endsWith("/api/v1/contracts/10/chat/sessions/701/attempts/901/cancel") &&
          (requestInit.method || "GET") === "POST"
      );
      expect(cancelCall).toBeTruthy();
    });

    await waitFor(() => {
      expect(screen.getAllByTestId("bubble-stopped-badge").length).toBeGreaterThan(0);
    });
    expect((await screen.findAllByRole("button", { name: /retry answer/i })).length).toBeGreaterThan(0);

    fireEvent.click(screen.getAllByRole("button", { name: /retry answer/i })[0]);

    expect(await screen.findByText("The liability cap is capped at monthly fees.")).toBeInTheDocument();
    expect(screen.queryAllByTestId("bubble-stopped-badge")).toHaveLength(0);

    const retryAttemptCall = fetch.mock.calls.filter(
      ([requestUrl, requestInit = {}]) =>
        String(requestUrl).endsWith("/api/v1/contracts/10/chat/sessions/701/attempts") &&
        (requestInit.method || "GET") === "POST"
    )[1];
    expect(JSON.parse(retryAttemptCall[1].body)).toEqual({
      query: "What is the liability cap?",
      draft_id: 501,
      client_request_id: expect.any(String),
      supersedes_attempt_id: 901
    });
  });

  test("restores a stopped partial answer from local storage after reload", async () => {
    let sessionCreated = false;

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/contracts/10") && method === "GET") {
        return Promise.resolve(jsonResponse(buildContractPayload()));
      }

      if (url.endsWith("/api/v1/contracts/10/drafts") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [buildContractDraft()] }));
      }

      if (isContractCompareRunsRequest(url) && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: sessionCreated
              ? [
                {
                  id: 701,
                  contract_id: 10,
                  draft_id: 501,
                  title: "Vendor NDA Q&A",
                  created_by_user_id: 1,
                  created_at: "2026-03-26T09:00:00Z",
                  updated_at: "2026-03-26T09:00:00Z"
                }
              ]
              : []
          })
        );
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions") && method === "POST") {
        sessionCreated = true;
        return Promise.resolve(
          jsonResponse(
            {
              data: {
                id: 701,
                contract_id: 10,
                draft_id: 501,
                title: "Vendor NDA Q&A",
                created_by_user_id: 1,
                created_at: "2026-03-26T09:00:00Z",
                updated_at: "2026-03-26T09:00:00Z"
              }
            },
            201
          )
        );
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions/701/messages") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              {
                id: 801,
                role: "user",
                content: "What is the liability cap?",
                citations: [],
                provider_used: null,
                created_at: "2026-03-26T09:00:05Z",
                updated_at: "2026-03-26T09:00:05Z"
              }
            ]
          })
        );
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions/701/attempts") && method === "POST") {
        return Promise.resolve(
          jsonResponse(
            {
              data: {
                session_id: 701,
                user_message: {
                  id: 801,
                  role: "user",
                  content: "What is the liability cap?",
                  citations: [],
                  provider_used: null,
                  created_at: "2026-03-26T09:00:05Z",
                  updated_at: "2026-03-26T09:00:05Z"
                },
                attempt: {
                  id: 901,
                  session_id: 701,
                  draft_id: 501,
                  user_message_id: 801,
                  supersedes_attempt_id: null,
                  status: "starting",
                  provider_used: null,
                  client_request_id: "req-stop",
                  error_code: null,
                  error_detail: null,
                  created_at: "2026-03-26T09:00:05Z",
                  updated_at: "2026-03-26T09:00:05Z"
                },
                stream_endpoint: "/api/v1/contracts/10/chat/sessions/701/attempts/901/stream",
                cancel_endpoint: "/api/v1/contracts/10/chat/sessions/701/attempts/901/cancel"
              }
            },
            201
          )
        );
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions/701/attempts/901/stream") && method === "POST") {
        return Promise.resolve(
          cancellableStreamResponse(
            [
              "event: metadata\ndata: {\"attempt_id\":901,\"session_id\":701,\"sequence\":1}\n\n",
              "event: delta\ndata: {\"attempt_id\":901,\"session_id\":701,\"sequence\":2,\"content\":\"The liability cap\"}\n\n"
            ],
            init.signal
          )
        );
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions/701/attempts/901/cancel") && method === "POST") {
        return Promise.resolve(
          jsonResponse({
            data: {
              id: 901,
              session_id: 701,
              draft_id: 501,
              user_message_id: 801,
              supersedes_attempt_id: null,
              status: "cancelled",
              provider_used: null,
              client_request_id: "req-stop",
              error_code: null,
              error_detail: null,
              created_at: "2026-03-26T09:00:05Z",
              updated_at: "2026-03-26T09:00:06Z"
            }
          })
        );
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    const firstRender = renderContractChat();

    fireEvent.change(await screen.findByLabelText(/ask about this contract/i), {
      target: { value: "What is the liability cap?" }
    });
    await clickSendMessage();

    expect(await screen.findByText("The liability cap")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /stop/i }));
    expect((await screen.findAllByTestId("bubble-stopped-badge")).length).toBeGreaterThan(0);
    expect(window.sessionStorage.getItem("redline.contractChat.partial.1.10.701")).toBeTruthy();
    expect(window.localStorage.getItem("redline.contractChat.partial.10.701")).toBeNull();
    expect(window.localStorage.getItem("redline.contractChat.partial.1.10.701")).toBeNull();

    firstRender.unmount();
    renderContractChat();

    expect(await screen.findByText("The liability cap")).toBeInTheDocument();
    expect(screen.getAllByTestId("bubble-stopped-badge").length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: /retry answer/i })).toBeInTheDocument();
  });

  test("uses JSON chat fallback when streaming is disabled by env", async () => {
    vi.stubEnv("VITE_CONTRACT_CHAT_STREAMING_ENABLED", "false");

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/contracts/10") && method === "GET") {
        return Promise.resolve(jsonResponse(buildContractPayload()));
      }

      if (url.endsWith("/api/v1/contracts/10/drafts") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [buildContractDraft()] }));
      }

      if (isContractCompareRunsRequest(url) && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions") && method === "POST") {
        return Promise.resolve(
          jsonResponse(
            {
              data: {
                id: 701,
                contract_id: 10,
                draft_id: 501,
                title: "Vendor NDA Q&A",
                created_by_user_id: 1,
                created_at: "2026-03-26T09:00:00Z",
                updated_at: "2026-03-26T09:00:00Z"
              }
            },
            201
          )
        );
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions/701/messages") && method === "POST") {
        return Promise.resolve(
          jsonResponse(
            {
              data: {
                session_id: 701,
                user_message: {
                  id: 801,
                  role: "user",
                  content: "What is the liability cap?",
                  citations: [],
                  provider_used: null,
                  created_at: "2026-03-26T09:00:05Z",
                  updated_at: "2026-03-26T09:00:05Z"
                },
                assistant_message: {
                  id: 802,
                  role: "assistant",
                  content: "The liability cap is limited to $1,000,000.",
                  citations: [
                    {
                      block_id: 9901,
                      block_key: "blk-0001",
                      section_title: "Limitation of Liability",
                      surface_type: "body",
                      surface_key: "body-main",
                      content: "The liability cap is limited to $1,000,000."
                    }
                  ],
                  provider_used: "local-rag",
                  created_at: "2026-03-26T09:00:06Z",
                  updated_at: "2026-03-26T09:00:06Z"
                }
              }
            },
            201
          )
        );
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderContractChat();

    fireEvent.change(await screen.findByLabelText(/ask about this contract/i), {
      target: { value: "What is the liability cap?" }
    });
    await clickSendMessage();

    expect((await screen.findAllByText("The liability cap is limited to $1,000,000.")).length).toBeGreaterThan(0);
    expect(screen.getAllByText("Limitation of Liability").length).toBeGreaterThan(0);

    const attemptCalls = fetch.mock.calls.filter(
      ([requestUrl]) => String(requestUrl).includes("/attempts")
    );
    expect(attemptCalls).toHaveLength(0);
  });

  test("shows session status badges and citation evidence panel", async () => {
    window.sessionStorage.setItem(
      "redline.contractChat.partial.1.10.702",
      JSON.stringify({
        id: "attempt-901",
        attempt_id: 901,
        session_id: 702,
        draft_id: 501,
        source_query: "What is the liability cap?",
        role: "assistant",
        content: "The liability cap",
        citations: [],
        provider_used: null,
        created_at: "2026-03-26T10:00:05Z",
        updated_at: "2026-03-26T10:00:06Z",
        streaming: false,
        stopped: true,
        failed: false,
        status: "cancelled",
        status_label: "Stopped"
      })
    );

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/contracts/10") && method === "GET") {
        return Promise.resolve(jsonResponse(buildContractPayload()));
      }

      if (url.endsWith("/api/v1/contracts/10/drafts") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [buildContractDraft()] }));
      }

      if (isContractCompareRunsRequest(url) && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              {
                id: 701,
                contract_id: 10,
                draft_id: 501,
                title: "Stopped Review",
                created_by_user_id: 1,
                created_at: "2026-03-26T09:00:00Z",
                updated_at: "2026-03-26T09:00:00Z"
              },
              {
                id: 702,
                contract_id: 10,
                draft_id: 501,
                title: "Completed Review",
                created_by_user_id: 1,
                created_at: "2026-03-26T10:00:00Z",
                updated_at: "2026-03-26T10:00:00Z"
              }
            ]
          })
        );
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions/702/messages") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              {
                id: 810,
                role: "user",
                content: "What is the liability cap?",
                citations: [],
                provider_used: null,
                created_at: "2026-03-26T10:00:05Z",
                updated_at: "2026-03-26T10:00:05Z"
              },
              {
                id: 811,
                role: "assistant",
                content: "The liability cap is limited to $1,000,000.",
                citations: [
                  {
                    block_id: 9901,
                    block_key: "blk-0001",
                    section_title: "Limitation of Liability",
                    surface_type: "body",
                    surface_key: "body-main",
                    content: "The liability cap is limited to $1,000,000."
                  }
                ],
                provider_used: "local-rag",
                created_at: "2026-03-26T10:00:06Z",
                updated_at: "2026-03-26T10:00:06Z"
              }
            ]
          })
        );
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderContractChat();

    expect(await screen.findByText("Completed Review")).toBeInTheDocument();
    expect(screen.getByText("Stopped Review")).toBeInTheDocument();
    expect(screen.getAllByText("Stopped").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Ready").length).toBeGreaterThan(0);

    expect(screen.getByRole("heading", { name: /source evidence/i })).toBeInTheDocument();
    expect(screen.getAllByText("Limitation of Liability").length).toBeGreaterThan(0);
    expect(screen.getAllByText("body-main").length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: /inspect citation limitation of liability/i })).toBeInTheDocument();
  });

  test("rejects invalid contract ID without making API calls", async () => {
    renderContractChat("/contracts/foobar/chat");

    expect(await screen.findByText(/invalid contract id/i)).toBeInTheDocument();
    const resourceCalls = fetch.mock.calls.filter(([url]) => !String(url).includes("/api/v1/auth/my-invitations"));
    expect(resourceCalls).toEqual([]);
  });

  test("syncs ActiveProjectContext when deep-linking directly to contract Q&A", async () => {
    function ActiveProjectProbe() {
      const { activeProject } = useActiveProject();
      return <span data-testid="active-project-probe">{activeProject ? `${activeProject.id}:${activeProject.name}` : "none"}</span>;
    }

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";
      if (url.endsWith("/api/v1/contracts/10") && method === "GET") {
        return Promise.resolve(jsonResponse(buildContractPayload({ project_id: 9 })));
      }
      if (url.endsWith("/api/v1/contracts/10/drafts") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      if (isContractCompareRunsRequest(url) && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      if (url.endsWith("/api/v1/contracts/10/chat/sessions") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    render(
      <AuthProvider initialSession={session}>
        <ActiveProjectProvider>
          <ActiveProjectProbe />
          <MemoryRouter initialEntries={["/contracts/10/chat"]}>
            <Routes>
              <Route element={<ContractChatPage />} path="/contracts/:contractId/chat" />
            </Routes>
          </MemoryRouter>
        </ActiveProjectProvider>
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByTestId("active-project-probe")).toHaveTextContent("9:Project #9");
    });
  });

  test("aborts active stream and resets all contract-scoped state when switching contractId", async () => {
    let streamSignal = null;

    function ContractSwitcher() {
      const navigate = useNavigate();
      return (
        <button type="button" onClick={() => navigate("/contracts/20/chat")}>
          Switch to contract 20
        </button>
      );
    }

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      // Contract 10 endpoints
      if (url.endsWith("/api/v1/contracts/10") && method === "GET") {
        return Promise.resolve(jsonResponse(buildContractPayload({ id: 10, title: "Contract Ten" })));
      }
      if (url.endsWith("/api/v1/contracts/10/drafts") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [buildContractDraft({ id: 501, contract_id: 10, draft_label: "ten-v1" })]
          })
        );
      }
      if (url.includes("/api/v1/contracts/10/compare-runs") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              buildContractCompareRun({
                id: 77,
                source_draft: buildContractDraft({ id: 501, contract_id: 10, draft_label: "ten-v1" }),
                target_draft: buildContractDraft({ id: 502, contract_id: 10, draft_label: "ten-v2" })
              })
            ]
          })
        );
      }
      if (url.endsWith("/api/v1/contracts/10/chat/sessions") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              {
                id: 701,
                contract_id: 10,
                draft_id: 501,
                title: "Contract 10 Session",
                created_by_user_id: 1,
                created_at: "2026-03-26T09:00:00Z",
                updated_at: "2026-03-26T09:00:00Z"
              }
            ]
          })
        );
      }
      if (url.endsWith("/api/v1/contracts/10/chat/sessions/701/messages") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              {
                id: 801,
                role: "user",
                content: "Old question for contract 10",
                citations: [],
                provider_used: null,
                created_at: "2026-03-26T09:00:05Z",
                updated_at: "2026-03-26T09:00:05Z"
              },
              {
                id: 802,
                role: "assistant",
                content: "Old answer for contract 10",
                citations: [
                  {
                    block_id: 9901,
                    block_key: "blk-10",
                    section_title: "Contract Ten Liability",
                    surface_type: "body",
                    surface_key: "body-main",
                    content: "Contract 10 evidence snippet."
                  }
                ],
                provider_used: "local-rag",
                created_at: "2026-03-26T09:00:06Z",
                updated_at: "2026-03-26T09:00:06Z"
              }
            ]
          })
        );
      }
      if (url.endsWith("/api/v1/contracts/10/chat/sessions/701/attempts") && method === "POST") {
        return Promise.resolve(
          jsonResponse(
            {
              data: {
                session_id: 701,
                user_message: {
                  id: 803,
                  role: "user",
                  content: "Streaming on contract 10",
                  citations: [],
                  provider_used: null,
                  created_at: "2026-03-26T09:01:00Z",
                  updated_at: "2026-03-26T09:01:00Z"
                },
                attempt: {
                  id: 901,
                  session_id: 701,
                  draft_id: 501,
                  user_message_id: 803,
                  supersedes_attempt_id: null,
                  status: "starting",
                  provider_used: null,
                  client_request_id: "req-switch",
                  error_code: null,
                  error_detail: null,
                  created_at: "2026-03-26T09:01:00Z",
                  updated_at: "2026-03-26T09:01:00Z"
                },
                stream_endpoint: "/api/v1/contracts/10/chat/sessions/701/attempts/901/stream",
                cancel_endpoint: "/api/v1/contracts/10/chat/sessions/701/attempts/901/cancel"
              }
            },
            201
          )
        );
      }
      if (url.endsWith("/api/v1/contracts/10/chat/sessions/701/attempts/901/stream") && method === "POST") {
        streamSignal = init.signal;
        return Promise.resolve(
          cancellableStreamResponse(
            [
              "event: metadata\ndata: {\"attempt_id\":901,\"session_id\":701,\"sequence\":1}\n\n",
              "event: delta\ndata: {\"attempt_id\":901,\"session_id\":701,\"sequence\":2,\"content\":\"Partial answer from contract 10\"}\n\n"
            ],
            init.signal
          )
        );
      }

      // Contract 20 endpoints (empty sessions, different draft, different compare run)
      if (url.endsWith("/api/v1/contracts/20") && method === "GET") {
        return Promise.resolve(jsonResponse(buildContractPayload({ id: 20, title: "Contract Twenty" })));
      }
      if (url.endsWith("/api/v1/contracts/20/drafts") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [buildContractDraft({ id: 601, contract_id: 20, draft_label: "twenty-v1" })]
          })
        );
      }
      if (url.includes("/api/v1/contracts/20/compare-runs") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      if (url.endsWith("/api/v1/contracts/20/chat/sessions") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    render(
      <AuthProvider initialSession={session}>
        <MemoryRouter initialEntries={["/contracts/10/chat"]}>
          <ContractSwitcher />
          <Routes>
            <Route element={<ContractChatPage />} path="/contracts/:contractId/chat" />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    );

    expect(await screen.findByText("Old answer for contract 10")).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: /parsed draft/i })).toHaveValue("501");

    // Start an active stream on contract 10
    fireEvent.change(screen.getByLabelText(/ask about this contract/i), {
      target: { value: "Streaming on contract 10" }
    });
    await clickSendMessage();

    expect(await screen.findByText("Partial answer from contract 10")).toBeInTheDocument();
    expect(streamSignal).toBeTruthy();
    expect(streamSignal.aborted).toBe(false);

    // Switch route from contract 10 to contract 20
    fireEvent.click(screen.getByRole("button", { name: /switch to contract 20/i }));

    expect(streamSignal.aborted).toBe(true);
    // The heading exists before contract 20 loads, so wait for its text rather than its presence.
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /contract chat/i })).toHaveTextContent("Contract Twenty");
    });

    // All contract 10 state must be reset
    expect(screen.queryByText("Old question for contract 10")).not.toBeInTheDocument();
    expect(screen.queryByText("Old answer for contract 10")).not.toBeInTheDocument();
    expect(screen.queryByText("Partial answer from contract 10")).not.toBeInTheDocument();
    expect(screen.queryByText("Contract 10 Session")).not.toBeInTheDocument();
    expect(screen.queryByText("Contract Ten Liability")).not.toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: /parsed draft/i })).toHaveValue("601");
    expect(screen.getByLabelText(/ask about this contract/i)).toHaveValue("");
    expect(screen.getByRole("button", { name: /send message/i })).toBeEnabled();
    expect(screen.getByRole("button", { name: /compare changes/i })).toBeDisabled();
  });

  test("resets compare-run scope and ignores stale load responses after switching contractId", async () => {
    function ContractSwitcher() {
      const navigate = useNavigate();
      return (
        <button type="button" onClick={() => navigate("/contracts/20/chat")}>
          Switch to contract 20
        </button>
      );
    }

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/contracts/10") && method === "GET") {
        return Promise.resolve(jsonResponse(buildContractPayload({ id: 10, title: "Contract Ten" })));
      }
      if (url.endsWith("/api/v1/contracts/10/drafts") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              buildContractDraft({ id: 501, contract_id: 10, draft_label: "ten-v1" }),
              buildContractDraft({ id: 502, contract_id: 10, draft_label: "ten-v2" })
            ]
          })
        );
      }
      if (url.includes("/api/v1/contracts/10/compare-runs") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              buildContractCompareRun({
                id: 77,
                source_draft: buildContractDraft({ id: 501, contract_id: 10, draft_label: "ten-v1" }),
                target_draft: buildContractDraft({ id: 502, contract_id: 10, draft_label: "ten-v2" })
              })
            ]
          })
        );
      }
      if (url.endsWith("/api/v1/contracts/10/chat/sessions") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              {
                id: 771,
                contract_id: 10,
                draft_id: 502,
                compare_run_id: 77,
                scope_type: "compare_run",
                title: "Compare 10 Session",
                created_by_user_id: 1,
                created_at: "2026-03-26T09:00:00Z",
                updated_at: "2026-03-26T09:00:00Z"
              }
            ]
          })
        );
      }
      if (url.endsWith("/api/v1/contracts/10/chat/sessions/771/messages") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              {
                id: 881,
                role: "assistant",
                content: "Compare answer for contract 10",
                citations: [],
                provider_used: "local-compare",
                created_at: "2026-03-26T09:00:05Z",
                updated_at: "2026-03-26T09:00:05Z"
              }
            ]
          })
        );
      }

      if (url.endsWith("/api/v1/contracts/20") && method === "GET") {
        return Promise.resolve(jsonResponse(buildContractPayload({ id: 20, title: "Contract Twenty" })));
      }
      if (url.endsWith("/api/v1/contracts/20/drafts") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              buildContractDraft({ id: 601, contract_id: 20, draft_label: "twenty-v1" }),
              buildContractDraft({ id: 602, contract_id: 20, draft_label: "twenty-v2" })
            ]
          })
        );
      }
      if (url.includes("/api/v1/contracts/20/compare-runs") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              buildContractCompareRun({
                id: 88,
                source_draft: buildContractDraft({ id: 601, contract_id: 20, draft_label: "twenty-v1" }),
                target_draft: buildContractDraft({ id: 602, contract_id: 20, draft_label: "twenty-v2" })
              })
            ]
          })
        );
      }
      if (url.endsWith("/api/v1/contracts/20/chat/sessions") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    render(
      <AuthProvider initialSession={session}>
        <MemoryRouter initialEntries={["/contracts/10/chat"]}>
          <ContractSwitcher />
          <Routes>
            <Route element={<ContractChatPage />} path="/contracts/:contractId/chat" />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    );

    expect(await screen.findByText("Compare answer for contract 10")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /compare changes/i })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("combobox", { name: /compare run/i })).toHaveValue("77");

    // Switch to contract 20
    fireEvent.click(screen.getByRole("button", { name: /switch to contract 20/i }));

    // The heading exists before contract 20 loads, so wait for its text rather than its presence.
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /contract chat/i })).toHaveTextContent("Contract Twenty");
    });
    expect(screen.getByRole("button", { name: /current draft/i })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("combobox", { name: /parsed draft/i })).toHaveValue("601");
    expect(screen.queryByText("Compare answer for contract 10")).not.toBeInTheDocument();

    // Selecting Compare Changes on contract 20 must show contract 20's compare run (88), not 77
    fireEvent.click(screen.getByRole("button", { name: /compare changes/i }));
    expect(screen.getByRole("combobox", { name: /compare run/i })).toHaveValue("88");
    expect(screen.queryByRole("option", { name: /77/i })).not.toBeInTheDocument();
  });

  test("ignores late-resolving load response from previous contract after route switch", async () => {
    let resolveContract10;

    function ContractSwitcher() {
      const navigate = useNavigate();
      return (
        <button type="button" onClick={() => navigate("/contracts/20/chat")}>
          Switch to contract 20
        </button>
      );
    }

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/contracts/10") && method === "GET") {
        return new Promise((resolve) => {
          resolveContract10 = resolve;
        });
      }
      if (url.endsWith("/api/v1/contracts/10/drafts") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [buildContractDraft({ id: 501, contract_id: 10, draft_label: "ten-v1" })] }));
      }
      if (url.includes("/api/v1/contracts/10/compare-runs") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      if (url.endsWith("/api/v1/contracts/10/chat/sessions") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/contracts/20") && method === "GET") {
        return Promise.resolve(jsonResponse(buildContractPayload({ id: 20, title: "Contract Twenty" })));
      }
      if (url.endsWith("/api/v1/contracts/20/drafts") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [buildContractDraft({ id: 601, contract_id: 20, draft_label: "twenty-v1" })] }));
      }
      if (url.includes("/api/v1/contracts/20/compare-runs") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      if (url.endsWith("/api/v1/contracts/20/chat/sessions") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    render(
      <AuthProvider initialSession={session}>
        <MemoryRouter initialEntries={["/contracts/10/chat"]}>
          <ContractSwitcher />
          <Routes>
            <Route element={<ContractChatPage />} path="/contracts/:contractId/chat" />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    );

    await waitFor(() => expect(resolveContract10).toBeTypeOf("function"));

    // Switch to contract 20 BEFORE contract 10 finishes loading
    fireEvent.click(screen.getByRole("button", { name: /switch to contract 20/i }));

    // The heading exists before contract 20 loads, so wait for its text rather than its presence.
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /contract chat/i })).toHaveTextContent("Contract Twenty");
    });

    // Now resolve the stale contract 10 response
    resolveContract10(jsonResponse(buildContractPayload({ id: 10, title: "Stale Contract Ten" })));

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /contract chat/i })).toHaveTextContent("Contract Twenty");
    });
    expect(screen.queryByText("Stale Contract Ten")).not.toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: /parsed draft/i })).toHaveValue("601");
  });

  test("preserves selected historical session and scope without reloading workspace on 30s invitation poll ticks", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let invitationPollCount = 0;

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.endsWith("/api/v1/auth/my-invitations") && method === "GET") {
        invitationPollCount += 1;
        if (invitationPollCount >= 3) {
          return Promise.resolve(
            jsonResponse({
              data: [{ id: 99, project_id: 50, project_name: "New Invite", role: "reviewer" }]
            })
          );
        }
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.endsWith("/api/v1/contracts/10") && method === "GET") {
        return Promise.resolve(jsonResponse(buildContractPayload()));
      }

      if (url.endsWith("/api/v1/contracts/10/drafts") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              buildContractDraft({ id: 501, draft_label: "vendor-v1" }),
              buildContractDraft({ id: 502, draft_label: "vendor-v2" })
            ]
          })
        );
      }

      if (isContractCompareRunsRequest(url) && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              buildContractCompareRun({
                id: 77,
                source_draft: buildContractDraft({ id: 501, draft_label: "vendor-v1" }),
                target_draft: buildContractDraft({ id: 502, draft_label: "vendor-v2" })
              })
            ]
          })
        );
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              {
                id: 701,
                contract_id: 10,
                draft_id: 501,
                compare_run_id: null,
                scope_type: "draft",
                title: "Historical Draft Session",
                created_by_user_id: 1,
                created_at: "2026-03-26T08:00:00Z",
                updated_at: "2026-03-26T08:00:00Z"
              },
              {
                id: 702,
                contract_id: 10,
                draft_id: 502,
                compare_run_id: 77,
                scope_type: "compare_run",
                title: "Latest Compare Session",
                created_by_user_id: 1,
                created_at: "2026-03-26T09:00:00Z",
                updated_at: "2026-03-26T09:00:00Z"
              }
            ]
          })
        );
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions/701/messages") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              {
                id: 801,
                role: "assistant",
                content: "Historical draft answer",
                citations: [],
                provider_used: "local-rag",
                created_at: "2026-03-26T08:00:05Z",
                updated_at: "2026-03-26T08:00:05Z"
              }
            ]
          })
        );
      }

      if (url.endsWith("/api/v1/contracts/10/chat/sessions/702/messages") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              {
                id: 802,
                role: "assistant",
                content: "Latest compare answer",
                citations: [],
                provider_used: "local-compare",
                created_at: "2026-03-26T09:00:05Z",
                updated_at: "2026-03-26T09:00:05Z"
              }
            ]
          })
        );
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    renderContractChat();

    expect(await screen.findByText("Latest compare answer")).toBeInTheDocument();

    // Select the older historical draft session
    fireEvent.click(screen.getByRole("button", { name: /historical draft session/i }));
    expect(await screen.findByText("Historical draft answer")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /current draft/i })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("combobox", { name: /parsed draft/i })).toHaveValue("501");

    const contractCallsBefore = fetch.mock.calls.filter(([u]) => String(u).endsWith("/api/v1/contracts/10")).length;
    const sessionCallsBefore = fetch.mock.calls.filter(([u]) =>
      String(u).endsWith("/api/v1/contracts/10/chat/sessions")
    ).length;

    // Trigger 30s unchanged poll and 60s changed-invitation poll
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });

    expect(invitationPollCount).toBeGreaterThanOrEqual(3);
    expect(fetch.mock.calls.filter(([u]) => String(u).endsWith("/api/v1/contracts/10")).length).toBe(
      contractCallsBefore
    );
    expect(fetch.mock.calls.filter(([u]) => String(u).endsWith("/api/v1/contracts/10/chat/sessions")).length).toBe(
      sessionCallsBefore
    );
    expect(screen.getByText("Historical draft answer")).toBeInTheDocument();
    expect(screen.queryByText("Latest compare answer")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /current draft/i })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("combobox", { name: /parsed draft/i })).toHaveValue("501");
  });

  function mockChatRoleWorkspace(role) {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";
      if (url.endsWith("/api/v1/projects/1") && method === "GET") {
        return Promise.resolve(
          jsonResponse({ data: { id: 1, name: "Alpha Project", current_user_role: role } })
        );
      }
      if (url.endsWith("/api/v1/contracts/10") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: {
              id: 10,
              project_id: 1,
              title: "Vendor Master Services Agreement",
              contract_type: "MSA",
              description: "Commercial contract",
              created_at: "2026-03-26T08:00:00Z",
              updated_at: "2026-03-26T08:00:00Z"
            }
          })
        );
      }
      if (url.endsWith("/api/v1/contracts/10/drafts") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              {
                id: 501,
                contract_id: 10,
                draft_label: "v1.0",
                version_label: "v1.0",
                parse_status: "parsed",
                active_parse_run_id: 301,
                uploaded_at: "2026-03-26T08:00:00Z"
              }
            ]
          })
        );
      }
      if (url.includes("/api/v1/contracts/10/compare-runs") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      if (url.endsWith("/api/v1/contracts/10/chat/sessions") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              {
                id: 701,
                contract_id: 10,
                draft_id: 501,
                compare_run_id: null,
                scope_type: "draft",
                title: "Existing Chat Session",
                created_by_user_id: 1,
                created_at: "2026-03-26T08:00:00Z",
                updated_at: "2026-03-26T08:00:00Z"
              }
            ]
          })
        );
      }
      if (url.endsWith("/api/v1/contracts/10/chat/sessions/701/messages") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: [
              {
                id: 801,
                role: "assistant",
                content: "Existing grounded answer.",
                citations: [],
                provider_used: "local-rag",
                created_at: "2026-03-26T08:00:05Z",
                updated_at: "2026-03-26T08:00:05Z"
              }
            ]
          })
        );
      }
      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });
  }

  test("hides chat send and new session controls from viewers while keeping chat history readable", async () => {
    mockChatRoleWorkspace("viewer");

    renderContractChat();

    expect(await screen.findByText("Existing grounded answer.")).toBeInTheDocument();
    expect(await screen.findByRole("note")).toHaveTextContent(/you have viewer access to this project/i);
    expect(screen.queryByRole("button", { name: /new session/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /send message/i })).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/ask about this contract/i)).not.toBeInTheDocument();
  });

  test("keeps chat composer and new session button visible for editors without a role notice", async () => {
    mockChatRoleWorkspace("editor");

    renderContractChat();

    expect(await screen.findByText("Existing grounded answer.")).toBeInTheDocument();
    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining("/api/v1/projects/1"),
        expect.anything()
      );
    });
    expect(screen.getByRole("button", { name: /new session/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /send message/i })).toBeInTheDocument();
    expect(screen.getByLabelText(/ask about this contract/i)).toBeInTheDocument();
    expect(screen.queryByRole("note")).not.toBeInTheDocument();
  });
});
