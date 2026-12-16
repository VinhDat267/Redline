const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000";

export class ApiError extends Error {
  constructor(message, status, payload) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.payload = payload;
  }
}

const CSRF_HEADER_NAME = "X-CSRF-Token";
const UNSAFE_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);

function formatErrorDetail(detailItem) {
  if (typeof detailItem === "string") {
    return detailItem;
  }

  if (!detailItem || typeof detailItem !== "object") {
    return "";
  }

  const fieldPath = Array.isArray(detailItem.loc)
    ? detailItem.loc.filter((segment) => segment !== "body").join(".")
    : "";

  if (fieldPath && typeof detailItem.msg === "string") {
    return `${fieldPath}: ${detailItem.msg}`;
  }

  if (typeof detailItem.msg === "string") {
    return detailItem.msg;
  }

  try {
    return JSON.stringify(detailItem);
  } catch {
    return "";
  }
}
/**
 * Maps raw backend error detail strings to polished, user-facing messages.
 * Any message not listed here passes through unchanged.
 */
const FRIENDLY_ERRORS = {
  // Auth & session
  "Authentication required": "Please sign in to continue.",
  "Your session has expired. Please sign in again.": "Your session has expired. Please sign in again.",
  "CSRF token is required": "Your session has expired. Please sign in again.",
  "Invalid CSRF token": "Your session has expired. Please sign in again.",
  "Access token has been revoked": "Your session has expired. Please sign in again.",
  "Invalid verification token": "This verification link is invalid or has already been replaced.",
  "Verification token has expired": "This verification link has expired. Request a new one from your account settings.",
  "Google login is not configured": "Google sign-in is not enabled on the server yet. Use email and password instead.",
  "Google login is not available": "Google sign-in is temporarily unavailable. Please try again in a moment.",
  "Google login is temporarily unavailable": "Google sign-in is temporarily unavailable. Please try again in a moment.",
  "Invalid Google credential": "Google sign-in could not be verified. Please try signing in again.",
  "Google email is not verified": "Your Google account email is not verified. Verify it with Google or sign in with a password.",
  "Google account is already linked": "This Google account is already linked to another Redline user.",
  "Internal Server Error": "A server error occurred while processing your request. Please try again later.",

  // Not found - resources
  "Project not found": "The requested project could not be found.",
  "Document not found": "The requested document could not be found.",
  "Document version not found": "The requested document version could not be found.",
  "Requirement not found": "The requested obligation could not be found.",
  "Test case not found": "The requested compliance check could not be found.",
  "Compare run not found": "The requested comparison could not be found.",
  "Change item not found": "The requested change item could not be found.",
  "Chat session not found": "This chat session could not be found. It may have been deleted.",
  "Chat attempt not found": "This chat message could not be found.",
  "Contract draft not found": "The requested contract draft could not be found.",
  "Project member not found": "The requested team member could not be found.",
  "User not found": "The specified user could not be found.",
  "Project invitation not found": "This invitation could not be found or has expired.",
  "Invitation has expired": "This invitation has expired. Ask a project admin to send a new invite link.",
  "Mapping not found": "This mapping could not be found. It may have already been removed.",
  "AI batch job not found": "The requested AI job could not be found.",
  "AI job not found": "The requested AI job could not be found.",
  "Assignee user not found": "The specified assignee could not be found.",
  "Comment author not found": "The comment author could not be found.",
  "Superseded attempt not found": "The referenced message could not be found.",

  // Conflict
  "Mapping already exists": "This mapping already exists.",
  "Version already exists": "A version with this label already exists. Please choose a different name.",
  "Requirement code already exists": "An obligation with this code already exists in this document. Please choose a different code.",
  "Test case code already exists": "A compliance check with this code already exists in this project. Please choose a different code.",
  "Member already exists": "This user is already a member of the project.",
  "Pending invitation already exists": "An invitation has already been sent to this user.",
  "Invitation emails are not available for this account.":
    "Invitation emails are not available right now. Share the invite link directly instead.",

  // Permission
  "Project admin access required": "You do not have permission to perform this action. Admin or owner access is required.",
  "Project owner access required": "You do not have permission to perform this action. Owner access is required.",
  "Document does not belong to project": "This document does not belong to the current project.",

  // Streaming
  "Contract chat streaming is disabled": "Chat streaming is not available at the moment. Please try again later.",
  "Attempt draft must match chat session draft": "This message is no longer valid for the current session.",
};

export function humanizeError(raw) {
  return FRIENDLY_ERRORS[raw] || raw;
}

