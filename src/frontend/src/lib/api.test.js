import { describe, it, expect, vi, afterEach } from "vitest";
import {
    humanizeError,
    ApiError,
    buildQueryString,
    clearPendingAiTaskJobs,
    listNotifications,
    listProjectsPage,
    generateCompareRunAiSummaryDraft,
    suggestTraceabilityLinks,
} from "./api";

describe("humanizeError business-friendly mapping", () => {
    // --- Auth & Session errors ---
    it("maps 'Invalid CSRF token' to session expired", () => {
        expect(humanizeError("Invalid CSRF token")).toBe(
            "Your session has expired. Please sign in again."
        );
    });

    it("maps 'CSRF token is required' to session expired", () => {
        expect(humanizeError("CSRF token is required")).toBe(
            "Your session has expired. Please sign in again."
        );
    });

    it("maps 'Authentication required' to sign-in prompt", () => {
        expect(humanizeError("Authentication required")).toBe(
            "Please sign in to continue."
        );
    });

    it("maps 'Access token has been revoked' to session expired", () => {
        expect(humanizeError("Access token has been revoked")).toBe(
            "Your session has expired. Please sign in again."
        );
    });

    // --- Server errors ---
    it("maps 'Internal Server Error' to friendly server message", () => {
        expect(humanizeError("Internal Server Error")).toBe(
            "A server error occurred while processing your request. Please try again later."
        );
    });

    // --- Not Found resources ---
    it("maps 'Project not found' to friendly message", () => {
        expect(humanizeError("Project not found")).toBe(
            "The requested project could not be found."
        );
    });

    it("maps 'Document not found' to friendly message", () => {
        expect(humanizeError("Document not found")).toBe(
            "The requested document could not be found."
        );
    });

    it("maps 'Requirement not found' to obligation message", () => {
        expect(humanizeError("Requirement not found")).toBe(
            "The requested obligation could not be found."
        );
    });

    it("maps 'Test case not found' to compliance check message", () => {
        expect(humanizeError("Test case not found")).toBe(
            "The requested compliance check could not be found."
        );
    });

    it("maps 'Compare run not found' to comparison message", () => {
        expect(humanizeError("Compare run not found")).toBe(
            "The requested comparison could not be found."
        );
    });

    it("maps 'Chat session not found' to friendly message", () => {
        expect(humanizeError("Chat session not found")).toBe(
            "This chat session could not be found. It may have been deleted."
        );
    });

    // --- Conflict errors ---
    it("maps 'Version already exists' to friendly message", () => {
        expect(humanizeError("Version already exists")).toBe(
            "A version with this label already exists. Please choose a different name."
        );
    });

    it("maps 'Member already exists' to friendly message", () => {
        expect(humanizeError("Member already exists")).toBe(
            "This user is already a member of the project."
        );
    });

    it("maps 'Mapping already exists' to friendly message", () => {
        expect(humanizeError("Mapping already exists")).toBe(
            "This mapping already exists."
        );
    });

    it("maps 'Requirement code already exists' to friendly message", () => {
        expect(humanizeError("Requirement code already exists")).toBe(
            "An obligation with this code already exists in this document. Please choose a different code."
        );
    });

    it("maps 'Test case code already exists' to friendly message", () => {
        expect(humanizeError("Test case code already exists")).toBe(
            "A compliance check with this code already exists in this project. Please choose a different code."
        );
    });

    it("maps 'Invitation has expired' to friendly message", () => {
        expect(humanizeError("Invitation has expired")).toBe(
            "This invitation has expired. Ask a project admin to send a new invite link."
        );
    });

    it("maps 'Invitation emails are not available for this account.' to friendly message", () => {
        expect(humanizeError("Invitation emails are not available for this account.")).toBe(
            "Invitation emails are not available right now. Share the invite link directly instead."
        );
    });

    // --- Google Auth errors ---
    it.each([
        [
            "Google login is not configured",
            "Google sign-in is not enabled on the server yet. Use email and password instead.",
        ],
        [
            "Google login is not available",
            "Google sign-in is temporarily unavailable. Please try again in a moment.",
        ],
        [
            "Google login is temporarily unavailable",
            "Google sign-in is temporarily unavailable. Please try again in a moment.",
        ],
        [
            "Invalid Google credential",
            "Google sign-in could not be verified. Please try signing in again.",
        ],
        [
            "Google email is not verified",
            "Your Google account email is not verified. Verify it with Google or sign in with a password.",
        ],
        [
            "Google account is already linked",
            "This Google account is already linked to another Redline user.",
        ],
    ])("maps Google auth error %s to friendly message", (raw, expected) => {
        expect(humanizeError(raw)).toBe(expected);
    });

    // --- Permission errors ---
    it("maps 'Project owner access required' to permission message", () => {
        expect(humanizeError("Project owner access required")).toBe(
            "You do not have permission to perform this action. Owner access is required."
        );
    });

    it("maps 'Project admin access required' to permission message", () => {
        expect(humanizeError("Project admin access required")).toBe(
            "You do not have permission to perform this action. Admin or owner access is required."
        );
    });

    // --- Passthrough: unknown messages stay unchanged ---
    it("passes through unknown error messages unchanged", () => {
        expect(humanizeError("Some brand new error")).toBe("Some brand new error");
    });

    it("passes through empty string unchanged", () => {
        expect(humanizeError("")).toBe("");
    });
});

