import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import {
  Activity, ArrowLeft, ArrowRight, Bot, CheckCircle2, CircleDashed,
  Clock, Download, FileCode, FileDiff, FileDown, FileText, Flag,
  Sparkles, ChevronRight, GitCompare,
} from "lucide-react";
import { decodeId } from "../lib/idCodec";
import { computeWordDiff } from "../lib/textDiff";

import { useAuth } from "../auth/AuthContext";
import { useOptionalActiveProject } from "../context/ActiveProjectContext";
import { useProjectRole } from "../hooks/useProjectRole";
import { canReviewProject } from "../lib/projectRoles";
import {
  ApiError, exportCompareRunDocx, generateCompareRunAiSummaryDraft,
  getCompareRun, listCompareRunChangeItems
} from "../lib/api";
import {
  buildChangeHeadline, buildCompareRunLabel, buildCompareRunPath,
  formatChangeType, formatCompareRunCode, formatReviewStatus,
  getSelectedQueueItem, resolveSelectedChangeId, summarizeReviewCounts
} from "../lib/compareWorkspace";

/* ── helpers ──────────────────────────────────────────────────────────── */
function buildQueuePreview(queue, highlightedItem, limit = 8) {
  if (!queue.length) return [];
  const preview = [];
  if (highlightedItem) preview.push(highlightedItem);
  queue.filter(i => i.id !== highlightedItem?.id).slice(0, limit - preview.length).forEach(i => preview.push(i));
  return preview;
}
function countWords(text) { return String(text ?? "").trim().split(/\s+/).filter(Boolean).length; }
function buildMarkdownFilename(id) { return `redline-summary-${formatCompareRunCode(id)}.md`; }
function exportMarkdownDraft(text, id) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/markdown" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: buildMarkdownFilename(id) });
  document.body.appendChild(a); a.click(); document.body.removeChild(a);
  URL.revokeObjectURL(url); // free Blob URL immediately after click
}

const CT_CFG = {
  added: { bg: "#EAF1FB", col: "#1D5FBF", border: "#EAF1FB" },
  removed: { bg: "#FFEDEA", col: "#C4242A", border: "#FFEDEA" },
  modified: { bg: "#EEEEEE", col: "#3D3D3D", border: "#E6E6E6" },
};
const RS_CFG = {
  resolved: { bg: "#DCFAE5", col: "#2E7D32", Icon: CheckCircle2 },
  in_review: { bg: "#EEEEEE", col: "#3D3D3D", Icon: Clock },
  open: { bg: "#FFEDEA", col: "#C4242A", Icon: CircleDashed },
};