export function extractErrorMessage(payload) {
  if (typeof payload?.detail === "string" && payload.detail.trim()) {
    return humanizeError(payload.detail);
  }

  if (Array.isArray(payload?.detail)) {
    const detailMessages = payload.detail.map(formatErrorDetail).filter(Boolean);
    if (detailMessages.length > 0) {
      return detailMessages.join("; ");
    }
  }

  if (typeof payload?.error?.message === "string" && payload.error.message.trim()) {
    return payload.error.message;
  }

  if (typeof payload?.message === "string" && payload.message.trim()) {
    return payload.message;
  }

  try {
    const fallbackMessage = JSON.stringify(payload);
    if (fallbackMessage && fallbackMessage !== "{}") {
      return fallbackMessage;
    }
  } catch {
    return "An unexpected error occurred. Please try again.";
  }

  return "An unexpected error occurred. Please try again.";
}

function buildHeaders(token, headers = {}, method = "GET") {
  const requestHeaders = { ...headers };
  if (token && UNSAFE_METHODS.has(method.toUpperCase()) && !requestHeaders[CSRF_HEADER_NAME]) {
    requestHeaders[CSRF_HEADER_NAME] = token;
  }
  return requestHeaders;
}

function normalizeContract(contract) {
  if (!contract) {
    return contract;
  }

  return {
    ...contract,
    document_type: contract.document_type ?? contract.contract_type ?? null
  };
}

function normalizeContractDraft(draft) {
  if (!draft) {
    return draft;
  }

  return {
    ...draft,
    document_id: draft.document_id ?? draft.contract_id,
    version_label: draft.version_label ?? draft.draft_label
  };
}

function normalizeContractCompareRun(compareRun) {
  if (!compareRun) {
    return compareRun;
  }

  return {
    ...compareRun,
    document: normalizeContract(compareRun.document ?? compareRun.contract),
    source_version: normalizeContractDraft(compareRun.source_version ?? compareRun.source_draft),
    target_version: normalizeContractDraft(compareRun.target_version ?? compareRun.target_draft),
    selected_change_item_id:
      compareRun.selected_change_item_id ?? compareRun.selected_clause_change_id ?? null,
    has_ai_review_drafts:
      compareRun.has_ai_review_drafts ?? compareRun.has_ai_clause_risk_analyses ?? false
  };
}

function buildContractPayload(payload) {
  return {
    title: payload.title,
    contract_type: payload.contract_type ?? payload.document_type ?? null,
    description: payload.description ?? null
  };
}

export function buildQueryString(params = {}) {
  const searchParams = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") {
      continue;
    }
    searchParams.set(key, String(value));
  }
  const encoded = searchParams.toString();
  return encoded ? `?${encoded}` : "";
}

async function apiRequestWithStatus(path, { method = "GET", token = null, body, headers = {}, signal } = {}) {
  const requestHeaders = buildHeaders(token, headers, method);
  const requestInit = {
    method,
    headers: requestHeaders,
    credentials: "include",
    ...(signal ? { signal } : {})
  };

  if (body !== undefined) {
    requestHeaders["Content-Type"] = "application/json";
    requestInit.body = JSON.stringify(body);
  }

  let response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, requestInit);
  } catch (err) {
    if (err?.name === "AbortError") {
      throw err;
    }
    throw new ApiError("Unable to connect to the server. Please check your network connection and try again.", 0, err);
  }
  const payload = response.status === 204 ? null : await response.json().catch(() => ({}));

  if (!response.ok) {
    const message = extractErrorMessage(payload);
    throw new ApiError(message, response.status, payload);
  }

  return { status: response.status, payload };
}

async function apiRequestRaw(path, options = {}) {
  const { payload } = await apiRequestWithStatus(path, options);
  return payload;
}

async function apiRequest(path, options = {}) {
  const payload = await apiRequestRaw(path, options);
  return payload?.data ?? payload;
}

async function apiRequestWithMeta(path, options = {}) {
  const payload = await apiRequestRaw(path, options);
  return {
    items: payload?.data ?? payload ?? [],
    meta: payload?.meta ?? null
  };
}

async function apiFormRequest(path, { method = "POST", token = null, formData, headers = {} } = {}) {
  const requestHeaders = buildHeaders(token, headers, method);
  let response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      method,
      headers: requestHeaders,
      body: formData,
      credentials: "include"
    });
  } catch (err) {
    throw new ApiError("Unable to connect to the server. Please check your network connection and try again.", 0, err);
  }
  const payload = response.status === 204 ? null : await response.json().catch(() => ({}));

  if (!response.ok) {
    const message = extractErrorMessage(payload);
    throw new ApiError(message, response.status, payload);
  }

  return payload?.data ?? payload;
}

export function loginUser(payload) {
  return apiRequest("/api/v1/auth/login", {
    method: "POST",
    body: payload
  });
}

export function loginWithGoogleCredential(credential) {
  return apiRequest("/api/v1/auth/google", {
    method: "POST",
    body: { credential }
  });
}

