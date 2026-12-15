import { describe, it, expect, vi, afterEach } from "vitest";
import { humanizeError, ApiError, buildQueryString, listNotifications, listProjectsPage } from "./api";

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