export function SummaryExportPage() {
  const { logout, token } = useAuth();
  const { setActiveProject } = useOptionalActiveProject();
  const { compareRunId: rawCompareRunId } = useParams();
  const compareRunId = decodeId(rawCompareRunId);
  const hasValidCompareRunId = Number.isInteger(compareRunId) && compareRunId > 0;
  const [searchParams] = useSearchParams();
  const [compareRun, setCompareRun] = useState(null);
  const [queue, setQueue] = useState([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState("");
  const [aiDraft, setAiDraft] = useState(null);
  const [editableText, setEditableText] = useState("");
  const [isGenerating, setIsGenerating] = useState(false);
  const [isExportingDocx, setIsExportingDocx] = useState(false);
  const compareRunIdRef = useRef(compareRunId);
  compareRunIdRef.current = compareRunId;
  const summaryAbortRef = useRef(null);

  const projectRole = useProjectRole(compareRun?.document?.project_id);
  const canReview = !projectRole || canReviewProject(projectRole);

  const handleGenerateSummary = async () => {
    if (!canReview) return;
    if (!hasValidCompareRunId) {
      setError("Invalid comparison run ID format.");
      return;
    }
    summaryAbortRef.current?.abort();
    const controller = new AbortController();
    summaryAbortRef.current = controller;
    const requestCompareRunId = compareRunId;
    setIsGenerating(true); setError("");
    try {
      const payload = await generateCompareRunAiSummaryDraft(token, compareRunId, {
        signal: controller.signal,
      });
      if (controller.signal.aborted || compareRunIdRef.current !== requestCompareRunId) return;
      setAiDraft(payload);
      setEditableText(payload.summary_text || "");
      if (payload?.error_message && !payload?.summary_text) {
        setError(payload.error_message);
      }
    }
    catch (e) {
      if (e?.name === "AbortError" || controller.signal.aborted || compareRunIdRef.current !== requestCompareRunId) return;
      if (e instanceof ApiError && e.status === 401) { logout(); return; }
      setError(e.message);
    }
    finally {
      if (summaryAbortRef.current === controller) {
        summaryAbortRef.current = null;
      }
      if (!controller.signal.aborted && compareRunIdRef.current === requestCompareRunId) setIsGenerating(false);
    }
  };

  useEffect(() => {
    summaryAbortRef.current?.abort();
    summaryAbortRef.current = null;
    setEditableText("");
    setAiDraft(null);
    setIsGenerating(false);
    return () => {
      summaryAbortRef.current?.abort();
      summaryAbortRef.current = null;
    };
  }, [compareRunId]);

  useEffect(() => {
    let ok = true;
    async function load() {
      setIsLoading(true); setError("");
      if (!hasValidCompareRunId) {
        setIsLoading(false);
        setError("Invalid comparison run ID format.");
        return;
      }
      try {
        const [cr, q] = await Promise.all([getCompareRun(token, compareRunId), listCompareRunChangeItems(token, compareRunId)]);
        if (!ok) return;
        setCompareRun(cr); setQueue(q);
        if (cr?.document?.project_id) {
          setActiveProject({ id: cr.document.project_id, name: cr.document.project_name });
        }
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) { logout(); return; }
        if (ok) setError(e.message);
      } finally { if (ok) setIsLoading(false); }
    }
    void load();
    return () => { ok = false; };
  }, [compareRunId, logout, token]);

  const selectedChangeId = resolveSelectedChangeId(compareRun, queue, decodeId(searchParams.get("change")));
  const highlightedItem = getSelectedQueueItem(queue, selectedChangeId) ?? queue[0] ?? null;
  const reviewCounts = summarizeReviewCounts(queue);
  const queuePreview = buildQueuePreview(queue, highlightedItem);
  const summaryWordCount = countWords(editableText);
  const hasSummaryDraft = editableText.trim().length > 0;
  const readyToExport = reviewCounts.open === 0 && reviewCounts.inReview === 0;
  const canExportDocx = hasValidCompareRunId && hasSummaryDraft && !isExportingDocx;
  const activeReviewCount = reviewCounts.open + reviewCounts.inReview;
  const totalChanges = compareRun?.summary?.total_changes ?? queue.length;
  const resolvedPct = totalChanges > 0 ? Math.round((reviewCounts.resolved / totalChanges) * 100) : 0;

  const reviewPath = buildCompareRunPath(compareRunId, "/review", selectedChangeId);
  const impactPath = buildCompareRunPath(compareRunId, "/impact", selectedChangeId);
  const comparePath = buildCompareRunPath(compareRunId, "", selectedChangeId);

  const handleExportDocx = async () => {
    if (!hasValidCompareRunId || !canExportDocx) {
      return;
    }

    setIsExportingDocx(true); setError("");
    try { await exportCompareRunDocx(token, compareRunId, editableText.trim()); }
    catch (e) { if (e instanceof ApiError && e.status === 401) { logout(); return; } setError(e.message); }
    finally { setIsExportingDocx(false); }
  };

  /* word-level diff for focus panel */
  const diffParts = useMemo(() => {
    return computeWordDiff(highlightedItem?.old_content, highlightedItem?.new_content);
  }, [highlightedItem?.id, highlightedItem?.old_content, highlightedItem?.new_content]);

  return (
    <div className="ws-root" style={{ display: "flex", flexDirection: "column", overflow: "hidden", width: "100%", height: "calc(100vh - 52px)", background: "#F8F8F8", color: "#0A0A0A", fontFamily: "inherit", position: "relative" }}>

      {/* ── Styles ─────────────────────────────────────────────── */}
      <style>{`
        @keyframes seSpin { to { transform:rotate(360deg); } }
        @keyframes seFade { from { opacity:0;transform:translateY(6px); } to { opacity:1;transform:translateY(0); } }
        .se-fade { animation:seFade 220ms ease-out both; }
        .se-card { background:#fff; border:1px solid #E6E6E6; border-radius:10px; }
        .se-label { font-size: 13px; font-weight: 600; letter-spacing: 0; color:#6B6B6B; }
        .se-queue-row { display:block; padding:8px 10px; border-radius:7px; border:1px solid #E6E6E6; background:#fff; text-decoration:none; transition: background-color 150ms ease, border-color 150ms ease, color 150ms ease; cursor:pointer; }
        .se-queue-row:hover { border-color:#3D3D3D; background:#F8F8F8; }
        .se-queue-row.active { border-color:#0A0A0A; background:#EEEEEE; }
        .se-stats-grid { display:flex; flex-wrap:wrap; gap:12px; align-items:stretch; }
        .se-stat-group { display:grid; grid-template-columns:repeat(auto-fit,minmax(112px,1fr)); gap:8px; min-width:0; }
        .se-change-stat-group { flex:2 1 500px; }
        .se-review-stat-group { flex:1 1 330px; }
        .se-stat { display:flex; align-items:center; justify-content:space-between; min-width:0; padding:10px 14px; border-radius:8px; border:1px solid #E6E6E6; background:#F8F8F8; }
        .se-btn-primary { display:flex; align-items:center; justify-content:center; gap:5px; padding:8px 16px; border-radius:7px; background:#141414; color:#FFFFFF; border:none; font-size: 13px; font-weight: 600; cursor:pointer; transition: background-color 150ms ease, border-color 150ms ease, color 150ms ease; width:100%; }
        .se-btn-primary:hover:not(:disabled) { background:#2E2E2E; transform:translateY(-1px); }
        .se-btn-primary:disabled { opacity:.4; cursor:not-allowed; }
        .se-btn-secondary { display:flex; align-items:center; justify-content:center; gap:5px; padding:8px 16px; border-radius:7px; background:#fff; color:#3D3D3D; border:1px solid #E6E6E6; font-size: 13px; font-weight:600; cursor:pointer; transition: background-color 150ms ease, border-color 150ms ease, color 150ms ease; width:100%; }
        .se-btn-secondary:hover:not(:disabled) { background:#F8F8F8; }
        .se-btn-secondary:disabled { opacity:.4; cursor:not-allowed; }
        .se-diff-old mark { background:var(--del-bg); color:var(--del); text-decoration:line-through; text-decoration-thickness:1px; font-weight:inherit; border-radius:2px; padding:0 1px; }
        .se-diff-new mark { background:var(--ins-bg); color:var(--ins); text-decoration:underline; text-decoration-thickness:1px; text-underline-offset:3px; font-weight:inherit; border-radius:2px; padding:0 1px; }
        .se-textarea { width:100%; background:#F8F8F8; border:1px solid #E6E6E6; border-radius:8px; padding:14px; font-size: 14px; line-height:1.75; color:#0A0A0A; resize:vertical; outline:none; min-height:180px; font-family:inherit; transition:border-color 150ms; box-sizing:border-box; }
        .se-textarea:focus { border-color:#0A0A0A; }
        .se-spinner { width:11px; height:11px; border-radius:50%; border:2px solid rgba(30,32,38,.2); border-top-color:#0A0A0A; animation:seSpin .8s linear infinite; }
      `}</style>

      {/* ── TOP BAR ──────────────────────────────────────────────── */}
      <div className="ws-toolbar" style={{ flexShrink: 0, height: "52px", borderBottom: "1px solid #E6E6E6", background: "#fff", display: "flex", alignItems: "center", padding: "0 20px", gap: "10px", zIndex: 10 }}>

        <Link to={comparePath} style={{ display: "flex", alignItems: "center", gap: "5px", padding: "5px 12px", borderRadius: "7px", border: "1px solid #E6E6E6", background: "#fff", color: "#3D3D3D", fontSize: "13px", fontWeight: 600, textDecoration: "none", transition: "background-color 150ms ease, border-color 150ms ease, color 150ms ease", flexShrink: 0 }}
          onMouseEnter={e => e.currentTarget.style.background = "#F8F8F8"}
          onMouseLeave={e => e.currentTarget.style.background = "#fff"}>
          <ArrowLeft size={13} /> Back
        </Link>

        <div style={{ width: "1px", height: "20px", background: "#F3F3F3", flexShrink: 0 }} />

        {/* Breadcrumb */}
        <div className="ws-title" style={{ display: "flex", alignItems: "center", gap: "6px", flex: 1, minWidth: 0, overflow: "hidden" }}>
          <GitCompare size={13} style={{ color: "#6B6B6B", flexShrink: 0 }} />
          <h1 style={{ fontSize: "16px", fontWeight: 600, color: "#0A0A0A", margin: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
            Summary / Export
          </h1>
          {compareRun && <span style={{ fontSize: "13px", fontWeight: 600, padding: "2px 6px", borderRadius: "4px", background: "#F8F8F8", color: "#6B6B6B", border: "1px solid #E6E6E6", flexShrink: 0 }}>{buildCompareRunLabel(compareRun)}</span>}
        </div>

        {/* Status pills */}
        <div style={{ display: "flex", gap: "6px", flexShrink: 0 }}>
          {[
            [reviewCounts.resolved, "Resolved", "#DCFAE5", "#2E7D32", CheckCircle2],
            [activeReviewCount, "Pending", "#EEEEEE", "#3D3D3D", Clock],
            [totalChanges, "Total", "#F3F3F3", "#6B6B6B", FileDiff],
          ].map(([n, lbl, bg, col, Icon]) => (
            <div key={lbl} style={{ display: "flex", alignItems: "center", gap: "4px", padding: "3px 10px", borderRadius: "20px", background: bg, border: `1px solid ${col}44` }}>
              <Icon size={11} style={{ color: col }} />
              <span style={{ fontSize: "14px", fontWeight: 600, color: "#0A0A0A", fontVariantNumeric: "tabular-nums" }}>{n}</span>
              <span style={{ fontSize: "13px", fontWeight: 600, color: col, textTransform: "", }}>{lbl}</span>
            </div>
          ))}
        </div>

        <div style={{ width: "1px", height: "20px", background: "#F3F3F3", flexShrink: 0 }} />

        {/* Export actions */}
        <div style={{ display: "flex", gap: "6px", flexShrink: 0 }}>
          <button type="button" className="se-btn-secondary" style={{ width: "auto", padding: "6px 14px" }}
            disabled={!hasSummaryDraft} onClick={() => hasSummaryDraft && exportMarkdownDraft(editableText, compareRun?.id ?? compareRunId)}>
            <Download size={13} /> Markdown
          </button>
          <button type="button" disabled={!canExportDocx} onClick={handleExportDocx}
            style={{ display: "flex", alignItems: "center", gap: "5px", padding: "6px 16px", borderRadius: "7px", background: "#141414", color: "#FFFFFF", border: "none", fontSize: "13px", fontWeight: 600, cursor: !canExportDocx ? "not-allowed" : "pointer", opacity: !canExportDocx ? .6 : 1, boxShadow: "none", transition: "background-color 150ms ease, border-color 150ms ease, color 150ms ease", flexShrink: 0 }}
            onMouseEnter={e => { if (!e.currentTarget.disabled) { e.currentTarget.style.transform = "translateY(-1px)"; e.currentTarget.style.boxShadow = "none"; } }}
            onMouseLeave={e => { e.currentTarget.style.transform = ""; e.currentTarget.style.boxShadow = "none"; }}>
            {isExportingDocx ? <><div className="se-spinner" /> Exporting…</> : <><FileDown size={13} /> Export DOCX</>}
          </button>
        </div>
      </div>

      {/* ── ERROR ────────────────────────────────────────────────── */}
      {error && <div style={{ flexShrink: 0, padding: "8px 20px", background: "#FFEDEA", borderBottom: "1px solid #F3C4C1", fontSize: "13px", color: "#C4242A" }}>{error}</div>}
      {!canReview && (
        <p
          role="note"
          style={{ flexShrink: 0, margin: 0, padding: "8px 20px", fontSize: "13px", color: "#3D3D3D", background: "#F8F8F8", borderBottom: "1px solid #E6E6E6" }}
        >
          You have <strong>{projectRole || "viewer"}</strong> access to this project. Only reviewers, editors, admins, and owners can
          generate AI summary drafts.
        </p>
      )}

      {/* ── MAIN 3-PANEL ─────────────────────────────────────────── */}
      <div className="ws-panes" style={{ flex: 1, display: "flex", overflow: "hidden", padding: "14px", gap: "12px" }}>

        {/* LEFT — Change Queue ─────────────────────────────────── */}
        <section aria-label="Summary command" className="ws-pane" style={{ width: "264px", flexShrink: 0, display: "flex", flexDirection: "column", overflow: "hidden" }}>
          <div style={{ flexShrink: 0, padding: "10px 14px", borderBottom: "1px solid #E6E6E6", display: "flex", alignItems: "center", justifyContent: "space-between" }}>
            <div style={{ display: "flex", alignItems: "center", gap: "6px" }}>
              <FileDiff size={13} style={{ color: "#6B6B6B" }} />
              <h2 style={{ fontSize: "13px", fontWeight: 600, color: "#0A0A0A", margin: 0 }}>Key Change Queue</h2>
            </div>
            <span style={{ fontSize: "13px", fontWeight: 600, padding: "1px 7px", borderRadius: "20px", background: "#F8F8F8", color: "#6B6B6B" }}>{queue.length}</span>
          </div>

          {/* Progress bar */}
          <div style={{ flexShrink: 0, padding: "8px 14px", borderBottom: "1px solid #E6E6E6" }}>
            <div style={{ display: "flex", justifyContent: "space-between", marginBottom: "4px" }}>
              <span className="se-label">Review progress</span>
              <span style={{ fontSize: "13px", fontWeight: 600, color: "#2E7D32" }}>{resolvedPct}%</span>
            </div>
            <div style={{ height: "5px", borderRadius: "3px", background: "#F3F3F3", overflow: "hidden" }}>
              <div style={{ height: "100%", width: `${resolvedPct}%`, background: "#2E7D32", borderRadius: "3px", transition: "width 600ms ease" }} />
            </div>
          </div>

          {/* Queue list */}
          <div style={{ flex: 1, overflowY: "auto", padding: "10px", display: "flex", flexDirection: "column", gap: "5px" }}>
            {isLoading ? (
              <div style={{ flex: 1, display: "flex", alignItems: "center", justifyContent: "center" }}>
                <div style={{ width: "18px", height: "18px", borderRadius: "50%", border: "2px solid #E6E6E6", borderTopColor: "#0A0A0A", animation: "seSpin .8s linear infinite" }} />
              </div>
            ) : queuePreview.length ? queuePreview.map(item => {
              const isActive = item.id === selectedChangeId;
              const ct = item.change_type || "modified";
              const rs = item.review_status || "open";
              const ctCfg = CT_CFG[ct] || CT_CFG.modified;
              const rsCfg = RS_CFG[rs] || RS_CFG.open;
              return (
                <Link key={item.id} className={`se-queue-row${isActive ? " active" : ""}`}
                  to={buildCompareRunPath(compareRunId, "/summary", item.id)}>
                  <div style={{ fontSize: "13px", fontWeight: 600, color: "#0A0A0A", lineHeight: 1.35, marginBottom: "2px" }}>
                    {item.summary || buildChangeHeadline(item)}
                  </div>
                  <div style={{ fontSize: "13px", color: "#6B6B6B", lineHeight: 1.4, marginBottom: "4px" }}>
                    {item.section_title || item.surface_key}
                  </div>
                  <div style={{ display: "flex", gap: "4px" }}>
                    <span style={{ fontSize: "13px", fontWeight: 600, padding: "1px 5px", borderRadius: "3px", background: ctCfg.bg, color: ctCfg.col, textTransform: "" }}>{formatChangeType(ct)}</span>
                    <span style={{ fontSize: "13px", fontWeight: 600, padding: "1px 5px", borderRadius: "3px", background: rsCfg.bg, color: rsCfg.col, textTransform: "" }}>{formatReviewStatus(rs)}</span>
                  </div>
                </Link>
              );
            }) : (
              <p style={{ fontSize: "13px", color: "#6B6B6B", textAlign: "center", paddingTop: "20px" }}>No changes available.</p>
            )}
          </div>
        </section>

        {/* CENTER — Summary + Stats ─────────────────────────────── */}
        <div className="ws-pane ws-pane-main" style={{ flex: 1, display: "flex", flexDirection: "column", gap: "12px", overflow: "hidden", minWidth: 0 }}>

          {/* Executive Summary card */}
          <section aria-label="Change focus" style={{ flex: 1, display: "flex", flexDirection: "column", gap: "12px", overflow: "hidden", minWidth: 0 }}>
            <div style={{ flexShrink: 0, padding: "10px 16px", borderBottom: "1px solid #E6E6E6", display: "flex", alignItems: "center", justifyContent: "space-between" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "7px" }}>
                <Bot size={14} style={{ color: "#6B6B6B" }} />
                <h2 style={{ fontSize: "13px", fontWeight: 600, color: "#0A0A0A", margin: 0 }}>Executive Summary</h2>
                {hasSummaryDraft && (
                  <span style={{ fontSize: "13px", fontWeight: 600, padding: "1px 6px", borderRadius: "4px", background: "#EEEEEE", color: "#3D3D3D", border: "1px solid #E6E6E6" }}>
                    {summaryWordCount} words
                  </span>
                )}
                {aiDraft?.provider_used && (
                  <span style={{ fontSize: "13px", fontWeight: 600, padding: "1px 6px", borderRadius: "4px", background: "#F8F8F8", color: "#6B6B6B" }}>
                    {aiDraft.provider_used}
                  </span>
                )}
              </div>
              {canReview && (
                <button type="button" disabled={!hasValidCompareRunId || isGenerating} onClick={handleGenerateSummary}
                  style={{ display: "flex", alignItems: "center", gap: "5px", padding: "5px 12px", borderRadius: "7px", background: hasSummaryDraft ? "#F8F8F8" : "#141414", color: hasSummaryDraft ? "#3D3D3D" : "#FFFFFF", border: hasSummaryDraft ? "1px solid #E6E6E6" : "none", fontSize: "13px", fontWeight: 600, cursor: !hasValidCompareRunId || isGenerating ? "not-allowed" : "pointer", opacity: !hasValidCompareRunId || isGenerating ? .6 : 1, transition: "background-color 150ms ease, border-color 150ms ease, color 150ms ease", flexShrink: 0 }}>
                  {isGenerating ? <><div className="se-spinner" style={{ borderTopColor: hasSummaryDraft ? "#D4D4D4" : "#0A0A0A" }} /> Generating…</> : <><Sparkles size={12} /> {hasSummaryDraft ? "Regenerate" : "Generate Summary"}</>}
                </button>
              )}
            </div>

            <div style={{ flex: 1, overflowY: "auto", padding: "16px" }}>
              {hasSummaryDraft ? (
                <textarea aria-label="Executive summary draft" className="se-textarea" style={{ minHeight: "100%" }} value={editableText} onChange={e => setEditableText(e.target.value)} />
              ) : (
                <div style={{ height: "100%", display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", gap: "12px", textAlign: "center" }}>
                  <div style={{ width: "48px", height: "48px", borderRadius: "12px", background: "#F8F8F8", display: "flex", alignItems: "center", justifyContent: "center" }}>
                    <Sparkles size={22} style={{ color: "#6B6B6B" }} />
                  </div>
                  <div>
                    <p style={{ fontSize: "14px", fontWeight: 600, color: "#0A0A0A", margin: "0 0 6px" }}>Summary draft not available yet</p>
                    <p style={{ fontSize: "13px", color: "#6B6B6B", maxWidth: "280px", lineHeight: 1.6, margin: 0 }}>
                      Click <strong>Generate Summary</strong> to create an AI-powered executive summary of all changes.
                    </p>
                  </div>
                  {canReview && (
                    <button type="button" disabled={!hasValidCompareRunId || isGenerating} onClick={handleGenerateSummary}
                      style={{ display: "flex", alignItems: "center", gap: "6px", padding: "9px 24px", borderRadius: "8px", background: "#141414", color: "#FFFFFF", border: "none", fontSize: "14px", fontWeight: 600, cursor: !hasValidCompareRunId || isGenerating ? "not-allowed" : "pointer", opacity: !hasValidCompareRunId || isGenerating ? .5 : 1, boxShadow: "none", transition: "background-color 150ms ease, border-color 150ms ease, color 150ms ease" }}>
                      {isGenerating ? <><div className="se-spinner" /> Generating…</> : <><Sparkles size={14} /> Generate Summary</>}
                    </button>
                  )}
                </div>
              )}
            </div>
          </section>

          {/* Stats row */}
          <div className="se-card" style={{ flexShrink: 0, padding: "14px 16px" }}>
            <div className="se-stats-grid" data-testid="summary-stats-grid" aria-label="Summary metrics">
              {/* Change Metrics */}
              <div className="se-stat-group se-change-stat-group" data-testid="summary-change-stats">
                {[
                  [compareRun?.summary?.total_changes ?? "–", "Total", "#F8F8F8", "#0A0A0A", FileDiff],
                  [compareRun?.summary?.added ?? "–", "Added", "#DCFAE5", "#2E7D32", Activity],
                  [compareRun?.summary?.removed ?? "–", "Removed", "#FFEDEA", "#C4242A", Activity],
                  [compareRun?.summary?.modified ?? "–", "Modified", "#EEEEEE", "#3D3D3D", Activity],
                ].map(([n, lbl, bg, col, Icon]) => (
                  <div key={lbl} className="se-stat" style={{ background: bg, borderColor: `${col}33` }}>
                    <div>
                      <div className="se-label">{lbl}</div>
                      <div style={{ fontSize: "20px", fontWeight: 600, color: "#0A0A0A", lineHeight: 1.1, fontVariantNumeric: "tabular-nums" }}>{n}</div>
                    </div>
                    <Icon size={16} style={{ color: col, opacity: .6 }} />
                  </div>
                ))}
              </div>
              {/* Review Progress */}
              <div className="se-stat-group se-review-stat-group" data-testid="summary-review-stats">
                {[
                  [reviewCounts.resolved, "Resolved", "#DCFAE5", "#2E7D32", CheckCircle2],
                  [reviewCounts.inReview, "In Review", "#EEEEEE", "#3D3D3D", Clock],
                  [reviewCounts.open, "Open", "#FFEDEA", "#C4242A", CircleDashed],
                ].map(([n, lbl, bg, col, Icon]) => (
                  <div key={lbl} className="se-stat" style={{ background: bg, borderColor: `${col}33` }}>
                    <div>
                      <div className="se-label">{lbl}</div>
                      <div style={{ fontSize: "20px", fontWeight: 600, color: "#0A0A0A", lineHeight: 1.1, fontVariantNumeric: "tabular-nums" }}>{n}</div>
                    </div>
                    <Icon size={16} style={{ color: col, opacity: .6 }} />
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>

        {/* RIGHT — Focus + Export Console ──────────────────────── */}
        <div className="ws-pane" style={{ width: "280px", flexShrink: 0, display: "flex", flexDirection: "column", gap: "12px", overflowY: "auto" }}>

          {/* Focus Change mini preview */}
          <section aria-label="Focus change" style={{ flexShrink: 0, overflow: "hidden" }}>
            <div className="se-card" style={{ flexShrink: 0, overflow: "hidden" }}>
              <div style={{ padding: "10px 14px", borderBottom: "1px solid #E6E6E6", display: "flex", alignItems: "center", gap: "6px" }}>
                <FileText size={13} style={{ color: "#6B6B6B" }} />
                <h3 style={{ fontSize: "13px", fontWeight: 600, color: "#0A0A0A", flex: 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", margin: 0 }}>Focus Change</h3>
              </div>
              {/* OLD mini diff */}
              <div style={{ padding: "8px 14px", borderBottom: "1px solid #E6E6E6", background: "#FFFFFF" }}>
                <div style={{ display: "flex", alignItems: "center", gap: "5px", marginBottom: "4px" }}>
                  <span style={{ width: "5px", height: "5px", borderRadius: "50%", background: "#C4242A", display: "block", flexShrink: 0 }} />
                  <span className="se-label" style={{ color: "#0A0A0A" }}>Original</span>
                </div>
                <div className="se-diff-old" style={{ fontFamily: "inherit", fontSize: "14px", lineHeight: 1.7, color: "#0A0A0A", whiteSpace: "pre-wrap", wordBreak: "break-word", maxHeight: "64px", overflowY: "auto" }}>
                  {diffParts.filter(p => !p.added).map((p, i) => p.removed ? <mark key={i}>{p.value}</mark> : <span key={i}>{p.value}</span>)}
                  {!diffParts.length && <span style={{ color: "#6B6B6B", fontStyle: "italic" }}>No content</span>}
                </div>
              </div>
              {/* NEW mini diff */}
              <div style={{ padding: "8px 14px", background: "#FFFFFF" }}>
                <div style={{ display: "flex", alignItems: "center", gap: "5px", marginBottom: "4px" }}>
                  <span style={{ width: "5px", height: "5px", borderRadius: "50%", background: "#1D5FBF", display: "block", flexShrink: 0 }} />
                  <span className="se-label" style={{ color: "#0A0A0A" }}>Revised</span>
                </div>
                <div className="se-diff-new" style={{ fontFamily: "inherit", fontSize: "14px", lineHeight: 1.7, color: "#0A0A0A", whiteSpace: "pre-wrap", wordBreak: "break-word", maxHeight: "64px", overflowY: "auto" }}>
                  {diffParts.filter(p => !p.removed).map((p, i) => p.added ? <mark key={i}>{p.value}</mark> : <span key={i}>{p.value}</span>)}
                  {!diffParts.length && <span style={{ color: "#6B6B6B", fontStyle: "italic" }}>No content</span>}
                </div>
              </div>
              {/* Quick links */}
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", borderTop: "1px solid #E6E6E6" }}>
                {[{ to: reviewPath, label: "Open Review" }, { to: impactPath, label: "Traceability" }].map(({ to, label }) => (
                  <Link key={label} to={to} style={{ display: "flex", alignItems: "center", justifyContent: "center", gap: "4px", padding: "8px", fontSize: "13px", fontWeight: 600, color: "#3D3D3D", textDecoration: "none", transition: "background 150ms" }}
                    onMouseEnter={e => e.currentTarget.style.background = "#F8F8F8"}
                    onMouseLeave={e => e.currentTarget.style.background = ""}>
                    <ArrowRight size={10} /> {label}
                  </Link>
                ))}
              </div>
            </div>
          </section>

          {/* Export Console */}
          <div className="se-card" style={{ flexShrink: 0, padding: "14px" }}>
            <div style={{ display: "flex", alignItems: "center", gap: "7px", marginBottom: "12px" }}>
              <FileDown size={13} style={{ color: "#0A0A0A" }} />
              <h3 style={{ fontSize: "13px", fontWeight: 600, color: "#0A0A0A", margin: "0 0 12px 0" }}>Export Console</h3>
            </div>

            {/* Readiness indicator */}
            <div style={{ padding: "10px 12px", borderRadius: "8px", background: readyToExport ? "#DCFAE5" : "#EEEEEE", border: `1px solid ${readyToExport ? "#B7E4C7" : "#E6E6E6"}`, marginBottom: "12px" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "6px", marginBottom: "3px" }}>
                {readyToExport
                  ? <CheckCircle2 size={13} style={{ color: "#2E7D32" }} />
                  : <Clock size={13} style={{ color: "#3D3D3D" }} />}
                <span style={{ fontSize: "13px", fontWeight: 600, color: readyToExport ? "#2E7D32" : "#3D3D3D" }}>
                  {readyToExport ? "Ready for export" : `${activeReviewCount} item(s) pending`}
                </span>
              </div>
              <p style={{ fontSize: "13px", color: readyToExport ? "#2E7D32" : "#3D3D3D", margin: 0, opacity: .8 }}>
                {readyToExport ? "All changes reviewed. Good to go." : "Complete all reviews before final export."}
              </p>
            </div>

            {/* Draft status */}
            <div style={{ display: "flex", alignItems: "center", gap: "6px", marginBottom: "12px" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "4px", padding: "3px 8px", borderRadius: "5px", background: hasSummaryDraft ? "#EEEEEE" : "#F8F8F8", border: `1px solid ${hasSummaryDraft ? "#E6E6E6" : "#E6E6E6"}` }}>
                <Bot size={10} style={{ color: hasSummaryDraft ? "#3D3D3D" : "#6B6B6B" }} />
                <span style={{ fontSize: "13px", fontWeight: 600, color: hasSummaryDraft ? "#3D3D3D" : "#6B6B6B", textTransform: "" }}>
                  {hasSummaryDraft ? `Draft · ${summaryWordCount}w` : "No draft"}
                </span>
              </div>
            </div>

            <div style={{ display: "flex", flexDirection: "column", gap: "7px", marginBottom: "12px" }}>
              <button type="button" className="se-btn-primary" disabled={!canExportDocx} onClick={handleExportDocx}>
                {isExportingDocx ? <><div className="se-spinner" /> Exporting…</> : <><FileDown size={13} /> Export DOCX</>}
              </button>
              <button type="button" className="se-btn-secondary" disabled={!hasSummaryDraft}
                onClick={() => hasSummaryDraft && exportMarkdownDraft(editableText, compareRun?.id ?? compareRunId)}>
                <Download size={13} /> Export Markdown
              </button>
            </div>

            {/* Report includes */}
            <div>
              <div className="se-label" style={{ marginBottom: "6px" }}>Report includes</div>
              <div style={{ display: "flex", flexDirection: "column", gap: "4px" }}>
                {["Executive summary", "Change metrics", "Review progress", "Change items list"].map(item => (
                  <div key={item} style={{ display: "flex", alignItems: "center", gap: "5px", fontSize: "13px", color: "#3D3D3D" }}>
                    <CheckCircle2 size={10} style={{ color: "#2E7D32", flexShrink: 0 }} />
                    {item}
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      </div>
    </div >
  );
}