export function registerUser(payload) {
  return apiRequest("/api/v1/auth/register", {
    method: "POST",
    body: payload
  });
}

export function verifyEmail(token, verificationToken) {
  return apiRequest("/api/v1/auth/verify-email", {
    method: "POST",
    token,
    body: { token: verificationToken }
  });
}

export function resendVerificationEmail(token) {
  return apiRequest("/api/v1/auth/resend-verification", {
    method: "POST",
    token
  });
}

export function logoutUser(token) {
  return apiRequest("/api/v1/auth/logout", {
    method: "POST",
    token
  });
}

export function fetchCurrentUser(token) {
  return apiRequest("/api/v1/auth/me", { token });
}

export function updateCurrentUserProfile(token, payload) {
  return apiRequest("/api/v1/auth/me", {
    method: "PATCH",
    token,
    body: payload
  });
}

export function changeCurrentUserPassword(token, payload) {
  return apiRequest("/api/v1/auth/me/password", {
    method: "POST",
    token,
    body: payload
  });
}

export function setCurrentUserPassword(token, payload) {
  return apiRequest("/api/v1/auth/me/password/set", {
    method: "POST",
    token,
    body: payload
  });
}

export function uploadAvatar(token, file) {
  const formData = new FormData();
  formData.append("file", file);
  return apiFormRequest("/api/v1/auth/me/avatar", { method: "POST", token, formData });
}

export function deleteAvatar(token) {
  return apiRequest("/api/v1/auth/me/avatar", { method: "DELETE", token });
}

export function listProjects(token, { limit, offset } = {}) {
  const query = buildQueryString({ limit, offset });
  return apiRequest(`/api/v1/projects${query}`, { token });
}

export function listProjectsPage(token, { limit = 50, offset = 0 } = {}) {
  const query = buildQueryString({ limit, offset });
  return apiRequestWithMeta(`/api/v1/projects${query}`, { token });
}

export function createProject(token, payload) {
  return apiRequest("/api/v1/projects", {
    method: "POST",
    token,
    body: payload
  });
}

export function updateProject(token, projectId, payload) {
  return apiRequest(`/api/v1/projects/${projectId}`, {
    method: "PATCH",
    token,
    body: payload
  });
}

export function deleteProject(token, projectId) {
  return apiRequest(`/api/v1/projects/${projectId}`, {
    method: "DELETE",
    token
  });
}

export function seedDemoWorkspace(token) {
  return apiRequest("/api/v1/demo/seed", {
    method: "POST",
    token
  });
}

export function getProject(token, projectId) {
  return apiRequest(`/api/v1/projects/${projectId}`, { token });
}

export function getProjectAnalytics(token, projectId) {
  return apiRequest(`/api/v1/projects/${projectId}/analytics`, { token });
}

export function listProjectActivityLogs(token, projectId, { limit, offset } = {}) {
  const query = buildQueryString({ limit, offset });
  return apiRequest(`/api/v1/projects/${projectId}/activity-logs${query}`, { token });
}

export function listProjectActivityLogsPage(token, projectId, { limit, offset } = {}) {
  const query = buildQueryString({ limit, offset });
  return apiRequestWithMeta(`/api/v1/projects/${projectId}/activity-logs${query}`, { token });
}

export function listProjectMembers(token, projectId, { limit, offset } = {}) {
  const query = buildQueryString({ limit, offset });
  return apiRequest(`/api/v1/projects/${projectId}/members${query}`, { token });
}

export function createProjectMember(token, projectId, payload) {
  return apiRequest(`/api/v1/projects/${projectId}/members`, {
    method: "POST",
    token,
    body: payload
  });
}

export function listProjectInvitations(token, projectId, { limit, offset } = {}) {
  const query = buildQueryString({ limit, offset });
  return apiRequest(`/api/v1/projects/${projectId}/invitations${query}`, { token });
}

export function regenerateProjectInvitationLink(token, projectId, invitationId, { sendEmail = false } = {}) {
  return apiRequest(`/api/v1/projects/${projectId}/invitations/${invitationId}/link`, {
    method: "POST",
    token,
    ...(sendEmail ? { body: { send_email: true } } : {})
  });
}

export function deleteProjectInvitation(token, projectId, invitationId) {
  return apiRequest(`/api/v1/projects/${projectId}/invitations/${invitationId}`, {
    method: "DELETE",
    token
  });
}

function buildInviteTokenBody(inviteToken) {
  return typeof inviteToken === "string" && inviteToken.trim() ? { invite_token: inviteToken.trim() } : undefined;
}

export function acceptProjectInvitation(token, invitationId, inviteToken) {
  return apiRequest(`/api/v1/auth/project-invitations/${invitationId}/accept`, {
    method: "POST",
    token,
    body: buildInviteTokenBody(inviteToken)
  });
}

