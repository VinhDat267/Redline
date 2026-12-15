import { useEffect, useRef, useState, useMemo } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { ArrowRight, MessageSquare, Save, Sparkles, Flag, FileCode, Database, GitCommit, UserCircle, CheckCircle2, Clock, CircleDashed, RefreshCw, FileDiff, Download } from "lucide-react";
import { decodeId, encodeId } from "../lib/idCodec";
import { computeWordDiff } from "../lib/textDiff";
import { Toast } from "../components/Toast";

import { useAuth } from "../auth/AuthContext";
import { useOptionalActiveProject } from "../context/ActiveProjectContext";
import { useProjectRole } from "../hooks/useProjectRole";
import { canReviewProject, normalizeProjectRole } from "../lib/projectRoles";
import {
  ApiError,
  createChangeItemComment,
  getChangeItem,
  getCompareRun,
  listCompareRunChangeItems,
  listProjectMembers,
  regenerateChangeItemAiDraft,
  updateChangeItem,
  exportReviewReport
} from "../lib/api";
import {
  buildChangeHeadline,
  formatReviewStatus,
  resolveSelectedChangeId
} from "../lib/compareWorkspace";
import { formatDateTime } from "../lib/formatters";

// Function removed because we render AI fields individually in the UI

const REVIEW_QUEUE_PAGE_SIZE = 8;

function buildAssigneeOptions(user, changeItem, projectMembers = []) {
  const options = new Map();

  projectMembers.forEach(member => {
    options.set(String(member.user_id), member.user_display_name || member.user_email || `User ID: ${member.user_id}`);
  });

  if (user?.id && !options.has(String(user.id))) {
    options.set(String(user.id), user.display_name || user.email || `User ${user.id}`);
  }

  if (changeItem?.assignee_user_id && !options.has(String(changeItem.assignee_user_id))) {
    options.set(
      String(changeItem.assignee_user_id),
      changeItem.assignee_display_name || `User ${changeItem.assignee_user_id}`
    );
  }

  if (changeItem?.ai_review_draft?.suggested_assignee_user_id) {
    const suggestedId = String(changeItem.ai_review_draft.suggested_assignee_user_id);
    if (!options.has(suggestedId)) {
      options.set(suggestedId, `Suggested user ${suggestedId}`);
    }
  }

  return Array.from(options.entries()).map(([value, label]) => ({ value, label }));
}

function formatAiConfidence(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) {
    return null;
  }

  const normalizedValue = Number(value);
  const percentage = normalizedValue <= 1
    ? Math.round(normalizedValue * 100)
    : Math.round(normalizedValue);

  return `${Math.max(0, Math.min(100, percentage))}%`;
}

function normalizeQueueSearch(value) {
  return String(value ?? "").trim().toLowerCase();
}

function matchesQueueSearch(item, search) {
  if (!search) {
    return true;
  }

  return [
    item.section_title,
    item.surface_key,
    item.summary,
    item.old_content,
    item.new_content
  ]
    .filter(Boolean)
    .some((value) => String(value).toLowerCase().includes(search));
}

function clampPage(value, totalPages) {
  if (!Number.isInteger(value) || value < 1) {
    return 1;
  }

  return Math.min(value, Math.max(totalPages, 1));
}

function isEditableElement(element) {
  if (!element) return false;
  const tag = element.tagName;
  return (
    tag === "INPUT" ||
    tag === "TEXTAREA" ||
    tag === "SELECT" ||
    element.isContentEditable === true ||
    element.getAttribute?.("contenteditable") === "true" ||
    element.getAttribute?.("contenteditable") === ""
  );
}