describe("ApiError", () => {
    it("is an instance of Error with message, status, and payload", () => {
        const err = new ApiError("test message", 404, { detail: "Not found" });
        expect(err).toBeInstanceOf(Error);
        expect(err.message).toBe("test message");
        expect(err.status).toBe(404);
        expect(err.payload).toEqual({ detail: "Not found" });
        expect(err.name).toBe("ApiError");
    });
});

describe("pagination helpers", () => {
    afterEach(() => {
        vi.restoreAllMocks();
    });

    it("buildQueryString omits empty values and serializes pagination params", () => {
        expect(buildQueryString({ limit: 20, offset: 40, status: "", unused: undefined })).toBe("?limit=20&offset=40");
        expect(buildQueryString({})).toBe("");
    });

    it("listProjectsPage sends limit/offset and preserves meta", async () => {
        const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue({
            ok: true,
            status: 200,
            json: async () => ({
                data: [{ id: 1, name: "Alpha" }],
                meta: { total: 3, limit: 1, offset: 0, has_more: true },
            }),
        });

        const page = await listProjectsPage("csrf-tok", { limit: 1, offset: 0 });
        expect(fetchSpy).toHaveBeenCalledWith(
            expect.stringMatching(/\/api\/v1\/projects\?limit=1&offset=0$/),
            expect.objectContaining({ method: "GET", credentials: "include" })
        );
        expect(page).toEqual({
            items: [{ id: 1, name: "Alpha" }],
            meta: { total: 3, limit: 1, offset: 0, has_more: true },
        });
    });

    it("listNotifications forwards limit, offset, and unread_only and preserves meta", async () => {
        const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue({
            ok: true,
            status: 200,
            json: async () => ({
                data: { items: [], unread_count: 0 },
                meta: { total: 0, limit: 25, offset: 50, has_more: false },
            }),
        });

        const result = await listNotifications("csrf-tok", { unreadOnly: true, limit: 25, offset: 50 });
        expect(fetchSpy).toHaveBeenCalledWith(
            expect.stringMatching(/\/api\/v1\/notifications\?unread_only=true&limit=25&offset=50$/),
            expect.objectContaining({ method: "GET" })
        );
        expect(result.meta).toEqual({ total: 0, limit: 25, offset: 50, has_more: false });
    });
});