export function listMyPendingInvitations(token, { limit, offset } = {}) {
  const query = buildQueryString({ limit, offset });
  return apiRequest(`/api/v1/auth/my-invitations${query}`, { token });
}

export function declineMyProjectInvitation(token, invitationId, inviteToken) {
  return apiRequest(`/api/v1/auth/project-invitations/${invitationId}/decline`, {
    method: "POST",
    token,
    body: buildInviteTokenBody(inviteToken)
  });
}

export function deleteProjectMember(token, projectId, memberId) {
  return apiRequest(`/api/v1/projects/${projectId}/members/${memberId}`, {
    method: "DELETE",
    token
  });
}

// ── Notifications ──────────────────────────────────────────────────────────

export async function listNotifications(token, { unreadOnly = false, limit, offset } = {}) {
  const query = buildQueryString({
    unread_only: unreadOnly ? "true" : undefined,
    limit,
    offset
  });
  const payload = await apiRequestRaw(`/api/v1/notifications${query}`, { token });
  const data = payload?.data ?? payload;
  if (data && typeof data === "object" && !Array.isArray(data) && payload?.meta) {
    return { ...data, meta: payload.meta };
  }
  return data;
}

export function markNotificationRead(token, notificationId) {
  return apiRequest(`/api/v1/notifications/${notificationId}/read`, {
    method: "PATCH",
    token
  });
}

export function markAllNotificationsRead(token) {
  return apiRequest(`/api/v1/notifications/read-all`, {
    method: "POST",
    token
  });
}

export function listProjectDocuments(token, projectId, { documentType, limit, offset } = {}) {
  const query = buildQueryString({ document_type: documentType, limit, offset });
  return apiRequest(`/api/v1/projects/${projectId}/documents${query}`, { token });
}

export async function listProjectContracts(token, projectId, { contractType, limit, offset } = {}) {
  const query = buildQueryString({ contract_type: contractType, limit, offset });
  const payload = await apiRequest(`/api/v1/projects/${projectId}/contracts${query}`, { token });
  return Array.isArray(payload) ? payload.map(normalizeContract) : [];
}

export async function listProjectContractsPage(token, projectId, { contractType, limit = 50, offset = 0 } = {}) {
  const query = buildQueryString({ contract_type: contractType, limit, offset });
  const { items, meta } = await apiRequestWithMeta(`/api/v1/projects/${projectId}/contracts${query}`, { token });
  return {
    items: Array.isArray(items) ? items.map(normalizeContract) : [],
    meta
  };
}

export function createDocument(token, projectId, payload) {
  return apiRequest(`/api/v1/projects/${projectId}/documents`, {
    method: "POST",
    token,
    body: payload
  });
}

export function updateDocument(token, documentId, payload) {
  return apiRequest(`/api/v1/documents/${documentId}`, {
    method: "PATCH",
    token,
    body: payload
  });
}

export function deleteDocument(token, documentId) {
  return apiRequest(`/api/v1/documents/${documentId}`, {
    method: "DELETE",
    token
  });
}

export function getDocument(token, documentId) {
  return apiRequest(`/api/v1/documents/${documentId}`, { token });
}

export async function createContract(token, projectId, payload) {
  const contract = await apiRequest(`/api/v1/projects/${projectId}/contracts`, {
    method: "POST",
    token,
    body: buildContractPayload(payload)
  });
  return normalizeContract(contract);
}

export async function updateContract(token, contractId, payload) {
  const contract = await apiRequest(`/api/v1/contracts/${contractId}`, {
    method: "PATCH",
    token,
    body: buildContractPayload(payload)
  });
  return normalizeContract(contract);
}

export function deleteContract(token, contractId) {
  return apiRequest(`/api/v1/contracts/${contractId}`, {
    method: "DELETE",
    token
  });
}

export async function getContract(token, contractId) {
  const contract = await apiRequest(`/api/v1/contracts/${contractId}`, { token });
  return normalizeContract(contract);
}

export function listDocumentVersions(token, documentId, { limit, offset } = {}) {
  const query = buildQueryString({ limit, offset });
  return apiRequest(`/api/v1/documents/${documentId}/versions${query}`, { token });
}

export async function listContractDrafts(token, contractId, { limit, offset } = {}) {
  const query = buildQueryString({ limit, offset });
  const drafts = await apiRequest(`/api/v1/contracts/${contractId}/drafts${query}`, { token });
  return Array.isArray(drafts) ? drafts.map(normalizeContractDraft) : [];
}

export function createDocumentVersion(token, documentId, payload) {
  const formData = new FormData();
  formData.set("version_label", payload.versionLabel);
  if (payload.notes && payload.notes.trim()) {
    formData.set("notes", payload.notes.trim());
  }
  formData.set("file", payload.file);

  return apiFormRequest(`/api/v1/documents/${documentId}/versions`, {
    method: "POST",
    token,
    formData
  });
}

