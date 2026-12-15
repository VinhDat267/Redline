import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import {
  Activity,
  ArrowLeft,
  ArrowRight,
  Database,
  FileCode,
  FileDiff,
  GitCommit,
  Link as LinkIcon,
  TestTubeDiagonal,
  Trash2,
  Sparkles,
  ChevronRight
} from "lucide-react";
import { decodeId } from "../lib/idCodec";
import { Toast } from "../components/Toast";
import { computeWordDiff } from "../lib/textDiff";

import { useAuth } from "../auth/AuthContext";
import { useOptionalActiveProject } from "../context/ActiveProjectContext";
import { useProjectRole } from "../hooks/useProjectRole";
import { canEditProjectContent } from "../lib/projectRoles";
import {
  acceptTraceabilitySuggestion,
  ApiError,
  createRequirementLink,
  createRequirementTestCaseMapping,
  deleteRequirementLink,
  deleteRequirementTestCaseMapping,
  getChangeItem,
  getCompareRun,
  listCompareRunChangeItems,
  listProjectRequirements,
  listProjectTestCases,
  suggestTraceabilityLinks
} from "../lib/api";
import {
  buildChangeHeadline,
  buildCompareRunPath,
  formatCompareRunCode,
  formatReviewStatus,
  resolveSelectedChangeId
} from "../lib/compareWorkspace";

