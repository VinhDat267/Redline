import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Check,
  ChevronLeft,
  ChevronRight,
  Copy,
  Download,
  Eye,
  FileDiff,
  FileSearch,
  FileText,
  Flag,
  GitMerge,
  MessageSquare,
  RefreshCw,
  Search,
  Sparkles,
  X
} from "lucide-react";

import { useAuth } from "../auth/AuthContext";
import { InlineDiff } from "../components/InlineDiff";
import { Toast } from "../components/Toast";
import { useOptionalActiveProject } from "../context/ActiveProjectContext";
import { useProjectRole } from "../hooks/useProjectRole";
import {
  ApiError,
  createContractCompareRun,
  exportReviewReport,
  generateCompareRunAiDrafts,
  getAiBatchJob,
  getChangeItem,
  getCompareRun,
  listCompareRunChangeItems
} from "../lib/api";
import {
  buildChangeHeadline,
  buildCompareRunPath,
  buildStructuredDiffRows,
  describeAiBatchState,
  formatAiBatchJobStatus,
  formatConfidencePercent,
  formatQueueSurfaceBadge,
  formatReviewStatus,
  formatRiskLevelMeta,
  resolveSelectedChangeId,
  summarizeAiGeneration,
  summarizeReviewCounts
} from "../lib/compareWorkspace";
import { decodeId, encodeId } from "../lib/idCodec";
import { canEditProjectContent, canReviewProject } from "../lib/projectRoles";

const QUEUE_PAGE_SIZE = 4;

function parseJsonField(value) {
  if (!value) {
    return null;
  }
  if (typeof value === "object") {
    return value;
  }
  try {
    return JSON.parse(value);
  } catch {
    return null;
  }
}