export async function createContractDraft(token, contractId, payload) {
  const formData = new FormData();
  formData.set("draft_label", payload.draftLabel ?? payload.versionLabel);
  if (payload.notes && payload.notes.trim()) {
    formData.set("notes", payload.notes.trim());
  }
  formData.set("file", payload.file);

  const draft = await apiFormRequest(`/api/v1/contracts/${contractId}/drafts`, {
    method: "POST",
    token,
    formData
  });
  return normalizeContractDraft(draft);
}

export function updateDocumentVersion(token, versionId, payload) {
  return apiRequest(`/api/v1/document-versions/${versionId}`, {
    method: "PATCH",
    token,
    body: payload
  });
}

export function deleteDocumentVersion(token, versionId) {
  return apiRequest(`/api/v1/document-versions/${versionId}`, {
    method: "DELETE",
    token
  });
}

export async function updateContractDraft(token, draftId, payload) {
  const draft = await apiRequest(`/api/v1/contract-drafts/${draftId}`, {
    method: "PATCH",
    token,
    body: {
      draft_label: payload.draft_label ?? payload.version_label ?? null,
      notes: payload.notes ?? null
    }
  });
  return normalizeContractDraft(draft);
}

export function deleteContractDraft(token, draftId) {
  return apiRequest(`/api/v1/contract-drafts/${draftId}`, {
    method: "DELETE",
    token
  });
}

export function parseDocumentVersion(token, versionId) {
  return apiRequest(`/api/v1/document-versions/${versionId}/parse`, {
    method: "POST",
    token
  });
}

export async function parseContractDraft(token, draftId) {
  const draft = await apiRequest(`/api/v1/contract-drafts/${draftId}/parse`, {
    method: "POST",
    token
  });
  return normalizeContractDraft(draft);
}

export function getParserWorkspace(token, documentId, versionId = null) {
  const query = versionId ? `?version_id=${encodeURIComponent(versionId)}` : "";
  return apiRequest(`/api/v1/documents/${documentId}/parser-workspace${query}`, { token });
}

export function getParserSurface(token, versionId, surfaceId) {
  return apiRequest(`/api/v1/document-versions/${versionId}/parser-surfaces/${surfaceId}`, { token });
}

export function listRequirementCandidates(token, versionId, { limit, offset } = {}) {
  const query = buildQueryString({ limit, offset });
  return apiRequest(`/api/v1/document-versions/${versionId}/requirement-candidates${query}`, { token });
}

export function generateRequirementCandidates(
  token,
  versionId,
  payload = { force_regenerate: false },
  options = {}
) {
  return runAiTaskRequest(
    token,
    `/api/v1/document-versions/${versionId}/requirement-candidates/generate`,
    { method: "POST", body: payload, ...options }
  );
}

export function acceptRequirementCandidate(token, candidateId) {
  return apiRequest(`/api/v1/requirement-candidates/${candidateId}/accept`, {
    method: "POST",
    token
  });
}

export function rejectRequirementCandidate(token, candidateId, reason = "") {
  return apiRequest(`/api/v1/requirement-candidates/${candidateId}/reject`, {
    method: "POST",
    token,
    body: { reason }
  });
}

export function createCompareRun(token, documentId, payload) {
  return apiRequest(`/api/v1/documents/${documentId}/compare-runs`, {
    method: "POST",
    token,
    body: payload
  });
}

export async function createContractCompareRun(token, contractId, payload) {
  const compareRun = await apiRequest(`/api/v1/contracts/${contractId}/compare-runs`, {
    method: "POST",
    token,
    body: {
      source_draft_id: payload.source_draft_id ?? payload.source_version_id,
      target_draft_id: payload.target_draft_id ?? payload.target_version_id
    }
  });
  return normalizeContractCompareRun(compareRun);
}

export async function listContractCompareRuns(token, contractId, options = {}) {
  const params = new URLSearchParams();
  if (options.latestPerPair) params.set("latest_per_pair", "true");
  if (options.freshOnly) params.set("fresh_only", "true");
  if (options.limit !== undefined && options.limit !== null) params.set("limit", String(options.limit));
  if (options.offset !== undefined && options.offset !== null) params.set("offset", String(options.offset));
  const query = params.toString();
  const compareRuns = await apiRequest(
    `/api/v1/contracts/${contractId}/compare-runs${query ? `?${query}` : ""}`,
    { token }
  );
  return (Array.isArray(compareRuns) ? compareRuns : []).map(normalizeContractCompareRun);
}

export function getCompareRun(token, compareRunId) {
  return apiRequest(`/api/v1/compare-runs/${compareRunId}`, { token });
}