describe("async AI task job polling", () => {
    afterEach(() => {
        clearPendingAiTaskJobs();
        vi.restoreAllMocks();
    });

    it("sends Prefer: respond-async and polls 202 jobs until completion", async () => {
        const fetchSpy = vi
            .spyOn(globalThis, "fetch")
            .mockResolvedValueOnce({
                ok: true,
                status: 202,
                json: async () => ({
                    data: { job_id: 77, task_type: "ai_summary", status: "queued", active: true },
                }),
            })
            .mockResolvedValueOnce({
                ok: true,
                status: 200,
                json: async () => ({
                    data: { job_id: 77, task_type: "ai_summary", status: "running", active: true },
                }),
            })
            .mockResolvedValueOnce({
                ok: true,
                status: 200,
                json: async () => ({
                    data: {
                        job_id: 77,
                        task_type: "ai_summary",
                        status: "completed",
                        active: false,
                        result: {
                            summary_text: "Queued summary completed",
                            provider_used: "gemini",
                            fallback_used: false,
                            error_message: null,
                        },
                    },
                }),
            });

        const result = await generateCompareRunAiSummaryDraft("csrf-tok", 42, {
            pollIntervalMs: 1,
            timeoutMs: 5000,
        });

        expect(fetchSpy).toHaveBeenNthCalledWith(
            1,
            expect.stringMatching(/\/api\/v1\/compare-runs\/42\/ai-summary-drafts\/generate$/),
            expect.objectContaining({
                method: "POST",
                headers: expect.objectContaining({ Prefer: "respond-async" }),
            })
        );
        expect(fetchSpy).toHaveBeenNthCalledWith(
            2,
            expect.stringMatching(/\/api\/v1\/ai-jobs\/77$/),
            expect.objectContaining({ method: "GET" })
        );
        expect(result.summary_text).toBe("Queued summary completed");
    });

    it("throws ApiError when a queued AI task job fails", async () => {
        vi.spyOn(globalThis, "fetch")
            .mockResolvedValueOnce({
                ok: true,
                status: 202,
                json: async () => ({
                    data: { job_id: 88, task_type: "ai_traceability_suggest", status: "queued", active: true },
                }),
            })
            .mockResolvedValueOnce({
                ok: true,
                status: 200,
                json: async () => ({
                    data: {
                        job_id: 88,
                        task_type: "ai_traceability_suggest",
                        status: "failed",
                        active: false,
                        error_message: "Provider temporarily unavailable",
                    },
                }),
            });

        await expect(
            suggestTraceabilityLinks("csrf-tok", 99, { pollIntervalMs: 1, timeoutMs: 5000 })
        ).rejects.toMatchObject({
            name: "ApiError",
            message: "Provider temporarily unavailable",
        });
    });

    it("keeps timed-out job id with still-running message and re-attaches on retry without starting a new POST", async () => {
        const fetchSpy = vi
            .spyOn(globalThis, "fetch")
            // First attempt: POST -> 202 job 105, GET -> running, immediately times out (timeoutMs=0)
            .mockResolvedValueOnce({
                ok: true,
                status: 202,
                json: async () => ({
                    data: { job_id: 105, task_type: "ai_summary", status: "queued", active: true },
                }),
            })
            .mockResolvedValueOnce({
                ok: true,
                status: 200,
                json: async () => ({
                    data: { job_id: 105, task_type: "ai_summary", status: "running", active: true },
                }),
            })
            // Second attempt (retry): checks GET /api/v1/ai-jobs/105 first and gets completed result!
            .mockResolvedValueOnce({
                ok: true,
                status: 200,
                json: async () => ({
                    data: {
                        job_id: 105,
                        task_type: "ai_summary",
                        status: "completed",
                        active: false,
                        result: {
                            summary_text: "Finished after client poll timed out",
                            provider_used: "gemini",
                            fallback_used: false,
                            error_message: null,
                        },
                    },
                }),
            });

        await expect(
            generateCompareRunAiSummaryDraft("csrf-tok", 55, { pollIntervalMs: 1, timeoutMs: 0 })
        ).rejects.toMatchObject({
            name: "ApiError",
            status: 504,
            message: expect.stringMatching(/still running/i),
            payload: expect.objectContaining({ job_id: 105 }),
        });

        const retried = await generateCompareRunAiSummaryDraft("csrf-tok", 55, {
            pollIntervalMs: 1,
            timeoutMs: 5000,
        });
        expect(retried.summary_text).toBe("Finished after client poll timed out");

        // Exactly 1 POST (no duplicate job created) and 2 GETs on job 105.
        const postCalls = fetchSpy.mock.calls.filter(([, init]) => init?.method === "POST");
        expect(postCalls).toHaveLength(1);
        expect(fetchSpy).toHaveBeenNthCalledWith(
            3,
            expect.stringMatching(/\/api\/v1\/ai-jobs\/105$/),
            expect.objectContaining({ method: "GET" })
        );
    });

    it("re-attaches and continues polling when timed-out job is still active on retry", async () => {
        const fetchSpy = vi
            .spyOn(globalThis, "fetch")
            .mockResolvedValueOnce({
                ok: true,
                status: 202,
                json: async () => ({
                    data: { job_id: 206, task_type: "ai_summary", status: "queued", active: true },
                }),
            })
            .mockResolvedValueOnce({
                ok: true,
                status: 200,
                json: async () => ({
                    data: { job_id: 206, task_type: "ai_summary", status: "running", active: true },
                }),
            })
            // Retry: initial GET still running, then poll GET returns completed.
            .mockResolvedValueOnce({
                ok: true,
                status: 200,
                json: async () => ({
                    data: { job_id: 206, task_type: "ai_summary", status: "running", active: true },
                }),
            })
            .mockResolvedValueOnce({
                ok: true,
                status: 200,
                json: async () => ({
                    data: {
                        job_id: 206,
                        task_type: "ai_summary",
                        status: "completed",
                        active: false,
                        result: { summary_text: "Completed on re-attached poll" },
                    },
                }),
            });

        await expect(
            generateCompareRunAiSummaryDraft("csrf-tok", 56, { pollIntervalMs: 1, timeoutMs: 0 })
        ).rejects.toMatchObject({ status: 504 });

        const result = await generateCompareRunAiSummaryDraft("csrf-tok", 56, {
            pollIntervalMs: 1,
            timeoutMs: 5000,
        });
        expect(result.summary_text).toBe("Completed on re-attached poll");
        expect(fetchSpy.mock.calls.filter(([, init]) => init?.method === "POST")).toHaveLength(1);
    });
});