export function ReviewPanelPage() {
  const { logout, token, user } = useAuth();
  const { setActiveProject } = useOptionalActiveProject();
  const { compareRunId: rawCompareRunId } = useParams();
  const compareRunId = decodeId(rawCompareRunId);
  const [searchParams, setSearchParams] = useSearchParams();
  const [compareRun, setCompareRun] = useState(null);
  const [queue, setQueue] = useState([]);
  const [projectMembers, setProjectMembers] = useState([]);
  const [changeItem, setChangeItem] = useState(null);
  const [reviewStatus, setReviewStatus] = useState("open");
  const [assigneeUserId, setAssigneeUserId] = useState("");
  const [reviewSummary, setReviewSummary] = useState("");
  const [commentDraft, setCommentDraft] = useState("");
  const [error, setError] = useState("");
  const [reviewMessage, setReviewMessage] = useState("");
  const [commentMessage, setCommentMessage] = useState("");
  const [aiMessage, setAiMessage] = useState("");
  const [_isLoading, setIsLoading] = useState(true);
  const [isSavingReview, setIsSavingReview] = useState(false);
  const [isSubmittingComment, setIsSubmittingComment] = useState(false);
  const [isRegeneratingAiDraft, setIsRegeneratingAiDraft] = useState(false);
  const [isExportingReport, setIsExportingReport] = useState(false);
  const [queueOpen, setQueueOpen] = useState(true);
  const [commentsOpen, setCommentsOpen] = useState(false);
  const requestedChangeId = decodeId(searchParams.get("change"));
  const queueSearch = searchParams.get("queueSearch") ?? "";
  const queueChangeType = searchParams.get("queueChangeType") ?? "all";
  const queueReviewStatus = searchParams.get("queueReviewStatus") ?? "all";
  const queueAiStatus = searchParams.get("queueAiStatus") ?? "all";
  const normalizedSearch = normalizeQueueSearch(queueSearch);
  const filteredQueue = queue.filter((item) => {
    if (!matchesQueueSearch(item, normalizedSearch)) {
      return false;
    }

    if (queueChangeType !== "all" && item.change_type !== queueChangeType) {
      return false;
    }

    if (queueReviewStatus !== "all" && item.review_status !== queueReviewStatus) {
      return false;
    }

    if (queueAiStatus !== "all" && item.ai_generation_status !== queueAiStatus) {
      return false;
    }

    return true;
  });
  const selectedChangeId = resolveSelectedChangeId(compareRun, filteredQueue, requestedChangeId);
  const selectedChangeIdRef = useRef(null);
  const aiDraftAbortRef = useRef(null);
  const handleSaveReviewRef = useRef(null); // always points to the latest handleSaveReview (stale-closure guard)
  const userIdRef = useRef(user?.id ?? null);
  userIdRef.current = user?.id ?? null;
  const selectedChangeReady = Boolean(
    changeItem
    && selectedChangeId
    && String(changeItem.id) === String(selectedChangeId)
  );
  const selectedQueueIndex = filteredQueue.findIndex((item) => item.id === selectedChangeId);
  const totalPages = Math.max(1, Math.ceil(filteredQueue.length / REVIEW_QUEUE_PAGE_SIZE));
  const requestedPage = Number.parseInt(searchParams.get("page") ?? "", 10);
  const currentPage = searchParams.has("page")
    ? clampPage(requestedPage, totalPages)
    : clampPage(
      selectedQueueIndex >= 0 ? Math.floor(selectedQueueIndex / REVIEW_QUEUE_PAGE_SIZE) + 1 : 1,
      totalPages
    );
  const pageStartIndex = (currentPage - 1) * REVIEW_QUEUE_PAGE_SIZE;
  const paginatedQueue = filteredQueue.slice(pageStartIndex, pageStartIndex + REVIEW_QUEUE_PAGE_SIZE);

  useEffect(() => {
    let isCurrent = true;

    async function loadReviewWorkspace() {
      setIsLoading(true);
      setError("");
      setAiMessage("");

      if (!Number.isInteger(compareRunId) || compareRunId <= 0) {
        setIsLoading(false);
        setError("Invalid comparison run ID format.");
        return;
      }

      try {
        const compareRunPayload = await getCompareRun(token, compareRunId);
        const queuePayload = await listCompareRunChangeItems(token, compareRunId);
        const membersPayload = compareRunPayload?.document?.project_id
          ? await listProjectMembers(token, compareRunPayload.document.project_id)
          : [];

        if (!isCurrent) {
          return;
        }

        setCompareRun(compareRunPayload);
        const resolvedMemberRole = normalizeProjectRole(
          membersPayload.find((member) => member.user_id === userIdRef.current)?.role
        ) || null;
        if (compareRunPayload?.document?.project_id) {
          setActiveProject({
            id: compareRunPayload.document.project_id,
            name: compareRunPayload.document.project_name,
            ...(resolvedMemberRole ? { current_user_role: resolvedMemberRole } : {})
          });
        }
        setQueue(queuePayload);
        setProjectMembers(membersPayload);
      } catch (loadError) {
        if (loadError instanceof ApiError && loadError.status === 401) {
          logout();
          return;
        }

        if (isCurrent) {
          setError(loadError.message);
        }
      } finally {
        if (isCurrent) {
          setIsLoading(false);
        }
      }
    }

    void loadReviewWorkspace();

    return () => {
      isCurrent = false;
    };
  }, [compareRunId, logout, token]);

  useEffect(() => {
    selectedChangeIdRef.current = selectedChangeId ? String(selectedChangeId) : null;
  }, [selectedChangeId]);

  function isStillSelectedChange(changeId) {
    return selectedChangeIdRef.current === String(changeId);
  }

  useEffect(() => {
    let isCurrent = true;

    async function loadSelectedChange() {
      if (!selectedChangeId) {
        setChangeItem(null);
        setReviewStatus("open");
        setAssigneeUserId("");
        setReviewSummary("");
        setCommentDraft("");
        return;
      }

      setChangeItem(null);
      setReviewStatus("open");
      setAssigneeUserId("");
      setReviewSummary("");
      setCommentDraft("");

      try {
        const changeItemPayload = await getChangeItem(token, selectedChangeId);

        if (!isCurrent) {
          return;
        }

        setChangeItem(changeItemPayload);
        setReviewStatus(changeItemPayload.review_status ?? "open");
        setAssigneeUserId(changeItemPayload.assignee_user_id ? String(changeItemPayload.assignee_user_id) : "");
        setReviewSummary(changeItemPayload.summary ?? "");
      } catch (loadError) {
        if (loadError instanceof ApiError && loadError.status === 401) {
          logout();
          return;
        }

        if (isCurrent) {
          setError(loadError.message);
          setChangeItem(null);
        }
      }
    }

    void loadSelectedChange();

    return () => {
      isCurrent = false;
    };
  }, [logout, selectedChangeId, token]);

  function updateQueueParams(updates) {
    const nextParams = new URLSearchParams(searchParams);

    Object.entries(updates).forEach(([key, value]) => {
      if (value === null || value === undefined || value === "" || value === "all") {
        nextParams.delete(key);
        return;
      }

      nextParams.set(key, key === "change" ? encodeId(value) : String(value));
    });

    setSearchParams(nextParams);
  }

  const currentUserMembership = projectMembers.find((member) => member.user_id === user?.id);
  const memberRole = normalizeProjectRole(currentUserMembership?.role) || null;
  const projectRoleFromHook = useProjectRole(memberRole ? null : compareRun?.document?.project_id);
  const projectRole = memberRole ?? projectRoleFromHook;
  const canReview = !projectRole || canReviewProject(projectRole);

  useEffect(() => {
    if (!compareRun?.document?.project_id || !memberRole) {
      return;
    }
    setActiveProject({
      id: compareRun.document.project_id,
      name: compareRun.document.project_name,
      current_user_role: memberRole
    });
  }, [compareRun?.document?.project_id, compareRun?.document?.project_name, memberRole, setActiveProject]);

  async function handleSaveReview() {
    if (!selectedChangeReady || !canReview) {
      return;
    }

    const activeChangeId = changeItem.id;
    setIsSavingReview(true);
    setError("");
    setReviewMessage("");
    setCommentMessage("");
    setAiMessage("");

    try {
      const payload = await updateChangeItem(token, changeItem.id, {
        review_status: reviewStatus,
        assignee_user_id: assigneeUserId ? Number(assigneeUserId) : null,
        summary: reviewSummary.trim() || null
      });

      setQueue((currentQueue) =>
        currentQueue.map((item) =>
          item.id === payload.id
            ? {
              ...item,
              review_status: payload.review_status,
              summary: payload.summary ?? item.summary
            }
            : item
        )
      );
      if (isStillSelectedChange(activeChangeId)) {
        setChangeItem(payload);
        setReviewStatus(payload.review_status);
        setAssigneeUserId(payload.assignee_user_id ? String(payload.assignee_user_id) : "");
        setReviewSummary(payload.summary ?? "");
        setReviewMessage("Review saved successfully.");

        // Clean auto-advance to next unreviewed/unresolved item after saving resolved
        if (payload.review_status === "resolved") {
          const currentIndex = filteredQueue.findIndex(item => item.id === payload.id);
          const nextUnresolved = filteredQueue.slice(currentIndex + 1).find(item => item.review_status !== "resolved");
          const targetNext = nextUnresolved || (currentIndex < filteredQueue.length - 1 ? filteredQueue[currentIndex + 1] : null);
          if (targetNext) {
            setTimeout(() => {
              updateQueueParams({ change: String(targetNext.id) });
            }, 600);
          }
        }
      }
    } catch (saveError) {
      if (saveError instanceof ApiError && saveError.status === 401) {
        logout();
        return;
      }

      setError(saveError.message);
    } finally {
      setIsSavingReview(false);
    }
  }

  // Keep ref current on every render so the keyboard shortcut always dispatches the latest handler
  useEffect(() => { handleSaveReviewRef.current = handleSaveReview; });

  async function handleAddComment() {
    if (!selectedChangeReady || !canReview) {
      return;
    }

    const activeChangeId = changeItem.id;
    const nextComment = commentDraft.trim();
    if (!nextComment) {
      setError("Review comment is required.");
      return;
    }

    setIsSubmittingComment(true);
    setError("");
    setReviewMessage("");
    setCommentMessage("");
    setAiMessage("");

    try {
      const payload = await createChangeItemComment(token, changeItem.id, {
        content: nextComment
      });

      if (!isStillSelectedChange(activeChangeId)) {
        return;
      }

      setChangeItem((currentValue) => {
        if (!currentValue || String(currentValue.id) !== String(activeChangeId)) {
          return currentValue;
        }

        return {
          ...currentValue,
          comments: [...(currentValue.comments ?? []), payload]
        };
      });
      setCommentDraft("");
      setCommentMessage("Comment added.");
    } catch (commentError) {
      if (commentError instanceof ApiError && commentError.status === 401) {
        logout();
        return;
      }

      setError(commentError.message);
    } finally {
      setIsSubmittingComment(false);
    }
  }

  useEffect(() => {
    aiDraftAbortRef.current?.abort();
    aiDraftAbortRef.current = null;
    setIsRegeneratingAiDraft(false);
    return () => {
      aiDraftAbortRef.current?.abort();
      aiDraftAbortRef.current = null;
    };
  }, [selectedChangeId]);

  async function handleRegenerateAiDraft() {
    if (!selectedChangeReady || !canReview) {
      return;
    }

    aiDraftAbortRef.current?.abort();
    const controller = new AbortController();
    aiDraftAbortRef.current = controller;
    const activeChangeId = changeItem.id;
    setIsRegeneratingAiDraft(true);
    setError("");
    setReviewMessage("");
    setCommentMessage("");
    setAiMessage("");

    try {
      const payload = await regenerateChangeItemAiDraft(
        token,
        changeItem.id,
        { force_regenerate: true },
        { signal: controller.signal }
      );

      if (controller.signal.aborted || !isStillSelectedChange(activeChangeId)) {
        return;
      }

      setChangeItem((currentValue) => {
        if (!currentValue || String(currentValue.id) !== String(activeChangeId)) {
          return currentValue;
        }

        return {
          ...currentValue,
          ai_review_draft: payload.ai_review_draft
        };
      });
      setQueue((currentQueue) =>
        currentQueue.map((item) =>
          item.id === activeChangeId
            ? {
              ...item,
              ai_generation_status: payload.ai_review_draft?.generation_status ?? item.ai_generation_status,
              has_ai_review_draft: Boolean(payload.ai_review_draft)
            }
            : item
        )
      );
      const draft = payload.ai_review_draft;
      if (draft?.generation_status === "failed" || draft?.error_message) {
        setError(draft?.error_message || "AI review draft generation failed.");
      } else {
        setAiMessage("AI draft refreshed.");
      }
    } catch (generationError) {
      if (generationError?.name === "AbortError" || controller.signal.aborted || !isStillSelectedChange(activeChangeId)) {
        return;
      }
      if (generationError instanceof ApiError && generationError.status === 401) {
        logout();
        return;
      }

      setError(generationError.message);
    } finally {
      if (aiDraftAbortRef.current === controller) {
        aiDraftAbortRef.current = null;
      }
      if (!controller.signal.aborted && isStillSelectedChange(activeChangeId)) {
        setIsRegeneratingAiDraft(false);
      }
    }
  }

  const assigneeOptions = buildAssigneeOptions(user, changeItem, projectMembers);
  const aiConfidenceLabel = formatAiConfidence(changeItem?.ai_review_draft?.confidence);
  const currentChangeIndex = filteredQueue.findIndex(i => i.id === selectedChangeId);
  const prevChange = currentChangeIndex > 0 ? filteredQueue[currentChangeIndex - 1] : null;
  const nextChange = currentChangeIndex < filteredQueue.length - 1 ? filteredQueue[currentChangeIndex + 1] : null;

  /* ── Word-level diff for full-screen render ──────────────── */
  const diffParts = useMemo(() => {
    return computeWordDiff(changeItem?.old_content, changeItem?.new_content);
  }, [changeItem?.id, changeItem?.old_content, changeItem?.new_content]);

  const oldTokens = diffParts.filter(p => !p.added);
  const newTokens = diffParts.filter(p => !p.removed);

  /* ── Keyboard shortcuts ── */
  useEffect(() => {
    function handleKeyDown(e) {
      if (isEditableElement(e.target) || isEditableElement(document.activeElement)) return;

      if ((e.key === 's' || e.key === 'S') && (e.ctrlKey || e.metaKey) && !e.altKey) {
        if (!canReview) return;
        e.preventDefault();
        handleSaveReviewRef.current?.();
        return;
      }

      if (e.ctrlKey || e.metaKey || e.altKey) return;

      if (e.key === 'j' || e.key === 'J') {
        if (nextChange) {
          setSearchParams((prev) => {
            const nextParams = new URLSearchParams(prev);
            nextParams.set('change', encodeId(nextChange.id));
            return nextParams;
          });
        }
      } else if (e.key === 'k' || e.key === 'K') {
        if (prevChange) {
          setSearchParams((prev) => {
            const nextParams = new URLSearchParams(prev);
            nextParams.set('change', encodeId(prevChange.id));
            return nextParams;
          });
        }
      } else if (e.key === '1') {
        if (canReview) setReviewStatus('open');
      } else if (e.key === '2') {
        if (canReview) setReviewStatus('in_review');
      } else if (e.key === '3') {
        if (canReview) setReviewStatus('resolved');
      } else if (e.key === 'q' || e.key === 'Q') {
        setQueueOpen(o => !o);
      }
    }
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [canReview, prevChange, nextChange, setSearchParams]);

  return (
    <div className="ws-root" style={{ display: 'flex', flexDirection: 'column', overflow: 'hidden', width: '100%', height: 'calc(100vh - 52px)', background: '#F8F8F8', color: '#0A0A0A', fontFamily: 'inherit', position: 'relative' }}>

      {/* ─── Global Styles ───────────────────────────────────────── */}
      <style>{`
        @keyframes rwSpin { to { transform:rotate(360deg); } }
        @keyframes rwFadeSlideUp { from { opacity:0; transform:translateY(12px); } to { opacity:1; transform:translateY(0); } }
        @keyframes rwSlideInLeft { from { opacity:0; transform:translateX(-16px); } to { opacity:1; transform:translateX(0); } }
        .rw-fade-up { animation: rwFadeSlideUp 220ms cubic-bezier(.22,.68,0,1.2) both; }
        .rw-slide-left { animation: rwSlideInLeft 200ms ease-out both; }
        .diff-token-added { background:var(--ins-bg)!important; color:var(--ins)!important; text-decoration:underline!important; text-decoration-thickness:1px!important; text-underline-offset:3px!important; font-weight:inherit!important; border-radius:2px!important; padding:0 1px!important; }
        .diff-token-removed { background:var(--del-bg)!important; color:var(--del)!important; text-decoration:line-through!important; text-decoration-thickness:1px!important; font-weight:inherit!important; border-radius:2px!important; padding:0 1px!important; }
        .diff-content { font-family:inherit!important; font-size: 16px!important; line-height:1.7!important; color:#0A0A0A!important; white-space:pre-wrap!important; word-break:break-word!important; }
        .jv-half { flex:1; display:flex; flex-direction:column; overflow:hidden; }
        .jv-half-body { flex:1; overflow-y:auto; padding:28px 32px; font-family:inherit; font-size: 16px; line-height:1.7; color:#0A0A0A; white-space:pre-wrap; word-break:break-word; }
        .jv-nav-btn { display:flex; align-items:center; gap:6px; padding:5px 12px; border-radius:7px; border:1px solid #E6E6E6; background:#fff; color:#3D3D3D; font-size: 13px; font-weight:600; cursor:pointer; transition: background-color 150ms ease, border-color 150ms ease, color 150ms ease; }
        .jv-nav-btn:hover:not(:disabled) { background:#F8F8F8; color:#0A0A0A; }
        .jv-nav-btn:disabled { opacity:0.35; cursor:not-allowed; }
        .jv-status-chip { flex:1; display:flex; flex-direction:column; align-items:center; gap:3px; padding:6px 4px; border-radius:8px; border:1px solid #E6E6E6; background:#fff; font-size: 13px; font-weight: 600; letter-spacing: 0; color:#6B6B6B; cursor:pointer; transition: background-color 150ms ease, border-color 150ms ease, color 150ms ease; }
        .jv-status-chip:hover { opacity:0.85; }
        .queue-q-btn:hover { background:#F8F8F8!important; }
      `}</style>

      {/* ─── TOP NAVIGATION BAR ─────────────────────────────────── */}
      <div className="ws-toolbar" style={{ flexShrink: 0, height: '52px', borderBottom: '1px solid #E6E6E6', background: '#fff', display: 'flex', alignItems: 'center', padding: '0 16px', gap: '10px', zIndex: 10 }}>

        {/* Queue toggle */}
        <button type="button" onClick={() => setQueueOpen(o => !o)}
          style={{ display: 'flex', alignItems: 'center', gap: '5px', padding: '5px 10px', borderRadius: '7px', border: '1px solid #E6E6E6', background: queueOpen ? '#EEEEEE' : '#fff', color: queueOpen ? '#3D3D3D' : '#3D3D3D', fontSize: '13px', fontWeight: 600, cursor: 'pointer', transition: 'background-color 150ms ease, border-color 150ms ease, color 150ms ease', flexShrink: 0 }}>
          {queueOpen ? 'Hide' : `Queue (${filteredQueue.length})`}
        </button>

        {/* Export Review Report */}
        <button type="button" disabled={!compareRun || filteredQueue.length === 0 || isExportingReport}
          onClick={async () => {
            setError(""); setIsExportingReport(true);
            try {
              await exportReviewReport(token, compareRunId);
              setReviewMessage("Review report downloaded.");
            } catch (err) {
              if (err instanceof ApiError && err.status === 401) { logout(); return; }
              setError(err.message);
            } finally { setIsExportingReport(false); }
          }}
          style={{ display: 'flex', alignItems: 'center', gap: '4px', padding: '5px 10px', borderRadius: '7px', border: '1px solid #E6E6E6', background: '#fff', color: '#3D3D3D', fontSize: '13px', fontWeight: 600, cursor: !compareRun || filteredQueue.length === 0 || isExportingReport ? 'not-allowed' : 'pointer', opacity: !compareRun || filteredQueue.length === 0 || isExportingReport ? 0.6 : 1, transition: 'background-color 150ms ease, border-color 150ms ease, color 150ms ease', flexShrink: 0 }}>
          {isExportingReport ? '…' : <><Download size={12} /> Export</>}
        </button>

        {/* Prev / Index / Next */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '6px', flexShrink: 0 }}>
          <button type="button" className="jv-nav-btn" disabled={!prevChange}
            onClick={() => prevChange && updateQueueParams({ change: String(prevChange.id) })}>
            ← Prev
          </button>
          <span style={{ fontSize: '13px', color: '#6B6B6B', fontWeight: 600, minWidth: '52px', textAlign: 'center' }}>
            {currentChangeIndex >= 0 ? `${currentChangeIndex + 1} / ${filteredQueue.length}` : '— / —'}
          </span>
          <button type="button" className="jv-nav-btn" disabled={!nextChange}
            onClick={() => nextChange && updateQueueParams({ change: String(nextChange.id) })}>
            Next →
          </button>
        </div>

        {/* Divider */}
        <div style={{ width: '1px', height: '20px', background: '#F3F3F3', flexShrink: 0 }} />

        {/* Change title + badges */}
        <div className="ws-title" style={{ flex: 1, display: 'flex', alignItems: 'center', gap: '8px', minWidth: 0, overflow: 'hidden' }}>
          {changeItem ? (
            <>
              <h2 style={{ position: 'absolute', width: '1px', height: '1px', padding: 0, margin: '-1px', overflow: 'hidden', clip: 'rect(0,0,0,0)', whiteSpace: 'nowrap', border: 0 }}>Review Workspace</h2>
              <h1 style={{ fontSize: '16px', fontWeight: 600, color: '#0A0A0A', margin: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                {buildChangeHeadline(changeItem)}
              </h1>
              {(() => {
                const ct = changeItem.change_type || 'modified';
                const cfg = { added: ['#EAF1FB', '#1D5FBF'], removed: ['#FFEDEA', '#C4242A'], modified: ['#EEEEEE', '#3D3D3D'] };
                const [bg, col] = cfg[ct] || cfg.modified;
                return <span style={{ fontSize: '13px', fontWeight: 600, padding: '2px 7px', borderRadius: '4px', background: bg, color: col, flexShrink: 0 }}>{ct}</span>;
              })()}
              <span style={{ fontSize: '13px', color: '#6B6B6B', fontFamily: 'var(--font-app-mono)', flexShrink: 0 }}>#{changeItem.id}</span>
              {compareRun && <span style={{ fontSize: '13px', fontWeight: 600, padding: '2px 6px', borderRadius: '4px', background: '#F8F8F8', color: '#6B6B6B', border: '1px solid #E6E6E6', flexShrink: 0 }}>{(() => { const n = Number(compareRun.id); return `CR-${String(n).padStart(4, '0')}`; })()}</span>}
              {/* Surface */}
              {changeItem.section_title ? null : (
                <span style={{ fontSize: '13px', color: '#6B6B6B', flexShrink: 0, display: 'flex', alignItems: 'center', gap: '3px' }}>
                  <span style={{ padding: '1px 5px', borderRadius: '3px', background: '#F8F8F8', fontSize: '13px', fontFamily: 'var(--font-app-mono)' }}>Clause #{changeItem.id}</span>
                </span>
              )}
            </>
          ) : (
            <span style={{ fontSize: '14px', color: '#6B6B6B' }}>Select a change from the queue</span>
          )}
        </div>

      </div>

      {!canReview && (
        <p
          role="note"
          style={{ flexShrink: 0, margin: 0, padding: '8px 16px', fontSize: '13px', color: '#3D3D3D', background: '#F8F8F8', borderBottom: '1px solid #E6E6E6' }}
        >
          You have <strong>{projectRole || "viewer"}</strong> access to this project. Only reviewers, editors, admins, and owners can
          update review status, post comments, or generate AI review drafts.
        </p>
      )}

      {/* ─── MAIN AREA (Queue drawer + Diff halves) ─────────────── */}
      <div className="ws-panes" style={{ flex: 1, display: 'flex', overflow: 'hidden', position: 'relative' }}>

        {/* Queue slide-over panel */}
        {queueOpen && (
          <section className="rw-slide-left ws-pane" style={{ width: '240px', flexShrink: 0, display: 'flex', flexDirection: 'column', height: '100%', background: '#F8F8F8', borderRight: '1px solid #E6E6E6', zIndex: 5 }}>
            <div style={{ padding: '10px 16px', borderBottom: '1px solid #E6E6E6', flexShrink: 0, display: 'flex', flexDirection: 'column', gap: '6px' }}>
              <h2 style={{ fontSize: '13px', fontWeight: 600, color: '#0A0A0A', margin: 0 }}>Clause Changes</h2>
              <input type="search" aria-label="Search clause changes" value={queueSearch}
                onChange={e => updateQueueParams({ queueSearch: e.target.value, page: null })}
                placeholder="Search changes…"
                onFocus={e => e.target.style.borderColor = '#0A0A0A'}
                onBlur={e => e.target.style.borderColor = '#E6E6E6'}
                style={{ width: '100%', padding: '5px 9px', borderRadius: '6px', border: '1px solid #E6E6E6', background: '#fff', color: '#0A0A0A', fontSize: '13px', outline: 'none', boxSizing: 'border-box' }} />
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '4px' }}>
                <label htmlFor="rw-queue-filter" className="sr-only" style={{ position: 'absolute', width: '1px', height: '1px', padding: 0, margin: '-1px', overflow: 'hidden', clip: 'rect(0,0,0,0)', whiteSpace: 'nowrap', border: 0 }}>Review queue status</label>
                {[['all', 'All', '#6B6B6B', 'Filter all'], ['open', 'Open', '#C4242A', 'Filter open'], ['in_review', 'In review', '#0A0A0A', 'Filter in review'], ['resolved', 'Resolved', '#2E7D32', 'Filter resolved']].map(([v, l, c, ariaLabel]) => (
                  <button key={v} type="button" aria-label={ariaLabel} onClick={() => updateQueueParams({ queueReviewStatus: v, page: null })}
                    style={{ flex: 1, padding: '3px 0', borderRadius: '5px', border: `1px solid ${queueReviewStatus === v ? c + '88' : '#E6E6E6'}`, background: queueReviewStatus === v ? c + '18' : '#fff', color: queueReviewStatus === v ? c : '#6B6B6B', fontSize: '13px', fontWeight: 600, cursor: 'pointer', transition: 'background-color 150ms ease, border-color 150ms ease, color 150ms ease' }}>{l}
                  </button>
                ))}
              </div>
            </div>
            <div style={{ flex: 1, overflowY: 'auto' }}>
              {paginatedQueue.map(item => {
                const sel = item.id === selectedChangeId;
                const cc = item.change_type === 'added' ? '#1D5FBF' : item.change_type === 'removed' ? '#C4242A' : '#0A0A0A';
                const rs = item.review_status === 'resolved' ? '●' : item.review_status === 'in_review' ? '◑' : '○';
                const rc = item.review_status === 'resolved' ? '#2E7D32' : item.review_status === 'in_review' ? '#0A0A0A' : '#C4242A';
                return (
                  <button key={item.id} type="button" className="queue-q-btn"
                    aria-label={item.summary}
                    onClick={() => updateQueueParams({ change: String(item.id) })}
                    style={{ width: '100%', display: 'flex', border: 'none', padding: 0, cursor: 'pointer', background: sel ? '#EEEEEE' : 'transparent', textAlign: 'left', borderBottom: '1px solid #F0F0F0', transition: 'background 120ms' }}>
                    <div style={{ width: '3px', flexShrink: 0, background: cc, opacity: sel ? 1 : 0.2, borderRadius: '0 2px 2px 0' }} />
                    <div style={{ flex: 1, minWidth: 0, padding: '9px 13px' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '2px' }}>
                        <span style={{ fontSize: '13px', fontWeight: 600, color: '#0A0A0A', lineHeight: 1.35, flex: 1, minWidth: 0 }}>{item.section_title || item.surface_key}</span>
                        <span style={{ fontSize: '13px', color: rc, flexShrink: 0, marginLeft: '4px' }}>{rs}</span>
                      </div>
                      <p style={{ fontSize: '13px', color: '#6B6B6B', overflow: 'hidden', display: '-webkit-box', WebkitLineClamp: 1, WebkitBoxOrient: 'vertical' }}>{item.summary || item.change_type}</p>
                    </div>
                  </button>
                );
              })}
              {filteredQueue.length > REVIEW_QUEUE_PAGE_SIZE && (
                <>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '4px 16px', borderBottom: '1px solid #E6E6E6' }}>
                    <span style={{ fontSize: '13px', color: '#6B6B6B' }}>Page {currentPage} of {totalPages}</span>
                  </div>
                  <div style={{ display: 'flex', gap: '5px', padding: '8px 12px', borderTop: '1px solid #E6E6E6' }}>
                    {[['\u2039', 'Previous page', currentPage <= 1, () => updateQueueParams({ page: currentPage - 1 })],
                    ['\u203a', 'Next page', currentPage >= totalPages, () => updateQueueParams({ page: currentPage + 1 })]].map(([l, label, d, fn]) => (
                      <button key={l} type="button" aria-label={label} disabled={!!d} onClick={fn}
                        style={{ flex: 1, padding: '3px', borderRadius: '5px', border: '1px solid #E6E6E6', background: '#fff', color: '#3D3D3D', fontSize: '14px', fontWeight: 600, cursor: d ? 'not-allowed' : 'pointer', opacity: d ? 0.4 : 1 }}>{l}</button>
                    ))}
                  </div>
                </>
              )}
            </div>
          </section>
        )}

        {/* ── FULL-SCREEN DIFF: OLD | NEW ──────────────────────── */}
        {changeItem ? (
          <div key={changeItem.id} className="rw-fade-up ws-pane ws-pane-main ws-split" style={{ flex: 1, display: 'flex', overflow: 'hidden', minWidth: 0 }}>

            {/* OLD half */}
            <div className="jv-half" style={{ borderRight: '2px solid #E6E6E6' }}>
              <div style={{ flexShrink: 0, height: '36px', display: 'flex', alignItems: 'center', padding: '0 24px', background: '#FFFFFF', borderBottom: '1px solid #E6E6E6', gap: '8px' }}>
                <span style={{ display: 'inline-block', width: '8px', height: '8px', borderRadius: '50%', background: '#C4242A', flexShrink: 0 }} />
                <span style={{ fontSize: '13px', fontWeight: 600, color: '#0A0A0A' }}>Original</span>
                <span title={compareRun?.source_version?.version_label ?? 'v1'} style={{ fontSize: '13px', color: '#6B6B6B', marginLeft: '4px', maxWidth: '120px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', display: 'inline-block', verticalAlign: 'middle' }}>{compareRun?.source_version?.version_label ?? 'v1'}</span>
              </div>
              <div className="jv-half-body">
                {diffParts.length === 0
                  ? <span style={{ color: '#6B6B6B', fontStyle: 'italic' }}>No content</span>
                  : oldTokens.map((part, i) => (
                    part.removed
                      ? <mark key={i} style={{ background: '#FFEDEA', color: '#C4242A', textDecoration: 'line-through', textDecorationThickness: '1px', borderRadius: '2px', padding: '0 1px' }}>{part.value}</mark>
                      : <span key={i}>{part.value}</span>
                  ))
                }
              </div>
            </div>

            {/* NEW half */}
            <div className="jv-half">
              <div style={{ flexShrink: 0, height: '36px', display: 'flex', alignItems: 'center', padding: '0 24px', background: '#FFFFFF', borderBottom: '1px solid #E6E6E6', gap: '8px' }}>
                <span style={{ display: 'inline-block', width: '8px', height: '8px', borderRadius: '50%', background: '#1D5FBF', flexShrink: 0 }} />
                <span style={{ fontSize: '13px', fontWeight: 600, color: '#0A0A0A' }}>Revised</span>
                <span title={compareRun?.target_version?.version_label ?? 'v2'} style={{ fontSize: '13px', color: '#6B6B6B', marginLeft: '4px', maxWidth: '120px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', display: 'inline-block', verticalAlign: 'middle' }}>{compareRun?.target_version?.version_label ?? 'v2'}</span>
                {changeItem.ai_review_draft && (() => {
                  const risk = (changeItem.ai_review_draft.risk_level || '').toLowerCase();
                  const cfg = { high: ['#FFEDEA', '#C4242A'], medium: ['#EEEEEE', '#3D3D3D'], low: ['#DCFAE5', '#2E7D32'] };
                  const [bg, col] = cfg[risk] || cfg.medium;
                  return risk ? <span style={{ marginLeft: 'auto', fontSize: '13px', fontWeight: 600, padding: '1px 7px', borderRadius: '4px', background: bg, color: col, }}>{risk} risk</span> : null;
                })()}
              </div>
              <div className="jv-half-body" style={{ background: changeItem.change_type === 'added' ? '#FFFFFF' : changeItem.change_type === 'removed' ? '#F8F8F8' : '#FFFFFF' }}>
                {diffParts.length === 0
                  ? <span style={{ color: '#6B6B6B', fontStyle: 'italic' }}>No content</span>
                  : newTokens.map((part, i) => (
                    part.added
                      ? <mark key={i} style={{ background: '#EAF1FB', color: '#1D5FBF', textDecoration: 'underline', textDecorationThickness: '1px', textUnderlineOffset: '3px', borderRadius: '2px', padding: '0 1px' }}>{part.value}</mark>
                      : <span key={i}>{part.value}</span>
                  ))
                }
              </div>
            </div>

            {/* AI sticky sidebar (only when AI draft exists) */}
            {changeItem.ai_review_draft?.explanation && (
              <section className="ws-pane" style={{ width: '260px', flexShrink: 0, borderLeft: '1px solid #E6E6E6', background: '#F8F8F8', display: 'flex', flexDirection: 'column', overflowY: 'auto' }}>
                <div style={{ padding: '10px 14px', borderBottom: '1px solid #E6E6E6' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '6px', marginBottom: '6px' }}>
                    <div style={{ width: '18px', height: '18px', borderRadius: '5px', background: '#EEEEEE', border: '1px solid #E6E6E6', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                      <Sparkles size={11} style={{ color: '#3D3D3D' }} />
                    </div>
                    <h3 style={{ fontSize: '13px', fontWeight: 600, color: '#6B6B6B', margin: 0 }}>AI Insight</h3>
                  </div>
                  <p style={{ fontSize: '13px', color: '#3D3D3D', lineHeight: 1.65 }}>{changeItem.ai_review_draft.explanation}</p>
                  {aiConfidenceLabel && (
                    <span style={{ marginTop: '6px', display: 'inline-block', fontSize: '13px', fontWeight: 600, padding: '1px 7px', borderRadius: '4px', background: '#F8F8F8', color: '#6B6B6B', border: '1px solid #E6E6E6' }}>
                      {aiConfidenceLabel} confidence
                    </span>
                  )}
                  {changeItem.ai_review_draft.provider_used && (
                    <span style={{ marginTop: '4px', display: 'inline-block', marginLeft: '4px', fontSize: '13px', fontWeight: 600, padding: '1px 7px', borderRadius: '4px', background: '#EEEEEE', color: '#3D3D3D', border: '1px solid #B7E4C7' }}>
                      AI draft ({changeItem.ai_review_draft.provider_used})
                    </span>
                  )}
                  {changeItem.ai_review_draft.fallback_used && (
                    <span style={{ marginTop: '4px', display: 'inline-block', marginLeft: '4px', fontSize: '13px', fontWeight: 600, padding: '1px 7px', borderRadius: '4px', background: '#FFEDEA', color: '#C4242A', border: '1px solid #F3C4C1' }}>
                      Fallback used
                    </span>
                  )}
                  {changeItem.ai_review_draft.error_message && (
                    <p style={{ marginTop: '6px', fontSize: '13px', color: '#C4242A', lineHeight: 1.5 }}>
                      AI error: {changeItem.ai_review_draft.error_message}
                    </p>
                  )}
                  {/* Action: Apply AI explanation as review summary */}
                  {canReview && (
                    <button type="button"
                      onClick={() => { setReviewSummary(changeItem.ai_review_draft.explanation); setReviewMessage('AI insight applied as review note.'); }}
                      style={{ marginTop: '8px', width: '100%', padding: '5px 0', borderRadius: '6px', border: '1px solid #E6E6E6', background: '#EEEEEE', color: '#3D3D3D', fontSize: '13px', fontWeight: 600, cursor: 'pointer', transition: 'background-color 150ms ease, border-color 150ms ease, color 150ms ease' }}
                      onMouseEnter={e => e.currentTarget.style.background = '#EEEEEE'}
                      onMouseLeave={e => e.currentTarget.style.background = '#EEEEEE'}>
                      Apply as review note
                    </button>
                  )}
                </div>
                {changeItem.ai_review_draft.draft_comment && (
                  <div style={{ padding: '10px 14px', borderBottom: '1px solid #E6E6E6' }}>
                    <p style={{ fontSize: '13px', fontWeight: 600, color: '#0A0A0A', marginBottom: '5px' }}>Suggested redline</p>
                    <p style={{ fontSize: '13px', color: '#3D3D3D', fontFamily: 'inherit', lineHeight: 1.7 }}>{changeItem.ai_review_draft.draft_comment}</p>
                    {/* Action: Post AI draft as comment */}
                    {canReview && (
                      <button type="button"
                        onClick={() => { setCommentDraft(changeItem.ai_review_draft.draft_comment); setCommentsOpen(true); }}
                        style={{ marginTop: '6px', width: '100%', padding: '5px 0', borderRadius: '6px', border: '1px solid #D4D4D4', background: '#FFFFFF', color: '#0A0A0A', fontSize: '13px', fontWeight: 600, cursor: 'pointer', transition: 'background-color 150ms ease, border-color 150ms ease, color 150ms ease' }}
                        onMouseEnter={e => e.currentTarget.style.background = '#F3F3F3'}
                        onMouseLeave={e => e.currentTarget.style.background = '#FFFFFF'}>
                        Use as comment draft
                      </button>
                    )}
                  </div>
                )}
                {changeItem.ai_review_draft.suggested_checks && (
                  <div style={{ padding: '10px 14px' }}>
                    <p style={{ fontSize: '13px', fontWeight: 600, color: '#6B6B6B', marginBottom: '5px' }}>Checklist</p>
                    <p style={{ fontSize: '13px', color: '#3D3D3D', lineHeight: 1.65 }}>{changeItem.ai_review_draft.suggested_checks}</p>
                  </div>
                )}
              </section>
            )}
          </div>
        ) : (
          /* Empty state */
          <div style={{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: '12px' }}>
            <div style={{ width: '64px', height: '64px', borderRadius: '16px', background: '#F8F8F8', border: '1px solid #E6E6E6', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
              <FileDiff size={28} style={{ color: '#6B6B6B' }} />
            </div>
            <p style={{ fontSize: '16px', fontWeight: 600, color: '#0A0A0A' }}>Open the queue to start reviewing</p>
            <p style={{ fontSize: '14px', color: '#6B6B6B' }}>Click "Queue" above or use Prev / Next to navigate clause changes.</p>
            <button type="button" onClick={() => setQueueOpen(true)}
              style={{ marginTop: '4px', padding: '9px 24px', borderRadius: '8px', background: '#141414', color: '#FFFFFF', border: 'none', fontSize: '14px', fontWeight: 600, cursor: 'pointer', boxShadow: 'none' }}>
              Open Queue →
            </button>
          </div>
        )}
      </div>

      {/* ─── BOTTOM DECISION BAR ─────────────────────────────────── */}
      {selectedChangeReady && (
        <section role="region" aria-label="Human review command" className="ws-toolbar ws-decision" style={{ flexShrink: 0, height: '72px', borderTop: '2px solid #E6E6E6', background: '#fff', display: 'flex', alignItems: 'center', padding: '0 20px', gap: '14px', zIndex: 10, boxShadow: '0 -4px 20px rgba(0,0,0,0.06)' }}>

          {canReview ? (
            <>
              {/* Status quick chips */}
              <div style={{ display: 'flex', gap: '6px', flexShrink: 0 }}>
                <h3 style={{ fontSize: '13px', fontWeight: 600, color: '#6B6B6B', alignSelf: 'center', marginRight: '2px', margin: 0 }}>Verdict:</h3>
                {[['open', 'Open', CircleDashed, '#FFEDEA', '#FFEDEA', '#C4242A'],
                ['in_review', 'In Review', Clock, '#EEEEEE', '#EEEEEE', '#3D3D3D'],
                ['resolved', 'Resolved', CheckCircle2, '#DCFAE5', '#DCFAE5', '#2E7D32']
                ].map(([val, lbl, Icon, bg, bdr, col]) => {
                  const active = reviewStatus === val;
                  return (
                    <button key={val} type="button" className="jv-status-chip"
                      onClick={() => setReviewStatus(val)}
                      style={{ padding: '5px 12px', flexDirection: 'row', gap: '5px', borderColor: active ? bdr : '#F3F3F3', background: active ? bg : '#fff', color: active ? col : '#6B6B6B' }}>
                      <Icon size={12} /> {lbl}
                    </button>
                  );
                })}
              </div>

              {/* Separator */}
              <div style={{ width: '1px', height: '32px', background: '#F3F3F3', flexShrink: 0 }} />

              {/* Assignee */}
              <div style={{ display: 'flex', alignItems: 'center', gap: '6px', flexShrink: 0 }}>
                <label htmlFor="rw-assignee" style={{ fontSize: '13px', fontWeight: 600, color: '#6B6B6B', }}>Assignee</label>
                <select id="rw-assignee" aria-label="Assignee" value={assigneeUserId} onChange={e => setAssigneeUserId(e.target.value)}
                  style={{ padding: '5px 8px', borderRadius: '6px', border: '1px solid #E6E6E6', background: '#F8F8F8', color: '#0A0A0A', fontSize: '13px', outline: 'none', maxWidth: '140px' }}>
                  <option value="">No assignee</option>
                  {assigneeOptions.map(opt => <option key={opt.value} value={opt.value}>{opt.label}</option>)}
                </select>
              </div>

              {/* Notes inline */}
              <div style={{ flex: 1, display: 'flex', alignItems: 'center', gap: '6px', minWidth: 0 }}>
                <label htmlFor="rw-summary" style={{ fontSize: '13px', fontWeight: 600, color: '#6B6B6B', flexShrink: 0 }}>Review summary</label>
                <input id="rw-summary" type="text" aria-label="Review summary" value={reviewSummary} onChange={e => setReviewSummary(e.target.value)}
                  placeholder="Add a brief note…"
                  onFocus={e => e.target.style.borderColor = '#0A0A0A'}
                  onBlur={e => e.target.style.borderColor = '#E6E6E6'}
                  style={{ flex: 1, padding: '5px 10px', borderRadius: '6px', border: '1px solid #E6E6E6', background: '#F8F8F8', color: '#0A0A0A', fontSize: '13px', outline: 'none', minWidth: 0 }} />
              </div>

              {/* Separator */}
              <div style={{ width: '1px', height: '32px', background: '#F3F3F3', flexShrink: 0 }} />
            </>
          ) : (
            <div style={{ flex: 1, display: 'flex', alignItems: 'center', gap: '10px', minWidth: 0 }}>
              <span style={{ fontSize: '13px', fontWeight: 600, color: '#6B6B6B', }}>Status:</span>
              <span style={{ fontSize: '13px', fontWeight: 600, color: '#0A0A0A' }}>{formatReviewStatus(reviewStatus)}</span>
              {changeItem?.assignee_display_name && (
                <span style={{ fontSize: '13px', color: '#6B6B6B' }}>· Assignee: {changeItem.assignee_display_name}</span>
              )}
            </div>
          )}

          {/* Comments toggle */}
          <button type="button" aria-label="Toggle comments" onClick={() => setCommentsOpen(o => !o)}
            style={{ display: 'flex', alignItems: 'center', gap: '5px', padding: '6px 12px', borderRadius: '7px', border: '1px solid #E6E6E6', background: commentsOpen ? '#EEEEEE' : '#fff', color: commentsOpen ? '#0A0A0A' : '#3D3D3D', fontSize: '13px', fontWeight: 600, cursor: 'pointer', transition: 'background-color 150ms ease, border-color 150ms ease, color 150ms ease', flexShrink: 0 }}>
            <MessageSquare size={14} aria-hidden="true" /> {changeItem?.comments?.length ?? 0}
          </button>

          {/* AI Review */}
          {canReview && (
            <button type="button" disabled={isRegeneratingAiDraft || !selectedChangeReady} onClick={handleRegenerateAiDraft}
              onMouseEnter={e => { if (!e.currentTarget.disabled) { e.currentTarget.style.transform = 'translateY(-1px)'; e.currentTarget.style.boxShadow = 'none'; } }}
              onMouseLeave={e => { e.currentTarget.style.transform = ''; e.currentTarget.style.boxShadow = 'none'; }}
              style={{ display: 'flex', alignItems: 'center', gap: '5px', padding: '6px 14px', borderRadius: '7px', background: '#F8F8F8', color: '#3D3D3D', border: '1px solid #E6E6E6', fontSize: '13px', fontWeight: 600, cursor: isRegeneratingAiDraft || !selectedChangeReady ? 'not-allowed' : 'pointer', opacity: isRegeneratingAiDraft || !selectedChangeReady ? 0.5 : 1, transition: 'background-color 150ms ease, border-color 150ms ease, color 150ms ease', flexShrink: 0 }}>
              {isRegeneratingAiDraft
                ? <><div style={{ width: '11px', height: '11px', borderRadius: '50%', border: '2px solid rgba(71,77,87,0.3)', borderTopColor: '#D4D4D4', animation: 'rwSpin 0.8s linear infinite' }} /> Generating…</>
                : <><Sparkles size={13} /> {changeItem?.ai_review_draft ? 'Refresh AI' : 'AI Review'}</>}
            </button>
          )}

          {/* Save */}
          {canReview && (
            <button type="button" disabled={isSavingReview || !selectedChangeReady} onClick={handleSaveReview}
              onMouseEnter={e => { if (!e.currentTarget.disabled) { e.currentTarget.style.transform = 'translateY(-1px)'; e.currentTarget.style.boxShadow = 'none'; } }}
              onMouseLeave={e => { e.currentTarget.style.transform = ''; e.currentTarget.style.boxShadow = 'none'; }}
              style={{ display: 'flex', alignItems: 'center', gap: '5px', padding: '7px 20px', borderRadius: '8px', background: '#141414', color: '#FFFFFF', border: 'none', fontSize: '14px', fontWeight: 600, cursor: isSavingReview || !selectedChangeReady ? 'not-allowed' : 'pointer', opacity: isSavingReview || !selectedChangeReady ? 0.6 : 1, boxShadow: 'none', transition: 'background-color 150ms ease, border-color 150ms ease, color 150ms ease', flexShrink: 0 }}>
              {isSavingReview
                ? <><div style={{ width: '12px', height: '12px', borderRadius: '50%', border: '2px solid rgba(30,32,38,0.2)', borderTopColor: '#0A0A0A', animation: 'rwSpin 0.8s linear infinite' }} /> Saving…</>
                : <><Save size={14} /> Save</>}
            </button>
          )}
        </section>
      )}

      {/* ─── COMMENTS SLIDE-UP DRAWER ───────────────────────────── */}
      {commentsOpen && selectedChangeReady && (
        <div className="rw-fade-up" style={{ position: 'absolute', bottom: selectedChangeReady ? '72px' : '0', right: 0, width: '340px', maxHeight: '420px', background: '#fff', borderLeft: '1px solid #E6E6E6', borderTop: '1px solid #E6E6E6', borderRadius: '12px 0 0 0', display: 'flex', flexDirection: 'column', zIndex: 20, boxShadow: '-4px -4px 20px rgba(0,0,0,0.08)' }}>
          {/* Drawer header */}
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '10px 14px', borderBottom: '1px solid #E6E6E6' }}>
            <span style={{ fontSize: '13px', fontWeight: 600, color: '#6B6B6B', }}>Comments {changeItem.comments?.length > 0 ? `(${changeItem.comments.length})` : ''}</span>
            <button type="button" aria-label="Close comments" onClick={() => setCommentsOpen(false)}
              style={{ padding: '2px 8px', borderRadius: '5px', border: '1px solid #E6E6E6', background: '#fff', color: '#6B6B6B', fontSize: '13px', cursor: 'pointer' }}>Close</button>
          </div>
          {/* Comment list */}
          <div style={{ flex: 1, overflowY: 'auto', padding: '10px 14px', display: 'flex', flexDirection: 'column', gap: '8px' }}>
            {changeItem.comments?.length ? changeItem.comments.map(comment => {
              const name = comment.author_display_name || `User ${comment.author_user_id}`;
              const initials = name.split(' ').map(n => n[0]).join('').toUpperCase().slice(0, 2);
              return (
                <div key={comment.id} style={{ display: 'flex', gap: '7px' }}>
                  <div style={{ flexShrink: 0, width: '26px', height: '26px', borderRadius: '50%', background: '#EEEEEE', border: '1px solid #E6E6E6', display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: '13px', fontWeight: 600, color: '#3D3D3D' }}>{initials}</div>
                  <div style={{ flex: 1, padding: '7px 9px', borderRadius: '7px', background: '#F8F8F8', border: '1px solid #E6E6E6' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '3px' }}>
                      <span style={{ fontSize: '13px', fontWeight: 600, color: '#0A0A0A' }}>{name}</span>
                      <span style={{ fontSize: '13px', color: '#6B6B6B' }}>{formatDateTime(comment.created_at)}</span>
                    </div>
                    <p style={{ fontSize: '13px', color: '#3D3D3D', lineHeight: 1.5 }}>{comment.content}</p>
                  </div>
                </div>
              );
            }) : (
              <p style={{ fontSize: '13px', color: '#6B6B6B', textAlign: 'center', padding: '16px' }}>No comments yet.</p>
            )}
          </div>
          {/* Add comment */}
          {canReview && (
            <div style={{ borderTop: '1px solid #E6E6E6', padding: '10px 14px', display: 'flex', gap: '6px' }}>
              <input type="text" aria-label="Add comment" value={commentDraft} onChange={e => setCommentDraft(e.target.value)}
                placeholder="Write a comment…"
                onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); handleAddComment(); } }}
                style={{ flex: 1, padding: '6px 10px', borderRadius: '6px', border: '1px solid #E6E6E6', background: '#F8F8F8', color: '#0A0A0A', fontSize: '13px', outline: 'none' }}
                onFocus={e => e.target.style.borderColor = '#0A0A0A'}
                onBlur={e => e.target.style.borderColor = '#E6E6E6'} />
              <button type="button" disabled={isSubmittingComment || !selectedChangeReady} onClick={handleAddComment}
                style={{ padding: '6px 12px', borderRadius: '6px', background: '#141414', color: '#FFFFFF', border: 'none', fontSize: '13px', fontWeight: 600, cursor: isSubmittingComment || !selectedChangeReady ? 'not-allowed' : 'pointer', opacity: isSubmittingComment || !selectedChangeReady ? 0.6 : 1 }}>
                {isSubmittingComment ? '…' : 'Post'}
              </button>
            </div>
          )}
          {commentMessage && <p style={{ fontSize: '13px', color: '#2E7D32', padding: '5px 14px' }}>{commentMessage}</p>}
        </div>
      )}

      {error && <Toast message={error} type="error" onClose={() => setError("")} />}
      {reviewMessage && <Toast message={reviewMessage} type="success" onClose={() => setReviewMessage("")} />}
      {commentMessage && <Toast message={commentMessage} type="success" onClose={() => setCommentMessage("")} />}
      {aiMessage && <Toast message={aiMessage} type="success" onClose={() => setAiMessage("")} />}
    </div>
  );
}