export async function getContractCompareRun(token, compareRunId) {
  const compareRun = await apiRequest(`/api/v1/contract-compare-runs/${compareRunId}`, { token });
  return normalizeContractCompareRun(compareRun);
}

export function listCompareRunChangeItems(token, compareRunId, options = {}) {
  const params = new URLSearchParams();
  if (Number.isFinite(Number(options.limit))) {
    params.set("limit", String(Number(options.limit)));
  }
  if (Number.isFinite(Number(options.offset)) && Number(options.offset) > 0) {
    params.set("offset", String(Number(options.offset)));
  } else if (Number.isFinite(Number(options.offset)) && Number(options.offset) === 0 && options.limit) {
    params.set("offset", "0");
  }
  if (options.search) {
    params.set("search", String(options.search));
  }
  if (options.changeType && options.changeType !== "all") {
    params.set("change_type", String(options.changeType));
  }
  if (options.reviewStatus && options.reviewStatus !== "all") {
    params.set("review_status", String(options.reviewStatus));
  }
  if (options.aiStatus && options.aiStatus !== "all") {
    params.set("ai_status", String(options.aiStatus));
  }
  const query = params.toString();
  return apiRequest(`/api/v1/compare-runs/${compareRunId}/change-items${query ? `?${query}` : ""}`, { token });
}

export function listContractClauseChanges(token, compareRunId, { limit, offset } = {}) {
  const query = buildQueryString({ limit, offset });
  return apiRequest(`/api/v1/contract-compare-runs/${compareRunId}/clause-changes${query}`, { token });
}

export async function exportReviewReport(token, compareRunId) {
  const response = await fetch(`${API_BASE_URL}/api/v1/contract-compare-runs/${compareRunId}/export-review-report`, {
    credentials: "include",
  });
  if (!response.ok) {
    const errorDetails = await response.json().catch(() => ({}));
    const message = extractErrorMessage(errorDetails) || "Failed to export review report.";
    throw new ApiError(message, response.status, errorDetails);
  }
  const blob = await response.blob();
  const disposition = response.headers.get("Content-Disposition") || "";
  const match = disposition.match(/filename="?([^"]+)"?/);
  const filename = match ? match[1] : `Review_Report_${compareRunId}.docx`;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export function generateCompareRunAiDrafts(token, compareRunId, payload = { force_regenerate: false }) {
  return apiRequest(`/api/v1/compare-runs/${compareRunId}/ai-review-drafts/generate`, {
    method: "POST",
    token,
    body: payload
  });
}

export function getAiBatchJob(token, jobId) {
  return apiRequest(`/api/v1/ai-batch-jobs/${jobId}`, { token });
}

export function getAiTaskJob(token, jobId, { signal } = {}) {
  return apiRequest(`/api/v1/ai-jobs/${jobId}`, { token, signal });
}

export function listProjectAiTaskJobs(token, projectId, { status, taskType, limit, offset } = {}) {
  const query = buildQueryString({ status, task_type: taskType, limit, offset });
  return apiRequestWithMeta(`/api/v1/projects/${projectId}/ai-jobs${query}`, { token });
}