function formatCompareStatus(status) {
  if (!status) {
    return "Pending";
  }
  const spaced = String(status).replace(/_/g, " ").trim();
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

function isActiveAiBatchJob(job) {
  const normalizedStatus = String(job?.status ?? "").toLowerCase();
  return normalizedStatus === "queued" || normalizedStatus === "running";
}

function buildAiBatchProgress(job) {
  if (!job) {
    return null;
  }
  return `${job.processed_count} / ${job.requested_count} processed`;
}

function buildAiBatchScopeNotice(job, totalChangeItems) {
  if (!job || !Number.isFinite(totalChangeItems)) {
    return null;
  }
  const requestedCount = Number(job.requested_count ?? 0);
  if (requestedCount <= 0 || totalChangeItems <= requestedCount) {
    return null;
  }
  return `AI review is limited to ${requestedCount} prioritized changes. Full compare contains ${totalChangeItems} changes.`;
}

function formatItemCount(count) {
  return `${count} item${count === 1 ? "" : "s"}`;
}

function normalizeQueueSearch(value) {
  return String(value ?? "").trim().toLowerCase();
}

function normalizeQueuePage(payload) {
  if (Array.isArray(payload)) {
    return {
      items: payload,
      total_count: payload.length,
      limit: payload.length,
      offset: 0,
      review_counts: summarizeReviewCounts(payload)
    };
  }
  const items = Array.isArray(payload?.items) ? payload.items : [];
  const totalCount = Number(payload?.total_count);
  const limit = Number(payload?.limit);
  const offset = Number(payload?.offset);
  const reviewCounts = payload?.review_counts;
  return {
    items,
    total_count: Number.isFinite(totalCount) ? totalCount : items.length,
    limit: Number.isFinite(limit) ? limit : items.length,
    offset: Number.isFinite(offset) ? offset : 0,
    review_counts:
      reviewCounts && typeof reviewCounts === "object"
        ? {
            total: Number(reviewCounts.total ?? 0),
            open: Number(reviewCounts.open ?? 0),
            inReview: Number(reviewCounts.in_review ?? reviewCounts.inReview ?? 0),
            resolved: Number(reviewCounts.resolved ?? 0)
          }
        : summarizeReviewCounts(items)
  };
}

function parsePositiveInteger(value, fallback = 1) {
  const parsedValue = Number.parseInt(String(value ?? ""), 10);
  return Number.isInteger(parsedValue) && parsedValue > 0 ? parsedValue : fallback;
}

function clampPage(value, totalPages) {
  if (!Number.isInteger(value) || value < 1) {
    return 1;
  }
  return Math.min(value, Math.max(totalPages, 1));
}

function isEditableElement(element) {
  if (!element) {
    return false;
  }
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

function getReviewPillClass(status) {
  if (status === "resolved") {
    return "cw-pill-resolved";
  }
  if (status === "in_review") {
    return "cw-pill-in-review";
  }
  return "cw-pill-open";
}

function getChangePillClass(changeType) {
  if (changeType === "added") {
    return "cw-pill-added";
  }
  if (changeType === "removed") {
    return "cw-pill-removed";
  }
  return "cw-pill-modified";
}

function getDeltaGlyph(changeType) {
  if (changeType === "added") {
    return { symbol: "+", cls: "cw-delta-glyph-added" };
  }
  if (changeType === "removed") {
    return { symbol: "−", cls: "cw-delta-glyph-removed" };
  }
  return { symbol: "~", cls: "cw-delta-glyph-modified" };
}

export function CompareScreenPage() {
  const { logout, token } = useAuth();
  const { setActiveProject } = useOptionalActiveProject();
  const navigate = useNavigate();
  const { compareRunId: rawCompareRunId } = useParams();
  const compareRunId = decodeId(rawCompareRunId);
  const [searchParams, setSearchParams] = useSearchParams();
  const [compareRun, setCompareRun] = useState(null);
  const [queue, setQueue] = useState([]);
  const [queueMeta, setQueueMeta] = useState({
    scopeKey: null,
    total_count: null,
    limit: QUEUE_PAGE_SIZE,
    offset: 0,
    review_counts: summarizeReviewCounts([])
  });
  const [selectedChange, setSelectedChange] = useState(null);
  const [aiBatchJob, setAiBatchJob] = useState(null);
  const [isWorkspaceLoading, setIsWorkspaceLoading] = useState(true);
  const [isDetailLoading, setIsDetailLoading] = useState(false);
  const [isRecomparing, setIsRecomparing] = useState(false);
  const [isExporting, setIsExporting] = useState(false);
  const [copiedChangeId, setCopiedChangeId] = useState(null);
  const [error, setError] = useState("");
  const [aiMessage, setAiMessage] = useState("");

  const queueSearch = searchParams.get("search") ?? "";
  const changeTypeFilter = searchParams.get("changeType") ?? "all";
  const reviewStatusFilter = searchParams.get("reviewStatus") ?? "all";
  const aiStatusFilter = searchParams.get("aiStatus") ?? "all";
  const normalizedSearch = normalizeQueueSearch(queueSearch);
  const queueScopeKey = `${compareRunId ?? "invalid"}|${normalizedSearch}|${changeTypeFilter}|${reviewStatusFilter}|${aiStatusFilter}`;
  const filteredQueue = queue;
  const isQueueMetaForCurrentScope = queueMeta.scopeKey === queueScopeKey;
  const hasLoadedQueueMeta =
    isQueueMetaForCurrentScope &&
    queueMeta.total_count !== null &&
    Number.isFinite(Number(queueMeta.total_count));
  const queueTotalCount = hasLoadedQueueMeta
    ? Number(queueMeta.total_count)
    : filteredQueue.length;
  const requestedPage = parsePositiveInteger(searchParams.get("page"), 1);
  const totalPages = Math.max(1, Math.ceil(queueTotalCount / QUEUE_PAGE_SIZE));
  const currentPage = hasLoadedQueueMeta ? clampPage(requestedPage, totalPages) : requestedPage;
  const pageStartIndex = (currentPage - 1) * QUEUE_PAGE_SIZE;
  const hasValidCompareRunId = Number.isInteger(compareRunId) && compareRunId > 0;
  const requestedChangeRaw = searchParams.get("change");
  const requestedChangeNumber = requestedChangeRaw ? decodeId(requestedChangeRaw) : null;
  const requestedChangeNumberRef = useRef(requestedChangeNumber);
  requestedChangeNumberRef.current = requestedChangeNumber;
  const setSearchParamsRef = useRef(setSearchParams);
  setSearchParamsRef.current = setSearchParams;
  const resolvedChangePageRef = useRef(null);
  const lastCompareRunIdRef = useRef(compareRunId);
  const lastQueueScopeKeyRef = useRef(queueScopeKey);
  const copyTimerRef = useRef(null);

  const selectedChangeId = !hasValidCompareRunId
    ? null
    : Number.isInteger(requestedChangeNumber) && requestedChangeNumber > 0
      ? requestedChangeNumber
      : resolveSelectedChangeId(compareRun, filteredQueue, requestedChangeNumber);
  const reviewCounts = isQueueMetaForCurrentScope
    ? (queueMeta.review_counts ?? summarizeReviewCounts(queue))
    : summarizeReviewCounts([]);
  const aiGenerationSummary = summarizeAiGeneration(queue);
  const displayedAiBatchJob =
    aiBatchJob ?? compareRun?.active_ai_batch_job ?? compareRun?.ai_batch_summary ?? null;
  const isGeneratingAiDrafts = isActiveAiBatchJob(displayedAiBatchJob);
  const aiBatchState = displayedAiBatchJob
    ? formatAiBatchJobStatus(displayedAiBatchJob.status)
    : describeAiBatchState(queue, { isGenerating: false });
  const aiBatchProgress = buildAiBatchProgress(displayedAiBatchJob);
  const aiBatchScopeNotice = buildAiBatchScopeNotice(displayedAiBatchJob, queueTotalCount);
  const selectedQueueIndex = filteredQueue.findIndex((item) => item.id === selectedChangeId);
  const paginatedQueue = filteredQueue;

  useEffect(() => {
    return () => {
      if (copyTimerRef.current) {
        window.clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  useEffect(() => {
    let isCurrent = true;
    async function loadCompareWorkspace() {
      const didRunChange = lastCompareRunIdRef.current !== compareRunId;
      const didScopeChange = lastQueueScopeKeyRef.current !== queueScopeKey;
      lastCompareRunIdRef.current = compareRunId;
      lastQueueScopeKeyRef.current = queueScopeKey;

      setIsWorkspaceLoading(true);
      setError("");
      setAiMessage("");
      if (!hasValidCompareRunId) {
        setCompareRun(null);
        setQueue([]);
        setQueueMeta({
          scopeKey: queueScopeKey,
          total_count: null,
          limit: QUEUE_PAGE_SIZE,
          offset: 0,
          review_counts: summarizeReviewCounts([])
        });
        setSelectedChange(null);
        setAiBatchJob(null);
        setIsWorkspaceLoading(false);
        setError("Invalid comparison run ID format.");
        return;
      }
      if (didRunChange) {
        setCompareRun(null);
        setQueue([]);
        setSelectedChange(null);
        setAiBatchJob(null);
      }
      if (didScopeChange) {
        setQueueMeta({
          scopeKey: queueScopeKey,
          total_count: null,
          limit: QUEUE_PAGE_SIZE,
          offset: 0,
          review_counts: summarizeReviewCounts([])
        });
      }
      try {
        const targetChangeId = requestedChangeNumberRef.current;
        if (targetChangeId) {
          const lookupKey = `${compareRunId}|${targetChangeId}|${normalizedSearch}|${changeTypeFilter}|${reviewStatusFilter}|${aiStatusFilter}`;
          const alreadyResolved =
            resolvedChangePageRef.current?.key === lookupKey &&
            resolvedChangePageRef.current?.targetPage === requestedPage;
          if (!alreadyResolved) {
            const fullQueuePayload = await listCompareRunChangeItems(token, compareRunId, {
              search: normalizedSearch,
              changeType: changeTypeFilter,
              reviewStatus: reviewStatusFilter,
              aiStatus: aiStatusFilter
            });
            if (!isCurrent) {
              return;
            }
            const normalizedFull = Array.isArray(fullQueuePayload)
              ? fullQueuePayload
              : (fullQueuePayload?.items ?? []);
            const matchedIndex = normalizedFull.findIndex((item) => item.id === targetChangeId);
            if (matchedIndex !== -1) {
              const targetPage = Math.floor(matchedIndex / QUEUE_PAGE_SIZE) + 1;
              resolvedChangePageRef.current = { key: lookupKey, targetPage };
              if (targetPage !== requestedPage) {
                setSearchParamsRef.current(
                  (prev) => {
                    const next = new URLSearchParams(prev);
                    next.set("page", String(targetPage));
                    return next;
                  },
                  { replace: true }
                );
                return;
              }
            }
          }
        }

        const [compareRunPayload, queuePayload] = await Promise.all([
          getCompareRun(token, compareRunId),
          listCompareRunChangeItems(token, compareRunId, {
            limit: QUEUE_PAGE_SIZE,
            offset: pageStartIndex,
            search: normalizedSearch,
            changeType: changeTypeFilter,
            reviewStatus: reviewStatusFilter,
            aiStatus: aiStatusFilter
          })
        ]);
        if (!isCurrent) {
          return;
        }
        const normalizedQueuePage = normalizeQueuePage(queuePayload);
        setCompareRun(compareRunPayload);
        if (compareRunPayload?.document?.project_id) {
          setActiveProject({
            id: compareRunPayload.document.project_id,
            name: compareRunPayload.document.project_name
          });
        }
        setQueue(normalizedQueuePage.items);
        setQueueMeta({ ...normalizedQueuePage, scopeKey: queueScopeKey });
        setAiBatchJob(compareRunPayload.active_ai_batch_job ?? compareRunPayload.ai_batch_summary ?? null);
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
          setIsWorkspaceLoading(false);
        }
      }
    }
    void loadCompareWorkspace();
    return () => {
      isCurrent = false;
    };
  }, [
    aiStatusFilter,
    changeTypeFilter,
    compareRunId,
    hasValidCompareRunId,
    logout,
    normalizedSearch,
    pageStartIndex,
    queueScopeKey,
    reviewStatusFilter,
    setActiveProject,
    token,
    requestedPage
  ]);

  useEffect(() => {
    if (!hasValidCompareRunId || !displayedAiBatchJob || !isActiveAiBatchJob(displayedAiBatchJob)) {
      return undefined;
    }
    let isCurrent = true;
    let timeoutId;
    let lastProcessedCount = displayedAiBatchJob.processed_count ?? 0;
    async function pollAiBatchJob() {
      try {
        const jobPayload = await getAiBatchJob(token, displayedAiBatchJob.job_id);
        if (!isCurrent) {
          return;
        }
        const jobDone = !isActiveAiBatchJob(jobPayload);
        const currentProcessed = jobPayload.processed_count ?? 0;
        const progressChanged = currentProcessed !== lastProcessedCount;
        if (progressChanged || jobDone) {
          lastProcessedCount = currentProcessed;
          const [compareRunPayload, queuePayload] = await Promise.all([
            getCompareRun(token, compareRunId),
            listCompareRunChangeItems(token, compareRunId, {
              limit: QUEUE_PAGE_SIZE,
              offset: pageStartIndex,
              search: normalizedSearch,
              changeType: changeTypeFilter,
              reviewStatus: reviewStatusFilter,
              aiStatus: aiStatusFilter
            })
          ]);
          if (!isCurrent) {
            return;
          }
          const normalizedQueuePage = normalizeQueuePage(queuePayload);
          setCompareRun(compareRunPayload);
          setQueue(normalizedQueuePage.items);
          setQueueMeta({ ...normalizedQueuePage, scopeKey: queueScopeKey });
          setAiBatchJob(
            jobDone
              ? (compareRunPayload.active_ai_batch_job ?? compareRunPayload.ai_batch_summary ?? jobPayload)
              : jobPayload
          );
          if (selectedChangeId) {
            try {
              const changeItemPayload = await getChangeItem(token, selectedChangeId);
              if (!isCurrent) {
                return;
              }
              setSelectedChange(changeItemPayload);
            } catch (detailError) {
              if (detailError instanceof ApiError && detailError.status === 401) {
                logout();
                return;
              }
            }
          }
        } else {
          setAiBatchJob(jobPayload);
        }
        if (jobDone) {
          const normalizedStatus = String(jobPayload.status).toLowerCase();
          if (normalizedStatus === "completed") {
            setAiMessage("AI analysis complete.");
          } else if (normalizedStatus === "completed_with_failures") {
            setAiMessage("AI analysis complete (some items could not be analyzed).");
          } else if (normalizedStatus === "failed") {
            setAiMessage("AI analysis failed. Please try again.");
          }
          return;
        }
        timeoutId = window.setTimeout(() => {
          void pollAiBatchJob();
        }, 2000);
      } catch (pollError) {
        if (pollError instanceof ApiError && pollError.status === 401) {
          logout();
          return;
        }
        if (isCurrent) {
          setError(pollError.message);
        }
      }
    }
    timeoutId = window.setTimeout(() => {
      void pollAiBatchJob();
    }, 2000);
    return () => {
      isCurrent = false;
      if (timeoutId) {
        window.clearTimeout(timeoutId);
      }
    };
  }, [
    aiStatusFilter,
    changeTypeFilter,
    compareRunId,
    displayedAiBatchJob?.job_id,
    logout,
    normalizedSearch,
    pageStartIndex,
    queueScopeKey,
    reviewStatusFilter,
    selectedChangeId,
    token
  ]);

  useEffect(() => {
    let isCurrent = true;
    async function loadSelectedChange() {
      if (!hasValidCompareRunId || !selectedChangeId) {
        setSelectedChange(null);
        return;
      }
      setIsDetailLoading(true);
      try {
        const payload = await getChangeItem(token, selectedChangeId);
        if (!isCurrent) {
          return;
        }
        setSelectedChange(payload);
      } catch (loadError) {
        if (loadError instanceof ApiError && loadError.status === 401) {
          logout();
          return;
        }
        if (isCurrent) {
          setError(loadError.message);
          setSelectedChange(null);
        }
      } finally {
        if (isCurrent) {
          setIsDetailLoading(false);
        }
      }
    }
    void loadSelectedChange();
    return () => {
      isCurrent = false;
    };
  }, [hasValidCompareRunId, logout, selectedChangeId, token]);

  async function handleGenerateAiDrafts() {
    if (!compareRun) {
      return;
    }
    setError("");
    setAiMessage("");
    try {
      const jobPayload = await generateCompareRunAiDrafts(token, compareRun.id, { force_regenerate: false });
      setAiBatchJob(jobPayload);
    } catch (generationError) {
      if (generationError instanceof ApiError && generationError.status === 401) {
        logout();
        return;
      }
      setError(generationError.message);
    }
  }

  async function handleRerunCompare() {
    if (!compareRun) {
      return;
    }
    setIsRecomparing(true);
    setError("");
    setAiMessage("");
    try {
      const sourceId = compareRun.source_version?.id ?? compareRun.source_draft?.id;
      const targetId = compareRun.target_version?.id ?? compareRun.target_draft?.id;
      const docId = compareRun.document?.id ?? compareRun.contract?.id;
      if (!sourceId || !targetId || !docId) {
        throw new Error("Missing draft version metadata to re-run comparison.");
      }
      const newRun = await createContractCompareRun(token, docId, {
        source_version_id: sourceId,
        target_version_id: targetId
      });
      setAiMessage("Re-running comparison workspace succeeded! Redirecting...");
      navigate(`/compare-runs/${encodeId(newRun.id)}`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        logout();
        return;
      }
      setError(err.message);
    } finally {
      setIsRecomparing(false);
    }
  }

  async function handleExportReport() {
    setIsExporting(true);
    setError("");
    try {
      await exportReviewReport(token, compareRunId);
      setAiMessage("Review report downloaded.");
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        logout();
        return;
      }
      setError(err.message);
    } finally {
      setIsExporting(false);
    }
  }

  async function handleCopyRedline(text) {
    if (!text) {
      return;
    }
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(text);
        setCopiedChangeId(selectedChangeId);
        if (copyTimerRef.current) {
          window.clearTimeout(copyTimerRef.current);
        }
        copyTimerRef.current = window.setTimeout(() => {
          setCopiedChangeId(null);
        }, 1800);
      }
    } catch {
      setError("Could not copy redline text to clipboard.");
    }
  }

  function updateQueueParams(updates) {
    const nextParams = new URLSearchParams(searchParams);
    const queueViewKeys = new Set(["search", "changeType", "reviewStatus", "aiStatus", "page"]);
    const shouldResetSelection = Object.keys(updates).some((key) => queueViewKeys.has(key));
    Object.entries(updates).forEach(([key, value]) => {
      if (value === null || value === undefined || value === "" || value === "all") {
        nextParams.delete(key);
        return;
      }
      nextParams.set(key, key === "change" ? encodeId(value) : String(value));
    });
    if (shouldResetSelection && !Object.prototype.hasOwnProperty.call(updates, "change")) {
      nextParams.delete("change");
    }
    setSearchParams(nextParams);
  }

  function stepClause(delta) {
    const nextIndex = selectedQueueIndex + delta;
    if (nextIndex >= 0 && nextIndex < filteredQueue.length) {
      setSearchParams((prev) => {
        const nextParams = new URLSearchParams(prev);
        nextParams.set("change", encodeId(filteredQueue[nextIndex].id));
        return nextParams;
      });
    }
  }

  // Keyboard J/K navigation
  useEffect(() => {
    function onKey(e) {
      if (e.ctrlKey || e.metaKey || e.altKey) {
        return;
      }
      if (isEditableElement(e.target) || isEditableElement(document.activeElement)) {
        return;
      }
      const idx = filteredQueue.findIndex((item) => item.id === selectedChangeId);
      if ((e.key === "j" || e.key === "J") && idx < filteredQueue.length - 1) {
        setSearchParams((prev) => {
          const nextParams = new URLSearchParams(prev);
          nextParams.set("change", encodeId(filteredQueue[idx + 1].id));
          return nextParams;
        });
      }
      if ((e.key === "k" || e.key === "K") && idx > 0) {
        setSearchParams((prev) => {
          const nextParams = new URLSearchParams(prev);
          nextParams.set("change", encodeId(filteredQueue[idx - 1].id));
          return nextParams;
        });
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [filteredQueue, selectedChangeId, setSearchParams]);

  const projectRole = useProjectRole(compareRun?.document?.project_id);
  const canEditContent = !projectRole || canEditProjectContent(projectRole);
  const canReview = !projectRole || canReviewProject(projectRole);
  const compareWarnings = Array.isArray(compareRun?.warnings) ? compareRun.warnings : [];
  const compareStatusLabel = formatCompareStatus(compareRun?.compare_status);
  const changeContext = parseJsonField(selectedChange?.change_context_json);
  const structuredDiff = parseJsonField(selectedChange?.structured_diff_json);
  const structuredDiffRows = buildStructuredDiffRows(structuredDiff);

  const reviewPath = buildCompareRunPath(compareRunId, "/review", selectedChangeId);
  const impactPath = buildCompareRunPath(compareRunId, "/impact", selectedChangeId);
  const summaryPath = buildCompareRunPath(compareRunId, "/summary", selectedChangeId);

  const contractDocId = compareRun?.document?.id ?? compareRun?.contract?.id ?? null;
  const contractDetailHref = hasValidCompareRunId && contractDocId ? `/contracts/${encodeId(contractDocId)}` : null;
  const targetVersionId = compareRun?.target_version?.id ?? null;
  const parserHref =
    contractDetailHref && targetVersionId
      ? `${contractDetailHref}/parser?version=${encodeId(targetVersionId)}`
      : contractDetailHref
        ? `${contractDetailHref}/parser`
        : null;

  const currentChangeIndex =
    selectedQueueIndex >= 0 ? Number(queueMeta.offset ?? pageStartIndex) + selectedQueueIndex : -1;
  const hasActiveFilter = Boolean(
    normalizedSearch || changeTypeFilter !== "all" || reviewStatusFilter !== "all" || aiStatusFilter !== "all"
  );

  const reviewTotal = reviewCounts.total || 0;
  const resolvedPct = reviewTotal > 0 ? Math.round((reviewCounts.resolved / reviewTotal) * 100) : 0;

  const linkedRequirements = Array.isArray(selectedChange?.linked_requirements)
    ? selectedChange.linked_requirements
    : [];
  const impactedTests = Array.isArray(selectedChange?.impacted_tests)
    ? selectedChange.impacted_tests
    : [];
  const comments = Array.isArray(selectedChange?.comments) ? selectedChange.comments : [];
  const hasTraceabilityOrDiscussion = Boolean(
    selectedChange?.assignee_display_name ||
      linkedRequirements.length > 0 ||
      impactedTests.length > 0 ||
      comments.length > 0
  );

  const aiDraft = selectedChange?.ai_review_draft ?? null;
  const riskMeta = formatRiskLevelMeta(aiDraft?.risk_level);
  const aiConfidence = formatConfidencePercent(aiDraft?.confidence);
  const copiedRedline = copiedChangeId !== null && copiedChangeId === selectedChangeId;

  return (
    <>
      <div className="ws-root ws-panes cw-root">
        {/* Accessible page heading (mounted once initial compare run & queue load) */}
        {!isWorkspaceLoading ? <h1 className="sr-only">Compare Workspace</h1> : null}

        {/* ═══ LEFT RAIL: Contract Context, Review Progress & Paginated Queue ═══ */}
        <section className="ws-pane cw-left-rail">
          {/* Contract Header */}
          <div className="pw-rail-header">
            {contractDetailHref ? (
              <Link aria-label="Back to contract" className="pw-back-link" to={contractDetailHref}>
                <ArrowLeft aria-hidden="true" size={15} />
              </Link>
            ) : (
              <span className="pw-back-link" style={{ pointerEvents: "none" }}>
                <GitMerge aria-hidden="true" size={14} />
              </span>
            )}
            <span className="pw-doc-title" title={compareRun?.document?.title}>
              {compareRun?.document?.title || "Compare Run"}
            </span>
            {compareRun?.document?.document_type ? (
              <span className="pw-doc-type-chip">{compareRun.document.document_type}</span>
            ) : null}
          </div>

          {/* Compact Linear Review Progress */}
          <div className="cw-progress-block">
            <div className="cw-progress-head">
              <h2 className="cw-queue-heading">Change Queue</h2>
              <span className="cw-progress-ratio cw-num">
                {reviewCounts.resolved}/{reviewTotal} resolved ({resolvedPct}%)
              </span>
            </div>

            <div aria-hidden="true" className="cw-progress-track">
              {reviewTotal > 0 && reviewCounts.resolved > 0 ? (
                <div
                  style={{
                    width: `${(reviewCounts.resolved / reviewTotal) * 100}%`,
                    background: "var(--positive)"
                  }}
                />
              ) : null}
              {reviewTotal > 0 && reviewCounts.inReview > 0 ? (
                <div
                  style={{
                    width: `${(reviewCounts.inReview / reviewTotal) * 100}%`,
                    background: "var(--primary)"
                  }}
                />
              ) : null}
            </div>

            <div className="cw-progress-stats cw-num">
              <span className="cw-stat-item">
                <span aria-hidden="true" className="pw-status-dot" style={{ background: "var(--positive)", width: "6px", height: "6px" }} />
                <strong>{reviewCounts.resolved}</strong> resolved
              </span>
              <span className="cw-stat-item">
                <span aria-hidden="true" className="pw-status-dot" style={{ background: "var(--primary)", width: "6px", height: "6px" }} />
                <strong>{reviewCounts.inReview}</strong> in review
              </span>
              <span className="cw-stat-item">
                <strong>{reviewCounts.open}</strong> open
              </span>
            </div>
          </div>

          {/* Streamlined 3-Row Queue Filter Stack */}
          <div className="cw-filter-stack">
            <div className="cw-search-wrap">
              <Search aria-hidden="true" className="pw-search-icon" size={13} />
              <input
                aria-label="Search queue"
                className="cw-search-input"
                onChange={(event) => updateQueueParams({ search: event.target.value, page: null })}
                placeholder="Search changes…"
                type="search"
                value={queueSearch}
              />
              {queueSearch ? (
                <button
                  aria-label="Clear search"
                  className="pw-search-clear"
                  onClick={() => updateQueueParams({ search: "", page: null })}
                  type="button"
                >
                  <X aria-hidden="true" size={12} />
                </button>
              ) : null}
            </div>

            <div className="cw-delta-pills">
              {[
                { key: "added", symbol: "+", label: "Filter added changes", count: compareRun?.summary?.added },
                { key: "modified", symbol: "~", label: "Filter modified changes", count: compareRun?.summary?.modified },
                { key: "removed", symbol: "−", label: "Filter removed changes", count: compareRun?.summary?.removed }
              ].map(({ key, symbol, label, count }) => {
                const isActive = changeTypeFilter === key;
                return (
                  <button
                    aria-label={label}
                    aria-pressed={isActive}
                    className="cw-delta-pill cw-num"
                    data-tone={key}
                    key={key}
                    onClick={() => updateQueueParams({ changeType: isActive ? "all" : key, page: null })}
                    type="button"
                  >
                    <span>{symbol}</span>
                    {typeof count === "number" ? <span className="cw-delta-count">{count}</span> : null}
                  </button>
                );
              })}
            </div>

            <div className="cw-select-grid">
              {[
                {
                  key: "changeType",
                  aria: "Change type",
                  value: changeTypeFilter,
                  opts: [
                    ["all", "All Types"],
                    ["added", "Added"],
                    ["modified", "Modified"],
                    ["removed", "Removed"]
                  ]
                },
                {
                  key: "reviewStatus",
                  aria: "Review status",
                  value: reviewStatusFilter,
                  opts: [
                    ["all", "All Review"],
                    ["open", "Open"],
                    ["in_review", "In Review"],
                    ["resolved", "Resolved"]
                  ]
                },
                {
                  key: "aiStatus",
                  aria: "AI status",
                  value: aiStatusFilter,
                  opts: [
                    ["all", "All AI"],
                    ["not_requested", "No AI"],
                    ["pending", "Generating"],
                    ["generated", "AI Ready"],
                    ["failed", "Failed"]
                  ]
                }
              ].map(({ key, aria, value, opts }) => (
                <select
                  aria-label={aria}
                  className="cw-select"
                  key={key}
                  onChange={(event) => updateQueueParams({ [key]: event.target.value, page: null })}
                  value={value}
                >
                  {opts.map(([optValue, optLabel]) => (
                    <option key={optValue} value={optValue}>
                      {optLabel}
                    </option>
                  ))}
                </select>
              ))}
            </div>
          </div>

          {/* Active Filter Count */}
          {hasActiveFilter ? (
            <div className="cw-filter-meta cw-num">
              <span>{formatItemCount(queueTotalCount)}</span>
              <button
                className="pw-text-action"
                onClick={() =>
                  updateQueueParams({
                    search: "",
                    changeType: "all",
                    reviewStatus: "all",
                    aiStatus: "all",
                    page: null
                  })
                }
                type="button"
              >
                Reset
              </button>
            </div>
          ) : null}

          {/* Queue Items List */}
          <div className="cw-queue-list">
            {isWorkspaceLoading ? (
              <div className="flex items-center gap-2 px-4 py-5" style={{ fontSize: "12px", color: "var(--muted)" }}>
                <span className="pw-spinner" />
                <span>Loading changes…</span>
              </div>
            ) : paginatedQueue.length === 0 ? (
              <p style={{ padding: "24px 16px", margin: 0, fontSize: "13px", color: "var(--muted)", textAlign: "center" }}>
                No matching changes
              </p>
            ) : (
              paginatedQueue.map((item) => {
                const isSelected = item.id === selectedChangeId;
                const glyph = getDeltaGlyph(item.change_type);
                const surfaceBadge = formatQueueSurfaceBadge(item);

                return (
                  <button
                    aria-label={item.summary || `${item.change_type} change`}
                    className="cw-queue-item"
                    data-change={item.change_type || "modified"}
                    data-selected={isSelected ? "true" : "false"}
                    key={item.id}
                    onClick={() => updateQueueParams({ change: String(item.id) })}
                    type="button"
                  >
                    <div aria-hidden="true" className="cw-queue-rail-bar" />
                    <div className="cw-queue-inner">
                      <div className="cw-queue-top">
                        <span className="cw-queue-section" title={item.section_title || item.surface_key}>
                          {item.section_title || item.surface_key}
                        </span>
                        <span aria-hidden="true" className={`cw-delta-glyph ${glyph.cls}`}>
                          {glyph.symbol}
                        </span>
                      </div>
                      <p className="cw-queue-summary">
                        {item.summary || `${item.change_type} change`}
                      </p>
                      <div className="cw-queue-chips">
                        <span className={`cw-pill ${getReviewPillClass(item.review_status)}`}>
                          {formatReviewStatus(item.review_status)}
                        </span>
                        {item.ai_generation_status === "generated" ? (
                          <span className="cw-pill cw-pill-meta">AI ready</span>
                        ) : null}
                        {surfaceBadge ? (
                          <span className="cw-pill cw-pill-meta" style={{ fontFamily: "var(--font-app-mono)" }}>
                            {surfaceBadge}
                          </span>
                        ) : null}
                      </div>
                    </div>
                  </button>
                );
              })
            )}
          </div>

          {/* Queue Pagination Footer */}
          {queueTotalCount > QUEUE_PAGE_SIZE ? (
            <div className="cw-pager cw-num">
              <span>
                Page {currentPage} of {totalPages}
              </span>
              <div className="flex items-center gap-1.5">
                <button
                  aria-label="Previous page"
                  className="cw-pager-btn"
                  disabled={currentPage <= 1}
                  onClick={() => updateQueueParams({ page: currentPage - 1 })}
                  type="button"
                >
                  ‹
                </button>
                <button
                  aria-label="Next page"
                  className="cw-pager-btn"
                  disabled={currentPage >= totalPages}
                  onClick={() => updateQueueParams({ page: currentPage + 1 })}
                  type="button"
                >
                  ›
                </button>
              </div>
            </div>
          ) : null}
        </section>

        {/* ═══ CENTER WORKSPACE: Version Bar, Clause Header & Single-Border Diff ═══ */}
        <section aria-label="Clause delta" className="ws-pane ws-pane-main cw-center">
          {/* Primary Toolbar */}
          <div className="ws-toolbar cw-toolbar">
            <div className="ws-title cw-toolbar-left">
              <div className="cw-version-pair">
                <span className="cw-version-tag" title={compareRun?.source_version?.version_label}>
                  <span
                    aria-hidden="true"
                    className="pw-status-dot"
                    style={{ background: "var(--del)", width: "6px", height: "6px" }}
                  />
                  <span>{compareRun?.source_version?.version_label ?? "v1"}</span>
                </span>
                <ArrowRight aria-hidden="true" size={12} style={{ color: "var(--muted)", flexShrink: 0 }} />
                <span className="cw-version-tag" title={compareRun?.target_version?.version_label}>
                  <span
                    aria-hidden="true"
                    className="pw-status-dot"
                    style={{ background: "var(--ins)", width: "6px", height: "6px" }}
                  />
                  <span>{compareRun?.target_version?.version_label ?? "v2"}</span>
                </span>
              </div>

              {currentChangeIndex >= 0 && queueTotalCount > 0 ? (
                <div className="cw-stepper">
                  <button
                    aria-label="Previous clause change"
                    className="cw-step-btn"
                    disabled={selectedQueueIndex <= 0}
                    onClick={() => stepClause(-1)}
                    title="Previous clause (K)"
                    type="button"
                  >
                    <ChevronLeft aria-hidden="true" size={13} />
                  </button>
                  <span className="cw-step-count cw-num">
                    <strong>{currentChangeIndex + 1}</strong> / {queueTotalCount}
                  </span>
                  <button
                    aria-label="Next clause change"
                    className="cw-step-btn"
                    disabled={selectedQueueIndex < 0 || selectedQueueIndex >= filteredQueue.length - 1}
                    onClick={() => stepClause(1)}
                    title="Next clause (J)"
                    type="button"
                  >
                    <ChevronRight aria-hidden="true" size={13} />
                  </button>
                  <span className="pw-kbd-hint" style={{ marginLeft: "4px" }}>
                    <kbd className="pw-kbd">J</kbd>
                    <kbd className="pw-kbd">K</kbd>
                  </span>
                </div>
              ) : null}
            </div>

            <div className="ws-actions cw-toolbar-actions">
              <button
                className="pw-btn pw-btn-secondary pw-btn-sm"
                disabled={isExporting || !compareRun || queue.length === 0}
                onClick={handleExportReport}
                type="button"
              >
                {isExporting ? (
                  <>
                    <span className="pw-spinner" />
                    Exporting…
                  </>
                ) : (
                  <>
                    <Download aria-hidden="true" size={12} />
                    Export
                  </>
                )}
              </button>

              {canEditContent ? (
                <button
                  className="pw-btn pw-btn-secondary pw-btn-sm"
                  disabled={isRecomparing || !compareRun}
                  onClick={handleRerunCompare}
                  type="button"
                >
                  {isRecomparing ? (
                    <>
                      <span className="pw-spinner" />
                      Re-running…
                    </>
                  ) : (
                    <>
                      <RefreshCw aria-hidden="true" size={12} />
                      Re-run
                    </>
                  )}
                </button>
              ) : null}

              {canReview ? (
                <button
                  className="pw-btn pw-btn-primary pw-btn-sm"
                  disabled={isGeneratingAiDrafts || !compareRun || queue.length === 0}
                  onClick={handleGenerateAiDrafts}
                  type="button"
                >
                  {isGeneratingAiDrafts ? (
                    <>
                      <span className="pw-spinner pw-spinner-light" />
                      Generating…
                    </>
                  ) : (
                    <>
                      <Sparkles aria-hidden="true" size={12} />
                      Generate AI
                    </>
                  )}
                </button>
              ) : null}
            </div>
          </div>

          {/* Role Notice */}
          {!canEditContent ? (
            <p
              role="note"
              style={{
                flexShrink: 0,
                margin: 0,
                padding: "8px 20px",
                fontSize: "12px",
                color: "var(--text-2)",
                background: "var(--ground)",
                borderBottom: "1px solid var(--border)"
              }}
            >
              {!canReview ? (
                <>
                  You have <strong>{projectRole || "viewer"}</strong> access to this project. Viewers have
                  read-only access and cannot re-run comparisons or generate AI review drafts.
                </>
              ) : (
                <>
                  You have <strong>{projectRole}</strong> access to this project. Only editors, admins, and
                  owners can re-run comparisons.
                </>
              )}
            </p>
          ) : null}

          {/* Main Diff Reading Canvas */}
          <div className="cw-canvas-scroll">
            {isDetailLoading ? (
              <div className="flex items-center justify-center gap-2.5 py-16" style={{ color: "var(--muted)", fontSize: "13px" }}>
                <span className="pw-spinner" />
                <span>Loading diff…</span>
              </div>
            ) : selectedChange ? (
              <div className="cw-canvas-inner" key={selectedChange.id}>
                {/* Clause Header + Inline Metadata + Contextual Review/Trace Links */}
                <div className="cw-clause-header">
                  <div className="cw-clause-eyebrow">
                    <div className="cw-clause-meta">
                      <span className={`cw-pill ${getChangePillClass(selectedChange.change_type)}`}>
                        {selectedChange.change_type || "modified"}
                      </span>
                      <span className={`cw-pill ${getReviewPillClass(selectedChange.review_status)}`}>
                        {formatReviewStatus(selectedChange.review_status)}
                      </span>
                      {selectedChange.section_title ? (
                        <span>§ {selectedChange.section_title}</span>
                      ) : (
                        <span className="cw-num">Clause #{selectedChange.id}</span>
                      )}
                      {changeContext?.block_type ? (
                        <>
                          <span aria-hidden="true">·</span>
                          <span>{changeContext.block_type}</span>
                        </>
                      ) : null}
                      {selectedChange.table_key ? (
                        <>
                          <span aria-hidden="true">·</span>
                          <span style={{ fontFamily: "var(--font-app-mono)" }}>{selectedChange.table_key}</span>
                        </>
                      ) : null}
                      {selectedChange.row_key ? (
                        <>
                          <span aria-hidden="true">·</span>
                          <span style={{ fontFamily: "var(--font-app-mono)" }}>{selectedChange.row_key}</span>
                        </>
                      ) : null}
                    </div>

                    {hasValidCompareRunId && selectedChangeId ? (
                      <div className="cw-clause-actions">
                        <Link
                          className="pw-btn pw-btn-secondary pw-btn-sm"
                          style={{ textDecoration: "none" }}
                          to={impactPath}
                        >
                          <Flag aria-hidden="true" size={12} />
                          Trace
                        </Link>
                        <Link
                          className="pw-btn pw-btn-secondary pw-btn-sm"
                          style={{ textDecoration: "none" }}
                          to={reviewPath}
                        >
                          <Eye aria-hidden="true" size={12} />
                          Review
                        </Link>
                      </div>
                    ) : null}
                  </div>

                  <h2 className="cw-clause-title">{buildChangeHeadline(selectedChange)}</h2>
                </div>

                {/* Single-Border InlineDiff Sheet */}
                <InlineDiff newText={selectedChange.new_content} oldText={selectedChange.old_content} />

                {/* Structured Field Diff Table */}
                {structuredDiffRows.length > 0 ? (
                  <div className="cw-card">
                    <div className="cw-card-head">
                      <span className="flex items-center gap-1.5">
                        <FileDiff aria-hidden="true" size={13} />
                        <span>Row-level diff</span>
                      </span>
                      <span className="cw-num">
                        {structuredDiffRows.length} {structuredDiffRows.length === 1 ? "field" : "fields"}
                      </span>
                    </div>
                    <div className="pw-table-scroll">
                      <table aria-label="Row-level diff" className="cw-field-table">
                        <thead>
                          <tr>
                            <th>Field</th>
                            <th>Baseline</th>
                            <th>Updated</th>
                          </tr>
                        </thead>
                        <tbody>
                          {structuredDiffRows.map((row) => (
                            <tr key={row.key}>
                              <td style={{ fontWeight: 600, color: "var(--text)" }}>
                                <span className="sr-only">{row.summaryText}</span>
                                <span aria-hidden="true">{row.label}</span>
                              </td>
                              <td>
                                <span aria-hidden="true" className="cw-field-old">
                                  {row.oldValue}
                                </span>
                              </td>
                              <td>
                                <span aria-hidden="true" className="cw-field-new">
                                  {row.newValue}
                                </span>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                ) : null}

                {/* Traceability & Discussion Strip (when data exists) */}
                {hasTraceabilityOrDiscussion ? (
                  <div className="cw-card">
                    <div className="cw-card-head">
                      <span>Traceability & review context</span>
                      {selectedChange.assignee_display_name ? (
                        <span style={{ fontWeight: 500 }}>
                          Assignee: <strong style={{ color: "var(--text)" }}>{selectedChange.assignee_display_name}</strong>
                        </span>
                      ) : null}
                    </div>
                    <div className="cw-trace-body">
                      {linkedRequirements.length > 0 ? (
                        <div className="cw-trace-row">
                          <span style={{ fontSize: "12px", color: "var(--muted)", marginRight: "4px" }}>
                            Obligations:
                          </span>
                          {linkedRequirements.map((req) => (
                            <span
                              className="cw-code-chip"
                              key={req.requirement_id}
                              title={req.title}
                            >
                              {req.requirement_code}
                            </span>
                          ))}
                        </div>
                      ) : null}

                      {impactedTests.length > 0 ? (
                        <div className="cw-trace-row">
                          <span style={{ fontSize: "12px", color: "var(--muted)", marginRight: "4px" }}>
                            Checks:
                          </span>
                          {impactedTests.map((tc) => (
                            <span
                              className="cw-code-chip"
                              key={tc.test_case_id}
                              title={tc.title}
                            >
                              {tc.test_case_code}
                            </span>
                          ))}
                        </div>
                      ) : null}

                      {comments.length > 0 ? (
                        <div className="cw-comment-preview">
                          <div className="flex items-center justify-between gap-2 mb-1">
                            <span className="flex items-center gap-1.5" style={{ fontWeight: 600, color: "var(--text)" }}>
                              <MessageSquare aria-hidden="true" size={12} />
                              <span>{comments[comments.length - 1].author_display_name || "Reviewer"}</span>
                            </span>
                            {hasValidCompareRunId ? (
                              <Link className="pw-text-action" to={reviewPath}>
                                {comments.length === 1 ? "Open in Review" : `View all ${comments.length} comments`}
                              </Link>
                            ) : null}
                          </div>
                          <span>{comments[comments.length - 1].content}</span>
                        </div>
                      ) : null}
                    </div>
                  </div>
                ) : null}
              </div>
            ) : (
              <div className="pw-empty-panel" style={{ maxWidth: "440px", margin: "56px auto 0" }}>
                <GitMerge aria-hidden="true" size={26} style={{ color: "var(--muted)", opacity: 0.6 }} />
                <p style={{ margin: "4px 0 0", fontSize: "15px", fontWeight: 600, color: "var(--text)" }}>
                  Select a change to review
                </p>
                <p style={{ margin: 0, fontSize: "13px", color: "var(--muted)" }}>
                  Choose a clause from the queue to inspect the word-level redline.
                </p>
                {filteredQueue.length > 0 ? (
                  <button
                    className="pw-btn pw-btn-primary pw-btn-sm"
                    onClick={() => updateQueueParams({ change: String(filteredQueue[0].id) })}
                    style={{ marginTop: "6px" }}
                    type="button"
                  >
                    View first change
                  </button>
                ) : null}
              </div>
            )}
          </div>
        </section>

        {/* ═══ RIGHT RAIL: White-Surface AI Review, Run Health & Navigation ═══ */}
        <aside className="ws-pane cw-right-rail">
          <div className="pw-rail-header">
            <Sparkles aria-hidden="true" size={14} style={{ color: "var(--text-2)", flexShrink: 0 }} />
            <h3 style={{ margin: 0, fontSize: "13px", fontWeight: 600, color: "var(--text)" }}>AI Review</h3>
            {aiDraft?.provider_used ? (
              <span style={{ marginLeft: "auto", fontSize: "11px", color: "var(--muted)" }}>
                {aiDraft.provider_used}
              </span>
            ) : null}
          </div>

          <div className="cw-right-scroll">
            {/* Section 1: AI Review Card (White surface, semantic pill only) */}
            <div className="cw-right-section">
              {aiDraft ? (
                <div className="cw-ai-card">
                  <div className="cw-ai-card-head">
                    <span className={`cw-risk-pill cw-risk-${riskMeta.tone}`}>{riskMeta.label}</span>
                    <div className="flex items-center gap-2 cw-num" style={{ fontSize: "11px", color: "var(--muted)" }}>
                      {aiConfidence !== null ? (
                        <strong style={{ color: "var(--text)", fontWeight: 600 }}>{aiConfidence}%</strong>
                      ) : null}
                      {aiDraft.recommended_review_status ? (
                        <span>→ {formatReviewStatus(aiDraft.recommended_review_status)}</span>
                      ) : null}
                    </div>
                  </div>

                  {aiDraft.explanation ? (
                    <div className="cw-ai-section">
                      <p className="cw-ai-prose">{aiDraft.explanation}</p>
                    </div>
                  ) : null}

                  {aiDraft.draft_comment ? (
                    <div className="cw-ai-section">
                      <div className="flex items-center justify-between gap-2">
                        <span style={{ fontSize: "12px", fontWeight: 600, color: "var(--text)" }}>
                          Suggested redline
                        </span>
                        <button
                          aria-label="Copy redline"
                          className="pw-text-action flex items-center gap-1"
                          onClick={() => handleCopyRedline(aiDraft.draft_comment)}
                          style={{ textDecoration: "none", fontWeight: 500, color: "var(--muted)" }}
                          type="button"
                        >
                          {copiedRedline ? (
                            <>
                              <Check aria-hidden="true" size={12} style={{ color: "var(--positive)" }} />
                              <span style={{ color: "var(--positive)" }}>Copied</span>
                            </>
                          ) : (
                            <>
                              <Copy aria-hidden="true" size={12} />
                              <span>Copy</span>
                            </>
                          )}
                        </button>
                      </div>
                      <div className="cw-redline-box">{aiDraft.draft_comment}</div>
                    </div>
                  ) : null}

                  {aiDraft.suggested_checks ? (
                    <div className="cw-ai-section">
                      <span style={{ fontSize: "12px", fontWeight: 600, color: "var(--text)" }}>
                        Suggested checks
                      </span>
                      <p className="cw-ai-prose">{aiDraft.suggested_checks}</p>
                    </div>
                  ) : null}

                  {aiDraft.error_message ? (
                    <div className="cw-ai-section">
                      <p style={{ margin: 0, fontSize: "12px", color: "var(--negative)" }}>
                        Error: {aiDraft.error_message}
                      </p>
                    </div>
                  ) : null}
                </div>
              ) : (
                <div className="pw-empty-panel" style={{ padding: "22px 16px" }}>
                  {isGeneratingAiDrafts && selectedChange ? (
                    <>
                      <span className="pw-spinner" />
                      <p style={{ margin: "2px 0 0", fontSize: "13px", fontWeight: 600, color: "var(--text)" }}>
                        Analyzing clause…
                      </p>
                      <p style={{ margin: 0, fontSize: "12px", color: "var(--muted)" }}>
                        AI draft will appear here once ready.
                      </p>
                    </>
                  ) : (
                    <>
                      <Sparkles aria-hidden="true" size={18} style={{ color: "var(--muted)" }} />
                      <p style={{ margin: 0, fontSize: "12px", color: "var(--muted)", lineHeight: 1.5 }}>
                        {selectedChange
                          ? "No AI draft for this clause yet."
                          : "Select a clause to view AI risk analysis."}
                      </p>
                      {canReview && selectedChange ? (
                        <button
                          className="pw-btn pw-btn-secondary pw-btn-sm"
                          disabled={isGeneratingAiDrafts}
                          onClick={handleGenerateAiDrafts}
                          style={{ marginTop: "4px" }}
                          type="button"
                        >
                          Run AI analysis
                        </button>
                      ) : null}
                    </>
                  )}
                </div>
              )}
            </div>

            {/* Section 2: Compact Key-Value Run Health */}
            <div className="cw-right-section">
              <h3 className="pw-section-label" style={{ margin: 0 }}>
                <span>Run Health</span>
                <span className="cw-num" style={{ fontWeight: 500 }}>
                  {aiGenerationSummary.generated}/{aiGenerationSummary.total} AI
                </span>
              </h3>

              <div className="pw-kv-well">
                <div className="pw-kv-row" style={{ flexDirection: "column", alignItems: "stretch", gap: "6px" }}>
                  <div className="flex items-center justify-between gap-2">
                    <span className="pw-kv-key flex items-center gap-1.5">
                      <span>AI generation</span>
                      {isGeneratingAiDrafts ? <span className="pw-spinner" style={{ width: "10px", height: "10px" }} /> : null}
                    </span>
                    <span className="pw-kv-val cw-num">{aiBatchState}</span>
                  </div>
                  <div className="cw-progress-track">
                    <div
                      style={{
                        width: `${
                          aiGenerationSummary.total > 0
                            ? (aiGenerationSummary.generated / aiGenerationSummary.total) * 100
                            : 0
                        }%`,
                        background: "var(--primary)"
                      }}
                    />
                  </div>
                  {aiBatchProgress ? (
                    <span className="cw-num" style={{ fontSize: "11px", color: "var(--muted)" }}>
                      {aiBatchProgress}
                    </span>
                  ) : null}
                  {aiBatchScopeNotice ? (
                    <p style={{ margin: 0, fontSize: "11px", color: "var(--text-2)", lineHeight: 1.45 }}>
                      {aiBatchScopeNotice}
                    </p>
                  ) : null}
                </div>

                <div className="pw-kv-row">
                  <span className="pw-kv-key">Compare status</span>
                  <span className="pw-kv-val">{compareStatusLabel}</span>
                </div>

                {compareRun?.summary ? (
                  <div className="pw-kv-row">
                    <span className="pw-kv-key">Changes</span>
                    <span className="pw-kv-val cw-num">
                      +{compareRun.summary.added} · ~{compareRun.summary.modified} · −{compareRun.summary.removed}
                    </span>
                  </div>
                ) : null}
              </div>

              {compareWarnings.length > 0 ? (
                <div className="flex flex-col gap-1.5">
                  {compareWarnings.map((warning, index) => (
                    <div
                      className="pw-notice-strip pw-notice-warning"
                      key={index}
                      style={{ padding: "8px 10px", fontSize: "12px" }}
                    >
                      <AlertTriangle aria-hidden="true" size={13} style={{ flexShrink: 0, marginTop: "2px" }} />
                      <span>{warning}</span>
                    </div>
                  ))}
                </div>
              ) : null}
            </div>

            {/* Section 3: Quick Navigate */}
            <div className="cw-right-section">
              <p className="pw-section-label" style={{ margin: 0 }}>
                Quick Navigate
              </p>
              {hasValidCompareRunId && selectedChangeId ? (
                <div className="cw-nav-list">
                  {[
                    { to: reviewPath, icon: Eye, label: "Review Workspace" },
                    { to: impactPath, icon: Flag, label: "Traceability Map" },
                    { to: summaryPath, icon: FileText, label: "Summary & Export" },
                    ...(parserHref ? [{ to: parserHref, icon: FileSearch, label: "Inspect in Parser" }] : [])
                  ].map(({ to, icon: Icon, label }) => (
                    <Link className="cw-nav-item" key={label} to={to}>
                      <span>{label}</span>
                      <Icon aria-hidden="true" size={13} style={{ color: "var(--muted)" }} />
                    </Link>
                  ))}
                </div>
              ) : (
                <p style={{ margin: 0, fontSize: "12px", color: "var(--muted)" }}>
                  Select a change first.
                </p>
              )}
            </div>
          </div>
        </aside>
      </div>

      {/* Transient Toasts */}
      {error ? <Toast message={error} onClose={() => setError("")} type="error" /> : null}
      {aiMessage ? <Toast message={aiMessage} onClose={() => setAiMessage("")} type="success" /> : null}
    </>
  );
}