export function TraceabilityImpactPage() {
  const { logout, token } = useAuth();
  const { setActiveProject } = useOptionalActiveProject();
  const { compareRunId: rawCompareRunId } = useParams();
  const compareRunId = decodeId(rawCompareRunId);
  const [searchParams] = useSearchParams();
  const [compareRun, setCompareRun] = useState(null);
  const [changeItem, setChangeItem] = useState(null);
  const [projectRequirements, setProjectRequirements] = useState([]);
  const [projectTestCases, setProjectTestCases] = useState([]);
  const [selectedReqId, setSelectedReqId] = useState("");
  const [isLinking, setIsLinking] = useState(false);
  const [unlinkingId, setUnlinkingId] = useState(null);
  const [selectedMappingReqId, setSelectedMappingReqId] = useState("");
  const [selectedMappingTcId, setSelectedMappingTcId] = useState("");
  const [isMappingCreating, setIsMappingCreating] = useState(false);
  const [mappingDeletingKey, setMappingDeletingKey] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState("");
  const [aiSuggestions, setAiSuggestions] = useState([]);
  const [isSuggesting, setIsSuggesting] = useState(false);
  const [showSuggestions, setShowSuggestions] = useState(false);
  const [acceptingReqId, setAcceptingReqId] = useState(null);
  const activeChangeIdRef = useRef(null);
  activeChangeIdRef.current = changeItem?.id ?? null;
  const suggestAbortRef = useRef(null);

  useEffect(() => {
    suggestAbortRef.current?.abort();
    suggestAbortRef.current = null;
    setAiSuggestions([]);
    setShowSuggestions(false);
    setIsSuggesting(false);
    setAcceptingReqId(null);
    return () => {
      suggestAbortRef.current?.abort();
      suggestAbortRef.current = null;
    };
  }, [changeItem?.id]);

  useEffect(() => {
    let isCurrent = true;
    async function loadImpactWorkspace() {
      setIsLoading(true); setError("");
      setAiSuggestions([]);
      setShowSuggestions(false);
      setAcceptingReqId(null);
      if (!Number.isInteger(compareRunId) || compareRunId <= 0) {
        setIsLoading(false);
        setError("Invalid comparison run ID format.");
        return;
      }
      try {
        const [crPayload, queuePayload] = await Promise.all([
          getCompareRun(token, compareRunId),
          listCompareRunChangeItems(token, compareRunId)
        ]);
        const selectedChangeId = resolveSelectedChangeId(crPayload, queuePayload, decodeId(searchParams.get("change")));
        const ciPayload = selectedChangeId ? await getChangeItem(token, selectedChangeId) : null;
        const projectId = crPayload?.document?.project_id;
        const [reqs, tcs] = projectId
          ? await Promise.all([listProjectRequirements(token, projectId), listProjectTestCases(token, projectId)])
          : [[], []];
        if (!isCurrent) return;
        setCompareRun(crPayload); setChangeItem(ciPayload);
        if (projectId) {
          setActiveProject({ id: projectId, name: crPayload?.document?.project_name });
        }
        setProjectRequirements(reqs); setProjectTestCases(tcs);
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) { logout(); return; }
        if (isCurrent) setError(e.message);
      } finally {
        if (isCurrent) setIsLoading(false);
      }
    }
    void loadImpactWorkspace();
    return () => { isCurrent = false; };
  }, [compareRunId, logout, searchParams, token]);

  const handleMutationError = (error, fallbackMessage) => {
    if (error instanceof ApiError && error.status === 401) {
      logout();
      return true;
    }
    setError(error instanceof ApiError ? error.message : fallbackMessage);
    return false;
  };

  const handleLinkRequirement = async () => {
    if (!selectedReqId || !changeItem) return;
    const linkedReqId = selectedReqId;
    setIsLinking(true); setError("");
    try {
      const updated = await createRequirementLink(token, changeItem.id, linkedReqId);
      setChangeItem(updated);
      setAiSuggestions(prev => prev.filter(s => String(s.requirement_id) !== String(linkedReqId)));
      setSelectedReqId("");
    } catch (e) { handleMutationError(e, "Unable to link this obligation. Please try again."); }
    finally { setIsLinking(false); }
  };

  const handleUnlinkRequirement = async (reqId) => {
    if (!changeItem) return;
    setUnlinkingId(reqId); setError("");
    try {
      const updated = await deleteRequirementLink(token, changeItem.id, reqId);
      setChangeItem(updated);
      if (String(selectedMappingReqId) === String(reqId)) {
        setSelectedMappingReqId("");
        setSelectedMappingTcId("");
      }
    } catch (e) { handleMutationError(e, "Unable to unlink this obligation. Please try again."); }
    finally { setUnlinkingId(null); }
  };

  const handleSuggestLinks = async () => {
    if (!changeItem) return;
    suggestAbortRef.current?.abort();
    const controller = new AbortController();
    suggestAbortRef.current = controller;
    const targetChangeId = changeItem.id;
    setIsSuggesting(true); setError(""); setShowSuggestions(true);
    try {
      const result = await suggestTraceabilityLinks(token, targetChangeId, {
        signal: controller.signal,
      });
      if (controller.signal.aborted || activeChangeIdRef.current !== targetChangeId) return;
      // Filter out already-linked requirements
      const alreadyLinked = new Set((changeItem.linked_requirements ?? []).map(r => r.requirement_id));
      const fresh = (result.suggestions ?? []).filter(s => !alreadyLinked.has(s.requirement_id));
      setAiSuggestions(fresh);
      if (fresh.length === 0 && !result.error_message) setError("AI found no new obligation matches above 30% confidence.");
      if (result.error_message) setError(`AI error: ${result.error_message}`);
    } catch (e) {
      if (e?.name === "AbortError" || controller.signal.aborted || activeChangeIdRef.current !== targetChangeId) return;
      const didLogout = handleMutationError(e, "Unable to suggest links right now. Please try again.");
      if (!didLogout) setShowSuggestions(false);
    }
    finally {
      if (suggestAbortRef.current === controller) {
        suggestAbortRef.current = null;
      }
      if (!controller.signal.aborted && activeChangeIdRef.current === targetChangeId) setIsSuggesting(false);
    }
  };

  const handleAcceptSuggestion = async (suggestion) => {
    if (!changeItem) return;
    setAcceptingReqId(suggestion.requirement_id); setError("");
    try {
      if (!suggestion.suggestion_token) {
        throw new ApiError("Missing AI suggestion token", 400);
      }
      const updated = await acceptTraceabilitySuggestion(
        token,
        changeItem.id,
        suggestion.requirement_id,
        suggestion.suggestion_token
      );
      setChangeItem(updated);
      setAiSuggestions(prev => prev.filter(s => s.requirement_id !== suggestion.requirement_id));
    } catch (e) { handleMutationError(e, "Unable to accept this suggestion. Please try again."); }
    finally { setAcceptingReqId(null); }
  };

  const handleDismissSuggestion = (reqId) => {
    setAiSuggestions(prev => prev.filter(s => s.requirement_id !== reqId));
  };

  const handleCreateMapping = async () => {
    if (!selectedMappingReqId || !selectedMappingTcId || !selectedRequirement) return;
    setIsMappingCreating(true); setError("");
    try {
      await createRequirementTestCaseMapping(token, selectedMappingReqId, selectedMappingTcId);
      if (changeItem) { const r = await getChangeItem(token, changeItem.id); setChangeItem(r); }
      setSelectedMappingTcId("");
    } catch (e) { handleMutationError(e, "Unable to create this mapping. Please try again."); }
    finally { setIsMappingCreating(false); }
  };

  const handleDeleteMapping = async (reqId, tcId) => {
    const key = `${reqId}-${tcId}`; setMappingDeletingKey(key); setError("");
    try {
      await deleteRequirementTestCaseMapping(token, reqId, tcId);
      if (changeItem) { const r = await getChangeItem(token, changeItem.id); setChangeItem(r); }
    } catch (e) { handleMutationError(e, "Unable to delete this mapping. Please try again."); }
    finally { setMappingDeletingKey(null); }
  };

  const projectRole = useProjectRole(compareRun?.document?.project_id);
  const canEditContent = !projectRole || canEditProjectContent(projectRole);
  const comparePath = buildCompareRunPath(compareRunId, "", changeItem?.id);
  const summaryPath = buildCompareRunPath(compareRunId, "/summary", changeItem?.id);
  const linkedReqs = (changeItem?.linked_requirements ?? []);
  const linkedReqIds = linkedReqs.map(r => r.requirement_id);
  const availableReqs = projectRequirements.filter(r => !linkedReqIds.includes(r.id));
  const selectedRequirement = linkedReqs.find(r => String(r.requirement_id) === selectedMappingReqId);
  const selectedRequirementMappedTestIds = new Set((selectedRequirement?.mapped_test_cases ?? []).map(tc => tc.test_case_id));
  const linkedRequirementCount = linkedReqs.length;
  const impactedTestCount = changeItem?.impacted_tests?.length ?? 0;

  /* Word-level diff for mini context panel */
  const diffParts = useMemo(() => {
    return computeWordDiff(changeItem?.old_content, changeItem?.new_content);
  }, [changeItem?.id, changeItem?.old_content, changeItem?.new_content]);

  const CT_CFG = {
    added: ["#EAF1FB", "#1D5FBF", "#1D5FBF", "+"],
    removed: ["#FFEDEA", "#C4242A", "#C4242A", "−"],
    modified: ["#EEEEEE", "#0A0A0A", "#3D3D3D", "~"],
  };

  return (
    <div className="ws-root" style={{ display: "flex", flexDirection: "column", overflow: "hidden", width: "100%", height: "calc(100vh - 52px)", background: "#F8F8F8", color: "#0A0A0A", fontFamily: "inherit", position: "relative" }}>

      {/* ── Global Styles ─────────────────────────────────────── */}
      <style>{`
        @keyframes tiSpin { to { transform:rotate(360deg); } }
        @keyframes tiFade { from { opacity:0; transform:translateY(6px); } to { opacity:1; transform:translateY(0); } }
        .ti-fade { animation: tiFade 220ms ease-out both; }
        .ti-card { background:#fff; border:1px solid #E6E6E6; border-radius:10px; }
        .ti-label { font-size: 13px; font-weight: 600; letter-spacing: 0; color:#6B6B6B; }
        .ti-req-row { display:flex; align-items:center; gap:8px; padding:8px 10px; border-radius:7px; border:1px solid #E6E6E6; background:#fff; transition: background-color 150ms ease, border-color 150ms ease, color 150ms ease; }
        .ti-req-row:hover { border-color:#3D3D3D; background:#F8F8F8; }
        .ti-tc-row { display:flex; align-items:center; justify-content:space-between; padding:6px 8px; border-radius:6px; border:1px solid #E6E6E6; background:#fff; }
        .ti-del-btn { opacity:0; padding:3px; border-radius:4px; border:none; background:transparent; cursor:pointer; color:#6B6B6B; transition: background-color 150ms ease, border-color 150ms ease, color 150ms ease; }
        .ti-req-row:hover .ti-del-btn, .ti-tc-row:hover .ti-del-btn { opacity:1; }
        .ti-del-btn:hover { color:#C4242A; background:rgba(246,70,93,0.1); }
        .ti-del-btn:focus-visible { opacity:1; outline:2px solid #0A0A0A; outline-offset:2px; }
        .ti-chain-arrow { display:flex; flex-direction:column; align-items:center; justify-content:center; gap:2px; color:#6B6B6B; flex-shrink:0; }
        .ti-node { flex:1; display:flex; flex-direction:column; min-height:0; }
        .ti-select { width:100%; padding:6px 10px; border-radius:7px; border:1px solid #E6E6E6; background:#F8F8F8; color:#0A0A0A; font-size: 13px; outline:none; transition:border-color 150ms; }
        .ti-select:focus { border-color:#0A0A0A; }
        .ti-btn-primary { display:flex; align-items:center; justify-content:center; gap:5px; padding:8px 16px; border-radius:50px; background:#141414; color:#FFFFFF; border:none; font-size: 13px; font-weight: 600; cursor:pointer; transition: background-color 150ms ease, border-color 150ms ease, color 150ms ease; }
        .ti-btn-primary:hover:not(:disabled) { background:#2E2E2E; transform:translateY(-1px); }
        .ti-btn-primary:disabled { opacity:0.4; cursor:not-allowed; }
        .ti-diff-old mark { background:var(--del-bg); color:var(--del); text-decoration:line-through; text-decoration-thickness:1px; font-weight:inherit; border-radius:2px; padding:0 1px; }
        .ti-diff-new mark { background:var(--ins-bg); color:var(--ins); text-decoration:underline; text-decoration-thickness:1px; text-underline-offset:3px; font-weight:inherit; border-radius:2px; padding:0 1px; }
      `}</style>

      {/* ── TOP BAR ───────────────────────────────────────────── */}
      <div role="region" aria-label="Impact command" className="ws-toolbar" style={{ flexShrink: 0, height: "52px", borderBottom: "1px solid #E6E6E6", background: "#fff", display: "flex", alignItems: "center", padding: "0 20px", gap: "12px", zIndex: 10 }}>

        {/* Back */}
        <Link to={comparePath} style={{ display: "flex", alignItems: "center", gap: "5px", padding: "5px 12px", borderRadius: "7px", border: "1px solid #E6E6E6", background: "#fff", color: "#3D3D3D", fontSize: "13px", fontWeight: 600, textDecoration: "none", transition: "background-color 150ms ease, border-color 150ms ease, color 150ms ease", flexShrink: 0 }}
          onMouseEnter={e => { e.currentTarget.style.background = "#F8F8F8"; }}
          onMouseLeave={e => { e.currentTarget.style.background = "#fff"; }}>
          <ArrowLeft size={13} /> Back
        </Link>

        {/* Divider */}
        <div style={{ width: "1px", height: "20px", background: "#F3F3F3", flexShrink: 0 }} />

        {/* Title + badges */}
        <div className="ws-title" style={{ flex: 1, display: "flex", alignItems: "center", gap: "8px", minWidth: 0, overflow: "hidden" }}>
          <span style={{ fontSize: "13px", fontWeight: 600, color: "#6B6B6B", textTransform: "", flexShrink: 0 }}>Traceability</span>
          <ChevronRight size={12} style={{ color: "#6B6B6B", flexShrink: 0 }} />
          {changeItem ? (
            <>
              <h1 style={{ fontSize: "16px", fontWeight: 600, color: "#0A0A0A", margin: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                {buildChangeHeadline(changeItem)}
              </h1>
              {(() => {
                const ct = changeItem.change_type || "modified";
                const [bg, , col] = CT_CFG[ct] || CT_CFG.modified;
                return <span style={{ fontSize: "13px", fontWeight: 600, padding: "2px 7px", borderRadius: "4px", background: bg, color: col, textTransform: "", flexShrink: 0 }}>{ct}</span>;
              })()}
              {compareRun && <span style={{ fontSize: "13px", fontWeight: 600, padding: "2px 6px", borderRadius: "4px", background: "#F8F8F8", color: "#6B6B6B", border: "1px solid #E6E6E6", flexShrink: 0 }}>{formatCompareRunCode(compareRun.id)}</span>}
            </>
          ) : (
            <span style={{ fontSize: "14px", color: "#6B6B6B" }}>Impact Analysis</span>
          )}
        </div>

        {/* Metric pills */}
        <div style={{ display: "flex", gap: "8px", flexShrink: 0 }}>
          {[
            [linkedRequirementCount, "Obligations", "#EEEEEE", "#3D3D3D", Database],
            [impactedTestCount, "Checks", "#EEEEEE", "#3D3D3D", GitCommit],
          ].map(([n, lbl, bg, col, Icon]) => (
            <div key={lbl} style={{ display: "flex", alignItems: "center", gap: "5px", padding: "4px 12px", borderRadius: "20px", background: bg, border: `1px solid ${col}44` }}>
              <Icon size={12} style={{ color: col }} />
              <span style={{ fontSize: "18px", fontWeight: 600, color: "#0A0A0A", lineHeight: 1, fontVariantNumeric: "tabular-nums" }}>{n}</span>
              <span style={{ fontSize: "13px", fontWeight: 600, color: col, textTransform: "", }}>{lbl}</span>
            </div>
          ))}
        </div>

        {/* Divider */}
        <div style={{ width: "1px", height: "20px", background: "#F3F3F3", flexShrink: 0 }} />

        {/* Export */}
        <Link to={summaryPath} style={{ display: "flex", alignItems: "center", gap: "5px", padding: "6px 14px", borderRadius: "7px", background: "#141414", color: "#FFFFFF", fontSize: "13px", fontWeight: 600, textDecoration: "none", boxShadow: "0 2px 6px rgba(0,0,0,0)", transition: "background-color 150ms ease, border-color 150ms ease, color 150ms ease", flexShrink: 0 }}
          onMouseEnter={e => { e.currentTarget.style.transform = "translateY(-1px)"; e.currentTarget.style.boxShadow = "0 4px 12px rgba(0,0,0,0)"; }}
          onMouseLeave={e => { e.currentTarget.style.transform = ""; e.currentTarget.style.boxShadow = "0 2px 6px rgba(0,0,0,0)"; }}>
          <Sparkles size={12} /> Summary / Export
        </Link>
      </div>

      {/* ── ERROR / FEEDBACK — Toast notifications ────────────── */}
      {error && <Toast message={error} type="error" onClose={() => setError("")} />}

      {!canEditContent && (
        <p
          role="note"
          style={{ flexShrink: 0, margin: 0, padding: "8px 20px", fontSize: "13px", color: "#3D3D3D", background: "#F8F8F8", borderBottom: "1px solid #E6E6E6" }}
        >
          You have <strong>{projectRole || "viewer"}</strong> access to this project. Only editors, admins, and owners can
          link obligations or manage compliance check mappings.
        </p>
      )}

      {/* ── MAIN 3-PANEL ─────────────────────────────────────── */}
      <div className="ws-panes" style={{ flex: 1, display: "flex", overflow: "hidden", padding: "16px", gap: "12px" }}>

        {/* LEFT — Diff Context ──────────────────────────────── */}
        <div className="ti-card ws-pane" style={{ width: "280px", flexShrink: 0, display: "flex", flexDirection: "column", overflow: "hidden" }}>
          {/* Header */}
          <div style={{ flexShrink: 0, padding: "10px 14px", borderBottom: "1px solid #E6E6E6", display: "flex", alignItems: "center", gap: "7px" }}>
            <FileDiff size={14} style={{ color: "#6B6B6B" }} />
            <h2 style={{ fontSize: "13px", fontWeight: 600, color: "#0A0A0A", margin: 0 }}>Change Context</h2>
          </div>

          {isLoading ? (
            <div style={{ flex: 1, display: "flex", alignItems: "center", justifyContent: "center" }}>
              <div style={{ width: "20px", height: "20px", borderRadius: "50%", border: "2px solid #E6E6E6", borderTopColor: "#0A0A0A", animation: "tiSpin 0.8s linear infinite" }} />
            </div>
          ) : changeItem ? (
            <>
              {/* Meta */}
              <div style={{ flexShrink: 0, padding: "10px 14px", borderBottom: "1px solid #E6E6E6", display: "flex", flexDirection: "column", gap: "8px" }}>
                {[
                  { icon: FileCode, label: "Section", text: changeItem.section_title || changeItem.surface_key },
                  { icon: Activity, label: "Status", text: formatReviewStatus(changeItem.review_status) },
                ].map(({ icon: Icon, label, text }) => (
                  <div key={label} style={{ display: "flex", alignItems: "flex-start", gap: "7px" }}>
                    <Icon size={13} style={{ color: "#6B6B6B", marginTop: "1px", flexShrink: 0 }} />
                    <div>
                      <div className="ti-label">{label}</div>
                      <div style={{ fontSize: "13px", color: "#0A0A0A", fontWeight: 600, marginTop: "1px" }}>{text}</div>
                    </div>
                  </div>
                ))}
              </div>

              {/* Mini Diff OLD */}
              <div style={{ flexShrink: 0, padding: "8px 14px", borderBottom: "1px solid #E6E6E6", background: "#FFFFFF" }}>
                <div style={{ display: "flex", alignItems: "center", gap: "5px", marginBottom: "5px" }}>
                  <span style={{ width: "6px", height: "6px", borderRadius: "50%", background: "#C4242A", flexShrink: 0, display: "block" }} />
                  <span className="ti-label" title={compareRun?.source_version?.version_label ?? 'v1'} style={{ color: "#0A0A0A", maxWidth: '120px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', display: 'inline-block' }}>Original · {compareRun?.source_version?.version_label ?? "v1"}</span>
                </div>
                <div className="ti-diff-old" style={{ fontFamily: "inherit", fontSize: "14px", lineHeight: 1.7, color: "#0A0A0A", whiteSpace: "pre-wrap", wordBreak: "break-word", maxHeight: "90px", overflowY: "auto" }}>
                  {diffParts.length === 0
                    ? <span style={{ color: "#6B6B6B", fontStyle: "italic" }}>No content</span>
                    : diffParts.filter(p => !p.added).map((part, i) =>
                      part.removed
                        ? <mark key={i}>{part.value}</mark>
                        : <span key={i}>{part.value}</span>
                    )}
                </div>
              </div>

              {/* Mini Diff NEW */}
              <div style={{ flex: 1, overflowY: "auto", padding: "8px 14px", background: "#FFFFFF" }}>
                <div style={{ display: "flex", alignItems: "center", gap: "5px", marginBottom: "5px" }}>
                  <span style={{ width: "6px", height: "6px", borderRadius: "50%", background: "#1D5FBF", flexShrink: 0, display: "block" }} />
                  <span className="ti-label" title={compareRun?.target_version?.version_label ?? 'v2'} style={{ color: "#0A0A0A", maxWidth: '120px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', display: 'inline-block' }}>Revised · {compareRun?.target_version?.version_label ?? "v2"}</span>
                </div>
                <div className="ti-diff-new" style={{ fontFamily: "inherit", fontSize: "14px", lineHeight: 1.7, color: "#0A0A0A", whiteSpace: "pre-wrap", wordBreak: "break-word" }}>
                  {diffParts.length === 0
                    ? <span style={{ color: "#6B6B6B", fontStyle: "italic" }}>No content</span>
                    : diffParts.filter(p => !p.removed).map((part, i) =>
                      part.added
                        ? <mark key={i}>{part.value}</mark>
                        : <span key={i}>{part.value}</span>
                    )}
                </div>
              </div>
            </>
          ) : (
            <div style={{ flex: 1, display: "flex", alignItems: "center", justifyContent: "center", padding: "20px", textAlign: "center" }}>
              <p style={{ fontSize: "13px", color: "#6B6B6B" }}>No change selected.</p>
            </div>
          )}
        </div>

        {/* CENTER — Impact Chain ────────────────────────────── */}
        <div className="ti-card ws-pane ws-pane-main" style={{ flex: 1, display: "flex", flexDirection: "column", overflow: "hidden", minWidth: 0 }}>
          {/* Header */}
          <div style={{ flexShrink: 0, padding: "10px 16px", borderBottom: "1px solid #E6E6E6", display: "flex", alignItems: "center", justifyContent: "space-between" }}>
            <div style={{ display: "flex", alignItems: "center", gap: "7px" }}>
              <GitCommit size={14} style={{ color: "#6B6B6B" }} />
              <h2 style={{ fontSize: "13px", fontWeight: 600, color: "#0A0A0A", margin: 0 }}>Impact Chain</h2>
            </div>
            <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
              <span style={{ fontSize: "13px", fontWeight: 600, padding: "2px 9px", borderRadius: "20px", background: "#EEEEEE", color: "#3D3D3D", border: "1px solid #E6E6E6" }}>{linkedRequirementCount} obligations</span>
              <ArrowRight size={12} style={{ color: "#6B6B6B" }} />
              <span style={{ fontSize: "13px", fontWeight: 600, padding: "2px 9px", borderRadius: "20px", background: "#EEEEEE", color: "#3D3D3D", border: "1px solid #E6E6E6" }}>{impactedTestCount} checks</span>
              {canEditContent && changeItem && (
                <button
                  type="button"
                  onClick={handleSuggestLinks}
                  disabled={isSuggesting || !changeItem}
                  style={{ display: "flex", alignItems: "center", gap: "5px", padding: "5px 14px", borderRadius: "6px", background: isSuggesting ? "#F8F8F8" : "#fff", border: "1px solid #0A0A0A", color: "#3D3D3D", fontSize: "13px", fontWeight: 600, cursor: isSuggesting ? "not-allowed" : "pointer", transition: "background-color 150ms ease, border-color 150ms ease, color 150ms ease", opacity: isSuggesting ? 0.7 : 1, boxShadow: "none" }}
                  title="Ask AI to suggest obligation links for this change"
                >
                  {isSuggesting
                    ? <><div style={{ width: "10px", height: "10px", borderRadius: "50%", border: "2px solid #E6E6E6", borderTopColor: "#0A0A0A", animation: "tiSpin 0.8s linear infinite" }} />Analyzing…</>
                    : <><Sparkles size={11} style={{ color: "#0A0A0A" }} />Suggest Links</>}
                </button>
              )}
            </div>
          </div>

          {/* AI Suggestion Panel */}
          {canEditContent && showSuggestions && (
            <div style={{ flexShrink: 0, borderBottom: "1px solid #E6E6E6", borderLeft: "3px solid #0A0A0A", background: "#F8F8F8", padding: "12px 16px", animation: "tiFade 220ms ease-out both" }}>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: "10px" }}>
                <div style={{ display: "flex", alignItems: "center", gap: "6px" }}>
                  <Sparkles size={13} style={{ color: "#0A0A0A" }} />
                  <span style={{ fontSize: "13px", fontWeight: 600, color: "#0A0A0A" }}>AI Suggested Links</span>
                  {aiSuggestions.length > 0 && (
                    <span style={{ fontSize: "13px", fontWeight: 600, background: "#EEEEEE", color: "#3D3D3D", padding: "1px 7px", borderRadius: "20px", border: "1px solid #E6E6E6" }}>{aiSuggestions.length} found</span>
                  )}
                </div>
                <button type="button" aria-label="Close AI suggestions" onClick={() => { setShowSuggestions(false); setAiSuggestions([]); }}
                  style={{ fontSize: "13px", color: "#6B6B6B", background: "transparent", border: "none", cursor: "pointer", padding: "2px 6px", borderRadius: "4px", transition: "color 120ms" }}
                  onMouseEnter={e => { e.currentTarget.style.color = "#C4242A"; }}
                  onMouseLeave={e => { e.currentTarget.style.color = "#6B6B6B"; }}
                >Close</button>
              </div>
              {isSuggesting ? (
                <div style={{ display: "flex", alignItems: "center", gap: "8px", padding: "12px", color: "#6B6B6B", fontSize: "13px" }}>
                  <div style={{ width: "14px", height: "14px", borderRadius: "50%", border: "2px solid #E6E6E6", borderTopColor: "#0A0A0A", animation: "tiSpin 0.8s linear infinite" }} />
                  Analyzing clause change against project obligations…
                </div>
              ) : aiSuggestions.length === 0 ? (
                <div style={{ padding: "12px", color: "#6B6B6B", fontSize: "13px", textAlign: "center" }}>No suggestions above 30% confidence threshold.</div>
              ) : (
                <div style={{ display: "flex", flexDirection: "column", gap: "8px", maxHeight: "240px", overflowY: "auto" }}>
                  {aiSuggestions.map(s => {
                    const pct = Math.round(s.confidence * 100);
                    const barColor = pct >= 80 ? "#2E7D32" : pct >= 50 ? "#0A0A0A" : "#6B6B6B";
                    const relevanceLabel = { directly_affected: "Direct", indirectly_affected: "Indirect", related: "Related" }[s.relevance_type] ?? s.relevance_type;
                    return (
                      <div key={s.requirement_id} style={{ background: "#fff", border: "1px solid #E6E6E6", borderRadius: "8px", padding: "10px 12px", display: "flex", gap: "10px", alignItems: "flex-start", flexShrink: 0, borderLeft: "3px solid #0A0A0A", boxShadow: "none" }}>
                        <div style={{ flex: 1, minWidth: 0 }}>
                          <div style={{ display: "flex", alignItems: "center", gap: "6px", marginBottom: "4px", flexWrap: "wrap" }}>
                            <span style={{ fontSize: "13px", fontWeight: 600, color: "#3D3D3D" }}>{s.requirement_code}</span>
                            <span style={{ fontSize: "13px", fontWeight: 600, padding: "1px 6px", borderRadius: "4px", background: `${barColor}15`, color: barColor, border: `1px solid ${barColor}33` }}>{relevanceLabel}</span>
                            <span style={{ marginLeft: "auto", fontSize: "13px", fontWeight: 600, color: barColor }}>{pct}%</span>
                          </div>
                          {/* Confidence bar */}
                          <div style={{ height: "3px", background: "#F3F3F3", borderRadius: "2px", marginBottom: "6px" }}>
                            <div style={{ height: "100%", width: `${pct}%`, background: barColor, borderRadius: "2px", transition: "width 600ms ease" }} />
                          </div>
                          <div style={{ fontSize: "13px", color: "#3D3D3D", fontWeight: 600, marginBottom: "3px", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{s.title}</div>
                          {s.rationale && <div style={{ fontSize: "13px", color: "#6B6B6B", lineHeight: 1.5 }}>{s.rationale}</div>}
                        </div>
                        <div style={{ display: "flex", flexDirection: "column", gap: "5px", flexShrink: 0 }}>
                          <button type="button"
                            aria-label={`Link AI suggestion ${s.requirement_code}`}
                            disabled={acceptingReqId === s.requirement_id}
                            onClick={() => handleAcceptSuggestion(s)}
                            style={{ padding: "4px 12px", borderRadius: "6px", background: "#141414", color: "#FFFFFF", border: "none", fontSize: "13px", fontWeight: 600, cursor: acceptingReqId === s.requirement_id ? "not-allowed" : "pointer", opacity: acceptingReqId === s.requirement_id ? 0.6 : 1, transition: "background-color 150ms ease, border-color 150ms ease, color 150ms ease", boxShadow: "none" }}
                          >
                            {acceptingReqId === s.requirement_id ? "…" : "Link"}
                          </button>
                          <button type="button"
                            aria-label={`Dismiss AI suggestion ${s.requirement_code}`}
                            onClick={() => handleDismissSuggestion(s.requirement_id)}
                            style={{ padding: "4px 12px", borderRadius: "6px", background: "#fff", color: "#6B6B6B", border: "1px solid #E6E6E6", fontSize: "13px", fontWeight: 600, cursor: "pointer", transition: "background-color 150ms ease, border-color 150ms ease, color 150ms ease" }}
                          >Dismiss</button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}

          {/* Chain content */}
          <div style={{ flex: 1, overflowY: "auto", padding: "16px", display: "flex", gap: "12px" }}>

            {/* Obligations column */}
            <div className="ti-node">
              <div style={{ display: "flex", alignItems: "center", gap: "6px", marginBottom: "10px" }}>
                <Database size={13} style={{ color: "#0A0A0A" }} />
                <span className="ti-label">Linked Obligations</span>
                <span style={{ marginLeft: "auto", fontSize: "13px", fontWeight: 600, background: "#EEEEEE", color: "#3D3D3D", padding: "1px 7px", borderRadius: "20px", border: "1px solid #E6E6E6" }}>{linkedRequirementCount}</span>
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: "6px", flex: 1 }}>
                {linkedReqs.length ? linkedReqs.map(req => (
                  <div key={req.requirement_id} className="ti-req-row" style={{ flexShrink: 0 }}>
                    <Database size={12} style={{ color: "#0A0A0A", flexShrink: 0 }} />
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ display: "flex", alignItems: "center", gap: "6px" }}>
                        <span style={{ fontSize: "13px", fontWeight: 600, color: "#3D3D3D" }}>{req.requirement_code}</span>
                        {req.link_type === "ai_suggested" && (
                          <span style={{ fontSize: "13px", fontWeight: 600, padding: "1px 5px", borderRadius: "10px", background: "#EEEEEE", color: "#3D3D3D", border: "1px solid #E6E6E6", textTransform: "" }}>AI</span>
                        )}
                      </div>
                      <div style={{ fontSize: "13px", color: "#3D3D3D", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{req.title}</div>
                      {req.mapped_test_cases?.length > 0 && (
                        <div style={{ marginTop: "3px", display: "flex", gap: "3px", flexWrap: "wrap" }}>
                          {req.mapped_test_cases.map(tc => (
                            <span key={tc.test_case_id} style={{ fontSize: "13px", fontWeight: 600, padding: "1px 5px", borderRadius: "4px", background: "#EEEEEE", color: "#3D3D3D", border: "1px solid #E6E6E6" }}>
                              {tc.test_case_code}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                    {canEditContent && (
                      <button type="button" className="ti-del-btn"
                        aria-label={`Unlink ${req.requirement_code}`}
                        disabled={unlinkingId === req.requirement_id}
                        onClick={() => handleUnlinkRequirement(req.requirement_id)}
                        title={`Unlink ${req.requirement_code}`}>
                        {unlinkingId === req.requirement_id
                          ? <div style={{ width: "11px", height: "11px", borderRadius: "50%", border: "2px solid #E6E6E6", borderTopColor: "#C4242A", animation: "tiSpin 0.8s linear infinite" }} />
                          : <Trash2 size={12} />}
                      </button>
                    )}
                  </div>
                )) : (
                  <div style={{ flex: 1, display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", gap: "12px", padding: "32px 24px", border: "1px dashed #E6E6E6", borderRadius: "10px", background: "#F8F8F8" }}>
                    <div style={{ width: "48px", height: "48px", borderRadius: "12px", background: "#EEEEEE", display: "flex", alignItems: "center", justifyContent: "center" }}>
                      <Database size={24} style={{ color: "#0A0A0A" }} />
                    </div>
                    <p style={{ fontSize: "14px", fontWeight: 600, color: "#6B6B6B", textAlign: "center", lineHeight: 1.5, margin: 0 }}>No obligations linked yet</p>
                    <p style={{ fontSize: "13px", color: "#6B6B6B", textAlign: "center", margin: 0 }}>Use the Action Console on the right to link your first obligation.</p>
                  </div>
                )}
              </div>
            </div>

            {/* Arrow — hidden when both sides are empty */}
            {(linkedReqs.length > 0 || impactedTestCount > 0) && (
              <div className="ti-chain-arrow" style={{ width: "28px" }}>
                <div style={{ flex: 1, width: "2px", background: "#E6E6E6", borderRadius: "1px" }} />
                <ArrowRight size={16} style={{ color: "#0A0A0A" }} />
                <div style={{ flex: 1, width: "2px", background: "#E6E6E6", borderRadius: "1px" }} />
                <ArrowRight size={16} style={{ color: "#3D3D3D" }} />
                <div style={{ flex: 1, width: "2px", background: "#E6E6E6", borderRadius: "1px" }} />
              </div>
            )}

            {/* Test Checks column */}
            <div className="ti-node">
              <div style={{ display: "flex", alignItems: "center", gap: "6px", marginBottom: "10px" }}>
                <TestTubeDiagonal size={13} style={{ color: "#3D3D3D" }} />
                <span className="ti-label">Impacted Checks</span>
                <span style={{ marginLeft: "auto", fontSize: "13px", fontWeight: 600, background: "#EEEEEE", color: "#3D3D3D", padding: "1px 7px", borderRadius: "20px", border: "1px solid #E6E6E6" }}>{impactedTestCount}</span>
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: "6px", flex: 1 }}>
                {changeItem?.impacted_tests?.length ? changeItem.impacted_tests.map(tc => (
                  <div key={tc.test_case_id} className="ti-req-row" style={{ cursor: "default", flexShrink: 0 }}>
                    <TestTubeDiagonal size={12} style={{ color: "#3D3D3D", flexShrink: 0 }} />
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ fontSize: "13px", fontWeight: 600, color: "#3D3D3D" }}>{tc.test_case_code}</div>
                      <div style={{ fontSize: "13px", color: "#3D3D3D", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{tc.title}</div>
                    </div>
                    <span style={{ fontSize: "13px", fontWeight: 600, padding: "1px 6px", borderRadius: "4px", background: "#EEEEEE", color: "#3D3D3D", border: "1px solid #E6E6E6", flexShrink: 0 }}>
                      {tc.priority || "–"}
                    </span>
                  </div>
                )) : (
                  <div style={{ flex: 1, display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", gap: "12px", padding: "32px 24px", border: "1px dashed #E6E6E6", borderRadius: "10px", background: "#F8F8F8" }}>
                    <div style={{ width: "48px", height: "48px", borderRadius: "12px", background: "#EEEEEE", display: "flex", alignItems: "center", justifyContent: "center" }}>
                      <TestTubeDiagonal size={24} style={{ color: "#3D3D3D" }} />
                    </div>
                    <p style={{ fontSize: "14px", fontWeight: 600, color: "#6B6B6B", textAlign: "center", lineHeight: 1.5, margin: 0 }}>No impacted checks yet</p>
                    <p style={{ fontSize: "13px", color: "#6B6B6B", textAlign: "center", margin: 0 }}>Link obligations first — checks will appear automatically.</p>
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>

        {/* RIGHT — Action Console ───────────────────────────── */}
        <div className="ws-pane" style={{ width: "360px", flexShrink: 0, display: "flex", flexDirection: "column", gap: "12px", overflowY: "auto" }}>

          {/* Link Obligation card */}
          {canEditContent && (
            <div className="ti-card" style={{ flexShrink: 0, padding: "14px" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "7px", marginBottom: "12px" }}>
                <LinkIcon size={13} style={{ color: "#0A0A0A" }} />
                <span style={{ fontSize: "13px", fontWeight: 600, color: "#0A0A0A" }}>Link Obligation</span>
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
                <div>
                  <div className="ti-label" style={{ marginBottom: "4px", display: "flex", alignItems: "center", gap: "4px" }}><Database size={9} /> Obligation</div>
                  <select className="ti-select" aria-label="Obligation to link" value={selectedReqId} onChange={e => setSelectedReqId(e.target.value)}>
                    <option value="">{isLoading ? "Loading…" : availableReqs.length ? "Select an Obligation" : "All obligations linked"}</option>
                    {availableReqs.map(req => (
                      <option key={req.id} value={req.id}>{req.requirement_code}: {req.title}</option>
                    ))}
                  </select>
                </div>
                <button type="button" className="ti-btn-primary" style={{ width: "100%" }}
                  disabled={!selectedReqId || isLinking || isLoading}
                  onClick={handleLinkRequirement}>
                  {isLinking
                    ? <><div style={{ width: "11px", height: "11px", borderRadius: "50%", border: "2px solid rgba(30,32,38,0.2)", borderTopColor: "#0A0A0A", animation: "tiSpin 0.8s linear infinite" }} /> Linking…</>
                    : <><LinkIcon size={13} /> Link Obligation</>}
                </button>
              </div>
            </div>
          )}

          {/* Mapping Console card */}
          {canEditContent && (
            <div className="ti-card" style={{ flexShrink: 0, padding: "14px" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "7px", marginBottom: "12px" }}>
                <GitCommit size={13} style={{ color: "#3D3D3D" }} />
                <h2 style={{ fontSize: "13px", fontWeight: 600, color: "#0A0A0A", margin: 0 }}>Mapping Console</h2>
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
                <div>
                  <div className="ti-label" style={{ marginBottom: "4px", display: "flex", alignItems: "center", gap: "4px" }}><Database size={9} /> Linked Obligation</div>
                  <select className="ti-select" value={selectedMappingReqId}
                    aria-label="Linked obligation for mapping"
                    onChange={e => { setSelectedMappingReqId(e.target.value); setSelectedMappingTcId(""); }}>
                    <option value="">Select Obligation</option>
                    {linkedReqs.map(req => (
                      <option key={req.requirement_id} value={req.requirement_id}>{req.requirement_code}: {req.title}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <div className="ti-label" style={{ marginBottom: "4px", display: "flex", alignItems: "center", gap: "4px" }}><TestTubeDiagonal size={9} /> Compliance Check</div>
                  <select className="ti-select" value={selectedMappingTcId}
                    aria-label="Compliance check to map"
                    disabled={!selectedMappingReqId}
                    onChange={e => setSelectedMappingTcId(e.target.value)}>
                    <option value="">{selectedMappingReqId ? "Select a Check" : "Select obligation first"}</option>
                    {projectTestCases.map(tc => {
                      const mapped = selectedRequirementMappedTestIds.has(tc.id);
                      return <option key={tc.id} value={tc.id} disabled={mapped}>{tc.test_case_code}: {tc.title}{mapped ? " (Mapped)" : ""}</option>;
                    })}
                  </select>
                </div>
                <button type="button" className="ti-btn-primary" style={{ width: "100%" }}
                  disabled={!selectedMappingReqId || !selectedMappingTcId || !selectedRequirement || isMappingCreating}
                  onClick={handleCreateMapping}>
                  {isMappingCreating
                    ? <><div style={{ width: "11px", height: "11px", borderRadius: "50%", border: "2px solid rgba(30,32,38,0.2)", borderTopColor: "#0A0A0A", animation: "tiSpin 0.8s linear infinite" }} /> Mapping…</>
                    : <><TestTubeDiagonal size={13} /> Create Mapping</>}
                </button>
              </div>
            </div>
          )}

          {/* Active Mappings card */}
          <div className="ti-card" style={{ flex: 1, minHeight: "100px", padding: "14px", display: "flex", flexDirection: "column" }}>
            <div style={{ display: "flex", alignItems: "center", gap: "7px", marginBottom: "12px", flexShrink: 0 }}>
              <Activity size={13} style={{ color: "#6B6B6B" }} />
              <span style={{ fontSize: "13px", fontWeight: 600, color: "#0A0A0A" }}>Active Mappings</span>
            </div>
            <div style={{ flex: 1, overflowY: "auto", display: "flex", flexDirection: "column", gap: "8px" }}>
              {linkedReqs.length ? linkedReqs.map(req => {
                const reqTests = req.mapped_test_cases ?? [];
                return (
                  <div key={req.requirement_id} style={{ borderRadius: "7px", border: "1px solid #E6E6E6", overflow: "hidden", flexShrink: 0, background: "#fff", display: "flex", flexDirection: "column" }}>
                    <div style={{ padding: "8px 10px", background: "#F8F8F8", borderBottom: reqTests.length ? "1px solid #E6E6E6" : "none", borderLeft: "3px solid #0A0A0A", display: "flex", alignItems: "center", gap: "6px" }}>
                      <Database size={12} style={{ color: "#0A0A0A", flexShrink: 0 }} />
                      <span style={{ fontSize: "13px", fontWeight: 600, color: "#0A0A0A", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{req.requirement_code}</span>
                      {req.link_type === "ai_suggested" && (
                        <span style={{ fontSize: "13px", fontWeight: 600, padding: "1px 5px", borderRadius: "10px", background: "#EEEEEE", color: "#3D3D3D", border: "1px solid #E6E6E6", textTransform: "", flexShrink: 0 }}>AI</span>
                      )}
                      <span style={{ fontSize: "13px", color: "#6B6B6B", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", flex: 1 }}>{req.title}</span>
                      <span style={{ fontSize: "13px", fontWeight: 600, background: "#F3F3F3", color: "#0A0A0A", padding: "1px 6px", borderRadius: "10px", flexShrink: 0 }}>{reqTests.length}</span>
                    </div>
                    {reqTests.length ? (
                      <div style={{ display: "flex", flexDirection: "column", gap: "4px", padding: "6px 8px" }}>
                        {reqTests.map(tc => {
                          const key = `${req.requirement_id}-${tc.test_case_id}`;
                          return (
                            <div key={key} className="ti-tc-row" style={{ minHeight: "28px" }}>
                              <div style={{ display: "flex", alignItems: "center", gap: "6px", minWidth: 0, flex: 1 }}>
                                <TestTubeDiagonal size={11} style={{ color: "#3D3D3D", flexShrink: 0 }} />
                                <span style={{ fontSize: "13px", fontWeight: 600, color: "#3D3D3D", marginRight: "4px" }}>{tc.test_case_code}</span>
                                <span style={{ fontSize: "13px", color: "#3D3D3D", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{tc.title}</span>
                              </div>
                              {canEditContent && (
                                <button type="button" className="ti-del-btn"
                                  aria-label={`Delete mapping ${req.requirement_code} ${tc.test_case_code}`}
                                  disabled={mappingDeletingKey === key}
                                  onClick={() => handleDeleteMapping(req.requirement_id, tc.test_case_id)}
                                  title={`Delete mapping ${req.requirement_code} ${tc.test_case_code}`}>
                                  {mappingDeletingKey === key
                                    ? <div style={{ width: "10px", height: "10px", borderRadius: "50%", border: "1.5px solid #E6E6E6", borderTopColor: "#C4242A", animation: "tiSpin 0.8s linear infinite" }} />
                                    : <Trash2 size={11} />}
                                </button>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    ) : (
                      <div style={{ fontSize: "13px", color: "#6B6B6B", padding: "8px 10px", display: "flex", alignItems: "center", gap: "5px" }}>
                        <span style={{ width: "4px", height: "4px", borderRadius: "50%", background: "#D4D4D4", display: "block" }} />
                        No compliance checks mapped.
                      </div>
                    )}
                  </div>
                );
              }) : (
                <div style={{ flex: 1, display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", gap: "6px", color: "#6B6B6B" }}>
                  <LinkIcon size={20} />
                  <p style={{ fontSize: "13px", textAlign: "center" }}>Link obligations first<br />to manage mappings.</p>
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