function waitForPollDelay(ms, signal) {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(signal.reason || new DOMException("Aborted", "AbortError"));
      return;
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    function onAbort() {
      clearTimeout(timer);
      reject(signal.reason || new DOMException("Aborted", "AbortError"));
    }
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

const DEFAULT_AI_TASK_POLL_TIMEOUT_MS = 180000;
const pendingTimedOutAiJobs = new Map();

export function clearPendingAiTaskJobs() {
  pendingTimedOutAiJobs.clear();
}

export async function pollAiTaskJob(
  token,
  jobId,
  { intervalMs = 1000, timeoutMs = DEFAULT_AI_TASK_POLL_TIMEOUT_MS, signal, onUpdate } = {}
) {
  const deadline = Date.now() + timeoutMs;
  while (true) {
    const job = await getAiTaskJob(token, jobId, { signal });
    if (typeof onUpdate === "function") {
      onUpdate(job);
    }
    if (job?.status === "completed") {
      return job.result;
    }
    if (job?.status === "failed") {
      throw new ApiError(
        job.error_message || "AI background task failed. Please try again.",
        500,
        job
      );
    }
    if (Date.now() >= deadline) {
      throw new ApiError(
        "AI task is still running in the background. Try again to check its status and load the result.",
        504,
        { job_id: jobId, timed_out: true, job }
      );
    }
    await waitForPollDelay(intervalMs, signal);
  }
}

async function runAiTaskRequest(
  token,
  path,
  {
    method = "POST",
    body,
    asyncMode = true,
    pollIntervalMs = 1000,
    timeoutMs = DEFAULT_AI_TASK_POLL_TIMEOUT_MS,
    signal,
    onUpdate
  } = {}
) {
  const jobCacheKey = `${method.toUpperCase()}:${path}`;
  if (asyncMode && pendingTimedOutAiJobs.has(jobCacheKey)) {
    const previousJobId = pendingTimedOutAiJobs.get(jobCacheKey);
    let existingJob = null;
    try {
      existingJob = await getAiTaskJob(token, previousJobId, { signal });
    } catch (lookupErr) {
      if (lookupErr?.name === "AbortError") {
        throw lookupErr;
      }
      if (lookupErr instanceof ApiError && lookupErr.status === 401) {
        throw lookupErr;
      }
      pendingTimedOutAiJobs.delete(jobCacheKey);
    }

    if (existingJob) {
      if (typeof onUpdate === "function") {
        onUpdate(existingJob);
      }
      if (existingJob.status === "completed") {
        pendingTimedOutAiJobs.delete(jobCacheKey);
        return existingJob.result;
      }
      if (existingJob.status === "queued" || existingJob.status === "running") {
        try {
          const result = await pollAiTaskJob(token, previousJobId, {
            intervalMs: pollIntervalMs,
            timeoutMs,
            signal,
            onUpdate
          });
          pendingTimedOutAiJobs.delete(jobCacheKey);
          return result;
        } catch (pollErr) {
          if (!(pollErr instanceof ApiError && pollErr.status === 504) && pollErr?.name !== "AbortError") {
            pendingTimedOutAiJobs.delete(jobCacheKey);
          }
          throw pollErr;
        }
      }
      pendingTimedOutAiJobs.delete(jobCacheKey);
    }
  }

  const headers = asyncMode ? { Prefer: "respond-async" } : {};
  const { status, payload } = await apiRequestWithStatus(path, {
    method,
    token,
    body,
    headers,
    signal
  });
  const data = payload?.data ?? payload;
  if (status === 202 && data && typeof data === "object" && data.job_id) {
    if (data.status === "completed") {
      pendingTimedOutAiJobs.delete(jobCacheKey);
      return data.result;
    }
    if (data.status === "failed") {
      pendingTimedOutAiJobs.delete(jobCacheKey);
      throw new ApiError(
        data.error_message || "AI background task failed. Please try again.",
        500,
        data
      );
    }
    try {
      const result = await pollAiTaskJob(token, data.job_id, {
        intervalMs: pollIntervalMs,
        timeoutMs,
        signal,
        onUpdate
      });
      pendingTimedOutAiJobs.delete(jobCacheKey);
      return result;
    } catch (pollErr) {
      if (pollErr instanceof ApiError && pollErr.status === 504) {
        pendingTimedOutAiJobs.set(jobCacheKey, data.job_id);
      } else if (pollErr?.name !== "AbortError") {
        pendingTimedOutAiJobs.delete(jobCacheKey);
      }
      throw pollErr;
    }
  }
  return data;
}

export function getChangeItem(token, changeItemId) {
  return apiRequest(`/api/v1/change-items/${changeItemId}`, { token });
}

export function updateChangeItem(token, changeItemId, payload) {
  return apiRequest(`/api/v1/change-items/${changeItemId}`, {
    method: "PATCH",
    token,
    body: payload
  });
}

export function createChangeItemComment(token, changeItemId, payload) {
  return apiRequest(`/api/v1/change-items/${changeItemId}/comments`, {
    method: "POST",
    token,
    body: payload
  });
}

export function regenerateChangeItemAiDraft(
  token,
  changeItemId,
  payload = { force_regenerate: true },
  options = {}
) {
  return runAiTaskRequest(
    token,
    `/api/v1/change-items/${changeItemId}/ai-review-draft/generate`,
    { method: "POST", body: payload, ...options }
  );
}

export function generateCompareRunAiSummaryDraft(token, compareRunId, options = {}) {
  return runAiTaskRequest(
    token,
    `/api/v1/compare-runs/${compareRunId}/ai-summary-drafts/generate`,
    { method: "POST", ...options }
  );
}

export async function exportCompareRunDocx(token, compareRunId, summaryText = null) {
  const response = await fetch(`${API_BASE_URL}/api/v1/compare-runs/${compareRunId}/export/docx`, {
    method: "POST",
    headers: buildHeaders(token, { "Content-Type": "application/json" }, "POST"),
    body: JSON.stringify({ summary_text: summaryText }),
    credentials: "include",
  });
  if (!response.ok) {
    const text = await response.text().catch(() => "Export failed");
    throw new ApiError(text, response.status);
  }
  const blob = await response.blob();
  const disposition = response.headers.get("Content-Disposition") || "";
  const filenameMatch = disposition.match(/filename="?([^"]+)"?/);
  const filename = filenameMatch ? filenameMatch[1] : `redline-report-CR-${compareRunId}.docx`;
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

export function listProjectRequirements(token, projectId, { limit, offset } = {}) {
  const query = buildQueryString({ limit, offset });
  return apiRequest(`/api/v1/projects/${projectId}/requirements${query}`, { token });
}

export function createProjectRequirement(token, projectId, payload) {
  return apiRequest(`/api/v1/projects/${projectId}/requirements`, {
    method: "POST",
    token,
    body: payload
  });
}

export function updateRequirement(token, requirementId, payload) {
  return apiRequest(`/api/v1/requirements/${requirementId}`, {
    method: "PATCH",
    token,
    body: payload
  });
}

export function deleteRequirement(token, requirementId) {
  return apiRequest(`/api/v1/requirements/${requirementId}`, {
    method: "DELETE",
    token
  });
}

export function createRequirementLink(token, changeItemId, requirementId, notes = "") {
  return apiRequest(`/api/v1/change-items/${changeItemId}/requirement-links`, {
    method: "POST",
    token,
    body: { requirement_id: requirementId, notes }
  });
}

export function acceptTraceabilitySuggestion(token, changeItemId, requirementId, suggestionToken, notes = "") {
  return apiRequest(`/api/v1/change-items/${changeItemId}/requirement-links/ai-suggested`, {
    method: "POST",
    token,
    body: { requirement_id: requirementId, suggestion_token: suggestionToken, notes }
  });
}

export function suggestTraceabilityLinks(token, changeItemId, options = {}) {
  return runAiTaskRequest(
    token,
    `/api/v1/change-items/${changeItemId}/suggest-links`,
    { method: "POST", ...options }
  );
}

export function deleteRequirementLink(token, changeItemId, requirementId) {
  return apiRequest(`/api/v1/change-items/${changeItemId}/requirement-links/${requirementId}`, {
    method: "DELETE",
    token
  });
}

export function listProjectTestCases(token, projectId, { limit, offset } = {}) {
  const query = buildQueryString({ limit, offset });
  return apiRequest(`/api/v1/projects/${projectId}/test-cases${query}`, { token });
}

export function createProjectTestCase(token, projectId, payload) {
  return apiRequest(`/api/v1/projects/${projectId}/test-cases`, {
    method: "POST",
    token,
    body: payload
  });
}

export function updateTestCase(token, testCaseId, payload) {
  return apiRequest(`/api/v1/test-cases/${testCaseId}`, {
    method: "PATCH",
    token,
    body: payload
  });
}

export function deleteTestCase(token, testCaseId) {
  return apiRequest(`/api/v1/test-cases/${testCaseId}`, {
    method: "DELETE",
    token
  });
}

export function listRequirementTestCaseMappings(token, requirementId, { limit, offset } = {}) {
  const query = buildQueryString({ limit, offset });
  return apiRequest(`/api/v1/requirements/${requirementId}/test-case-mappings${query}`, { token });
}

export function createRequirementTestCaseMapping(token, requirementId, testCaseId, notes = "") {
  return apiRequest(`/api/v1/requirements/${requirementId}/test-case-mappings`, {
    method: "POST",
    token,
    body: { test_case_id: testCaseId, notes }
  });
}

export function deleteRequirementTestCaseMapping(token, requirementId, testCaseId) {
  return apiRequest(`/api/v1/requirements/${requirementId}/test-case-mappings/${testCaseId}`, {
    method: "DELETE",
    token
  });
}

export function listContractChatSessions(token, contractId, { limit, offset } = {}) {
  const query = buildQueryString({ limit, offset });
  return apiRequest(`/api/v1/contracts/${contractId}/chat/sessions${query}`, { token });
}

export function createContractChatSession(token, contractId, payload) {
  return apiRequest(`/api/v1/contracts/${contractId}/chat/sessions`, {
    method: "POST",
    token,
    body: payload
  });
}

export function listContractChatMessages(token, contractId, sessionId, { limit, offset } = {}) {
  const query = buildQueryString({ limit, offset });
  return apiRequest(`/api/v1/contracts/${contractId}/chat/sessions/${sessionId}/messages${query}`, { token });
}

export function sendContractChatMessage(token, contractId, sessionId, payload) {
  return apiRequest(`/api/v1/contracts/${contractId}/chat/sessions/${sessionId}/messages`, {
    method: "POST",
    token,
    body: payload
  });
}

export function createContractChatAttempt(token, contractId, sessionId, payload) {
  return apiRequest(`/api/v1/contracts/${contractId}/chat/sessions/${sessionId}/attempts`, {
    method: "POST",
    token,
    body: payload
  });
}

export function cancelContractChatAttempt(token, contractId, sessionId, attemptId) {
  return apiRequest(`/api/v1/contracts/${contractId}/chat/sessions/${sessionId}/attempts/${attemptId}/cancel`, {
    method: "POST",
    token
  });
}
