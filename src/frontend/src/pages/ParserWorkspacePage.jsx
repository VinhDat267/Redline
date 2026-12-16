import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  FileSearch,
  FileText,
  GitCompare,
  Layers,
  LayoutList,
  LocateFixed,
  Play,
  Search,
  Sparkles,
  Table2,
  X,
  XCircle
} from "lucide-react";

import { useAuth } from "../auth/AuthContext";
import { useOptionalActiveProject } from "../context/ActiveProjectContext";
import { useModalA11y } from "../hooks/useModalA11y";
import { useProjectRole } from "../hooks/useProjectRole";
import {
  ApiError,
  acceptRequirementCandidate,
  generateRequirementCandidates,
  getParserSurface,
  getParserWorkspace,
  listRequirementCandidates,
  parseDocumentVersion,
  rejectRequirementCandidate
} from "../lib/api";
import { formatDateTime } from "../lib/formatters";
import { decodeId, encodeId } from "../lib/idCodec";
import {
  BLOCK_TYPE_FILTERS,
  buildDocumentOutline,
  buildDocumentSections,
  countSurfaceItemsByType,
  filterSurfaceItems,
  formatBlockTypeMeta,
  getSurfaceItemDomKey,
  getVisibleTableBodyRows,
  indexCandidatesByBlock,
  resolveCandidateBlockId
} from "../lib/parserWorkspace";
import { canEditProjectContent } from "../lib/projectRoles";

const SURFACE_GROUP_ORDER = [
  ["body", "Body"],
  ["headers", "Headers"],
  ["footers", "Footers"],
  ["footnotes", "Footnotes"],
  ["endnotes", "Endnotes"],
  ["pages", "Pages"]
];

const CANDIDATE_STATUS_FILTERS = [
  ["all", "All"],
  ["pending", "Pending"],
  ["accepted", "Accepted"],
  ["rejected", "Rejected"]
];

function parseSnapshot(snapshotValue) {
  if (!snapshotValue) {
    return {};
  }

  try {
    const payload = JSON.parse(snapshotValue);
    return payload && typeof payload === "object" ? payload : {};
  } catch {
    return {};
  }
}

function getParseActionLabel(version) {
  if (!version) {
    return "Parse";
  }

  return version.active_parse_run_id ? "Re-parse" : "Parse";
}

function isVersionCompareReady(version) {
  return Boolean(
    version?.active_parse_run_id &&
    (version.parse_status === "parsed" || version.parse_status === "parsed_with_warnings")
  );
}

function getCompareTarget(versions, compareSetupHref) {
  const readyVersions = versions.filter(isVersionCompareReady);
  return {
    disabled: readyVersions.length < 2,
    readyCount: readyVersions.length,
    totalCount: versions.length,
    href: compareSetupHref,
    label: "Go to Compare Setup"
  };
}

function getDefaultSurfaceSelection(surfaceGroups, preferredGroup = "body", preferredSurfaceId = null) {
  const preferredEntries = surfaceGroups?.[preferredGroup] ?? [];
  if (preferredSurfaceId && preferredEntries.some((entry) => entry.id === preferredSurfaceId)) {
    return { group: preferredGroup, surfaceId: preferredSurfaceId };
  }
  if (preferredEntries.length > 0) {
    return { group: preferredGroup, surfaceId: preferredEntries[0].id };
  }

  for (const [groupKey] of SURFACE_GROUP_ORDER) {
    const entries = surfaceGroups?.[groupKey] ?? [];
    if (entries.length > 0) {
      return { group: groupKey, surfaceId: entries[0].id };
    }
  }

  return { group: preferredGroup, surfaceId: null };
}

function parseRequestedVersionId(rawValue) {
  return decodeId(rawValue);
}

function buildEmptyCandidateState() {
  return {
    summary: {
      total: 0,
      pending: 0,
      accepted: 0,
      rejected: 0
    },
    candidates: [],
    provider_used: null,
    fallback_used: false,
    error_message: null
  };
}

function buildDiagnostics(workspace, selectedVersion) {
  const typedDiagnostics = workspace?.summary?.diagnostics;
  if (Array.isArray(typedDiagnostics) && typedDiagnostics.length > 0) {
    return typedDiagnostics.map((diagnostic, index) => ({
      code: diagnostic.code ?? `DIAG_${index}`,
      severity: diagnostic.severity ?? diagnostic.impact_policy ?? "warning",
      message:
        diagnostic.message ??
        diagnostic.sample ??
        diagnostic.description ??
        diagnostic.code ??
        "Parser diagnostic",
      metadata: diagnostic.metadata ?? diagnostic.details ?? {},
      source:
        diagnostic.source ??
        diagnostic.source_part ??
        diagnostic.ooxml_part ??
        (diagnostic.page_number ? `Page ${diagnostic.page_number}` : null)
    }));
  }

  const snapshot = parseSnapshot(selectedVersion?.parsed_snapshot);
  const warnings = Array.isArray(snapshot.warnings) ? snapshot.warnings : [];
  return warnings.map((warning, index) => ({
    code: `WARN_${index}`,
    severity: "warning",
    message: warning,
    metadata: {},
    source: null
  }));
}

function summarizeCandidates(candidates) {
  return candidates.reduce(
    (summary, candidate) => ({
      total: summary.total + 1,
      pending: summary.pending + (candidate.status === "pending" ? 1 : 0),
      accepted: summary.accepted + (candidate.status === "accepted" ? 1 : 0),
      rejected: summary.rejected + (candidate.status === "rejected" ? 1 : 0)
    }),
    { total: 0, pending: 0, accepted: 0, rejected: 0 }
  );
}

function updateCandidateResult(currentResult, updatedCandidate) {
  const existingCandidates = currentResult?.candidates ?? [];
  const nextCandidates = existingCandidates.map((candidate) =>
    candidate.id === updatedCandidate.id ? updatedCandidate : candidate
  );
  return {
    ...(currentResult ?? buildEmptyCandidateState()),
    summary: summarizeCandidates(nextCandidates),
    candidates: nextCandidates
  };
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

function formatParseStatus(status) {
  if (!status) {
    return "Pending";
  }
  return String(status)
    .replace(/_/g, " ")
    .replace(/\b\w/g, (char) => char.toUpperCase());
}

function VersionStatusIcon({ status }) {
  if (status === "parsed") {
    return <CheckCircle2 aria-hidden="true" size={14} style={{ color: "var(--positive)", flexShrink: 0 }} />;
  }
  if (status === "parsed_with_warnings") {
    return <AlertTriangle aria-hidden="true" size={14} style={{ color: "var(--warning)", flexShrink: 0 }} />;
  }
  if (status === "failed") {
    return <XCircle aria-hidden="true" size={14} style={{ color: "var(--negative)", flexShrink: 0 }} />;
  }
  return (
    <span
      aria-hidden="true"
      className="pw-status-dot"
      style={{ background: "transparent", border: "1.5px solid var(--muted)" }}
    />
  );
}

function ParsedTablePreview({
  domKey,
  itemRef,
  onSelectRow,
  onSelectTable,
  sectionTitle,
  selectedInspector,
  table
}) {
  const isTableSelected = selectedInspector?.kind === "table" && selectedInspector.table?.id === table.id;
  const visibleRows = getVisibleTableBodyRows(table);
  const showTableSection =
    Boolean(table.section_title) &&
    table.section_title.trim().toLowerCase() !== String(sectionTitle ?? "").trim().toLowerCase();

  return (
    <div
      className="pw-table-block"
      data-selected={isTableSelected ? "true" : "false"}
      data-testid={`parser-item-${domKey}`}
      ref={itemRef}
    >
      <div
        className="pw-table-headbar"
        onClick={() => onSelectTable(table)}
        onKeyDown={(event) => {
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            onSelectTable(table);
          }
        }}
        role="button"
        tabIndex={0}
      >
        <div className="flex items-center gap-2 min-w-0">
          <Table2 aria-hidden="true" size={13} style={{ color: "var(--muted)", flexShrink: 0 }} />
          <span className="pw-gutter-index pw-num">#{table.table_key}</span>
          <span className="pw-type-tag">TBL</span>
          <span className="pw-num" style={{ fontSize: "12px", color: "var(--muted)" }}>
            {table.columns.length} cols · {visibleRows.length} rows
          </span>
        </div>
        {showTableSection ? (
          <span className="truncate" style={{ fontSize: "12px", color: "var(--muted)" }}>
            § {table.section_title}
          </span>
        ) : null}
      </div>
      <div className="pw-table-scroll">
        <table className="pw-table">
          {table.columns.length > 0 ? (
            <thead>
              <tr>
                {table.columns.map((column) => (
                  <th key={`${table.id}-${column.column_key}`}>{column.header_text}</th>
                ))}
              </tr>
            </thead>
          ) : null}
          <tbody>
            {visibleRows.map((row) => {
              const isRowSelected =
                selectedInspector?.kind === "row" &&
                selectedInspector.table?.id === table.id &&
                selectedInspector.row?.row_key === row.row_key;
              return (
                <tr
                  data-selected={isRowSelected ? "true" : "false"}
                  key={row.row_key}
                  onClick={() => onSelectRow(table, row)}
                >
                  {row.cells.map((cell) => (
                    <td
                      colSpan={cell.col_span}
                      key={`${row.row_key}-${cell.column_index}`}
                      rowSpan={cell.row_span}
                    >
                      {cell.raw_value || <span style={{ color: "var(--muted)", fontStyle: "italic" }}>—</span>}
                    </td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function StructuredDocumentSheet({
  candidatesByBlockId,
  filteredItems,
  hasActiveFilter,
  itemRefs,
  onClearFilters,
  onFocusBlockObligations,
  onSelectBlock,
  onSelectRow,
  onSelectTable,
  selectedInspector,
  surfaceDetail,
  viewMode
}) {
  if (!surfaceDetail) {
    return (
      <div className="pw-empty-panel">
        <FileSearch aria-hidden="true" size={28} style={{ color: "var(--muted)", opacity: 0.6 }} />
        <h3 style={{ margin: 0, fontSize: "15px", fontWeight: 600, color: "var(--text)" }}>No parsed content</h3>
        <p style={{ margin: 0, fontSize: "13px", color: "var(--muted)" }}>
          Select a version and run parse to inspect the structured document here.
        </p>
      </div>
    );
  }

  const totalItems = surfaceDetail.items?.length ?? 0;
  if (totalItems === 0) {
    return (
      <div className="pw-empty-panel">
        <FileSearch aria-hidden="true" size={28} style={{ color: "var(--muted)", opacity: 0.6 }} />
        <h3 style={{ margin: 0, fontSize: "15px", fontWeight: 600, color: "var(--text)" }}>Empty surface</h3>
        <p style={{ margin: 0, fontSize: "13px", color: "var(--muted)" }}>
          No blocks or tables were extracted on this surface.
        </p>
      </div>
    );
  }

  if (filteredItems.length === 0 && hasActiveFilter) {
    return (
      <div className="pw-empty-panel">
        <Search aria-hidden="true" size={24} style={{ color: "var(--muted)", opacity: 0.6 }} />
        <h3 style={{ margin: 0, fontSize: "15px", fontWeight: 600, color: "var(--text)" }}>No matching blocks</h3>
        <p style={{ margin: 0, fontSize: "13px", color: "var(--muted)" }}>
          Adjust your search phrase or block-type filter to see extracted content.
        </p>
        <button className="pw-btn pw-btn-secondary pw-btn-sm" onClick={onClearFilters} type="button">
          Clear filters
        </button>
      </div>
    );
  }

  const tablesById = Object.fromEntries((surfaceDetail.tables ?? []).map((table) => [table.id, table]));
  const sections = buildDocumentSections(filteredItems, tablesById);

  return (
    <div className="pw-doc-sheet" data-mode={viewMode} data-testid="parser-doc-sheet">
      {sections.map((section) => (
        <div className="pw-section-group" key={section.key}>
          {section.showEyebrow ? (
            <div className="pw-section-eyebrow">
              <span className="pw-outline-sigil">§</span>
              <span>{section.sectionTitle}</span>
            </div>
          ) : null}

          {section.items.map((item) => {
            const domKey = getSurfaceItemDomKey(item);
            const setNodeRef = (node) => {
              if (node) {
                itemRefs.current.set(domKey, node);
              } else {
                itemRefs.current.delete(domKey);
              }
            };

            if (item.kind === "table") {
              const table = tablesById[item.table_id];
              if (!table) {
                return null;
              }
              return (
                <ParsedTablePreview
                  domKey={domKey}
                  itemRef={setNodeRef}
                  key={domKey}
                  onSelectRow={onSelectRow}
                  onSelectTable={onSelectTable}
                  sectionTitle={section.sectionTitle}
                  selectedInspector={selectedInspector}
                  table={table}
                />
              );
            }

            const isSelected =
              selectedInspector?.kind === "block" && selectedInspector.item?.block_id === item.block_id;
            const meta = formatBlockTypeMeta(item.block_type);
            const blockCandidates = candidatesByBlockId.get(item.block_id) ?? [];
            const hasNormalizedDiff =
              Boolean(item.normalized_content) && item.normalized_content !== item.raw_content;
            const acceptedCount = blockCandidates.filter((c) => c.status === "accepted").length;

            return (
              <div
                className="pw-block-row"
                data-block-type={item.block_type || "paragraph"}
                data-selected={isSelected ? "true" : "false"}
                data-testid={`parser-item-${domKey}`}
                key={domKey}
                onClick={() => onSelectBlock(item)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault();
                    onSelectBlock(item);
                  }
                }}
                ref={setNodeRef}
                role="button"
                tabIndex={0}
              >
                <div className="pw-gutter">
                  <span className="pw-gutter-index pw-num">#{item.surface_order_index}</span>
                  <span className="pw-type-tag" title={meta.label}>
                    {meta.shortTag}
                  </span>
                </div>

                <div className="pw-block-body">
                  {item.block_type === "heading" ? (
                    <h3 className="pw-block-heading">{item.raw_content}</h3>
                  ) : item.block_type === "list_item" ? (
                    <div className="pw-block-list">
                      <span aria-hidden="true" className="pw-block-bullet" />
                      <p className="pw-block-paragraph">{item.raw_content}</p>
                    </div>
                  ) : (
                    <p className="pw-block-paragraph">{item.raw_content}</p>
                  )}

                  {viewMode === "ledger" ? (
                    <div className="pw-ledger-meta pw-num">
                      <span>{item.block_type || "block"}</span>
                      <span>· id {item.block_id}</span>
                      <span>· {(item.raw_content ?? "").length} chars</span>
                      {hasNormalizedDiff ? <span>· normalized differs</span> : null}
                    </div>
                  ) : null}
                </div>

                {blockCandidates.length > 0 ? (
                  <button
                    className="pw-obl-badge pw-num"
                    onClick={(event) => {
                      event.stopPropagation();
                      onFocusBlockObligations(item);
                    }}
                    title="View linked AI obligations"
                    type="button"
                  >
                    <span
                      aria-hidden="true"
                      className="pw-status-dot"
                      style={{ background: acceptedCount > 0 ? "var(--positive)" : "var(--primary)" }}
                    />
                    {blockCandidates.length} obligation{blockCandidates.length === 1 ? "" : "s"}
                  </button>
                ) : (
                  <span aria-hidden="true" />
                )}
              </div>
            );
          })}
        </div>
      ))}
    </div>
  );
}

function RequirementCandidatePanel({
  canEditContent = true,
  candidateResult,
  candidateStatusFilter,
  isActionDisabled,
  isBatchProcessing,
  isCandidatesLoading,
  isGeneratingCandidates,
  onAccept,
  onAcceptAllPending,
  onGenerate,
  onLocateCandidateSource,
  onRegenerate,
  onReject,
  onRejectAllPending,
  onSelectStatusFilter,
  pendingCandidateActionId,
  selectedBlockId,
  selectedVersion,
  surfaceItems
}) {
  const summary = candidateResult?.summary ?? buildEmptyCandidateState().summary;
  const candidates = candidateResult?.candidates ?? [];
  const canExtract = isVersionCompareReady(selectedVersion);
  const allBusy = isActionDisabled || isBatchProcessing;
  const total = summary.total ?? summary.pending + summary.accepted + summary.rejected;

  const visibleCandidates =
    candidateStatusFilter === "all"
      ? candidates
      : candidates.filter((candidate) => candidate.status === candidateStatusFilter);

  const statusMeta = {
    pending: { label: "Pending", dot: "#141414", pillClass: "pw-status-pill-pending" },
    accepted: { label: "Accepted", dot: "#2E7D32", pillClass: "pw-status-pill-accepted" },
    rejected: { label: "Rejected", dot: "#C4242A", pillClass: "pw-status-pill-rejected" }
  };

  return (
    <section aria-label="AI Obligation Extraction" className="pw-panel-stack">
      <div className="pw-ai-header">
        <div className="flex items-center justify-between gap-2">
          <h2 className="pw-ai-title">AI Obligation Extraction</h2>
          {candidateResult?.provider_used ? (
            <span style={{ fontSize: "11px", color: "var(--muted)" }}>
              {candidateResult.provider_used}
              {candidateResult.fallback_used ? " (fallback)" : ""}
            </span>
          ) : null}
        </div>
        <p className="pw-ai-subtitle">
          Review AI-detected obligations before confirming them as project truth.
        </p>

        <div aria-label="Filter obligations by status" className="pw-ai-counts pw-num" role="group">
          {CANDIDATE_STATUS_FILTERS.map(([statusKey, label]) => {
            if (statusKey === "all" && candidates.length === 0) {
              return null;
            }
            const count = statusKey === "all" ? total : (summary[statusKey] ?? 0);
            const dot = statusMeta[statusKey]?.dot ?? null;
            return (
              <button
                aria-label={`${label} ${count}`}
                aria-pressed={candidateStatusFilter === statusKey}
                className="pw-ai-filter-chip"
                disabled={candidates.length === 0}
                key={statusKey}
                onClick={() => onSelectStatusFilter(statusKey)}
                type="button"
              >
                {dot ? (
                  <span aria-hidden="true" className="pw-status-dot" style={{ background: dot, width: "6px", height: "6px" }} />
                ) : null}
                <span>{label}</span>
                <strong style={{ color: "var(--text)", fontWeight: 600 }}>{count}</strong>
              </button>
            );
          })}
        </div>

        {total > 0 ? (
          <div className="pw-ai-progress" aria-hidden="true">
            {summary.accepted > 0 ? (
              <div style={{ width: `${(summary.accepted / total) * 100}%`, background: "var(--positive)" }} />
            ) : null}
            {summary.pending > 0 ? (
              <div style={{ width: `${(summary.pending / total) * 100}%`, background: "var(--primary)" }} />
            ) : null}
            {summary.rejected > 0 ? (
              <div style={{ width: `${(summary.rejected / total) * 100}%`, background: "var(--negative)" }} />
            ) : null}
          </div>
        ) : null}
      </div>

      {!canExtract ? (
        <div className="pw-notice-strip pw-notice-neutral">
          <AlertTriangle aria-hidden="true" size={14} style={{ flexShrink: 0, marginTop: "2px" }} />
          <span>Parse this document version first before running AI obligation extraction.</span>
        </div>
      ) : null}

      {canEditContent ? (
        <div className="pw-ai-actions">
          <button
            className={`pw-btn ${candidates.length > 0 ? "pw-btn-secondary" : "pw-btn-primary"} flex-1`}
            disabled={!canExtract || allBusy || isGeneratingCandidates}
            onClick={onGenerate}
            type="button"
          >
            {isGeneratingCandidates ? (
              <>
                <span className={`pw-spinner ${candidates.length > 0 ? "" : "pw-spinner-light"}`} />
                Extracting…
              </>
            ) : (
              <>
                <Sparkles aria-hidden="true" size={13} />
                Extract Obligations with AI
              </>
            )}
          </button>

          {candidates.length > 0 ? (
            <button
              className="pw-btn pw-btn-secondary"
              disabled={!canExtract || allBusy || isGeneratingCandidates}
              onClick={onRegenerate}
              type="button"
            >
              Rescan
            </button>
          ) : null}
        </div>
      ) : null}

      {canEditContent && summary.pending > 1 ? (
        <div className="pw-batch-bar">
          <span className="pw-num" style={{ fontSize: "12px", fontWeight: 500, color: "var(--text-2)" }}>
            {summary.pending} pending
          </span>
          <div className="flex items-center gap-1.5">
            <button
              className="pw-btn pw-btn-primary pw-btn-sm"
              disabled={allBusy}
              onClick={onAcceptAllPending}
              type="button"
            >
              <CheckCircle2 aria-hidden="true" size={12} />
              {isBatchProcessing ? "Processing…" : `Accept All (${summary.pending})`}
            </button>
            <button
              className="pw-btn pw-btn-secondary pw-btn-sm"
              disabled={allBusy}
              onClick={onRejectAllPending}
              type="button"
            >
              <XCircle aria-hidden="true" size={12} />
              Reject All
            </button>
          </div>
        </div>
      ) : null}

      {candidateResult?.error_message ? (
        <div className="pw-notice-strip pw-notice-error">
          <AlertTriangle aria-hidden="true" size={14} style={{ flexShrink: 0, marginTop: "2px" }} />
          <span>{candidateResult.error_message}</span>
        </div>
      ) : null}

      {isCandidatesLoading ? (
        <div className="flex items-center gap-2 py-3" style={{ fontSize: "13px", color: "var(--muted)" }}>
          <span className="pw-spinner" />
          <span>Loading obligation candidates…</span>
        </div>
      ) : null}

      {!isCandidatesLoading && visibleCandidates.length > 0 ? (
        <div className="flex flex-col gap-2.5">
          {visibleCandidates.map((candidate) => {
            const isPending = candidate.status === "pending";
            const isCandidateBusy = pendingCandidateActionId === candidate.id;
            const cfg = statusMeta[candidate.status] ?? statusMeta.pending;
            const confidence =
              typeof candidate.confidence === "number" ? Math.round(candidate.confidence * 100) : null;
            const targetBlockId = resolveCandidateBlockId(candidate, surfaceItems);
            const isHighlighted = selectedBlockId != null && targetBlockId === selectedBlockId;

            return (
              <article
                className="pw-candidate-card"
                data-highlighted={isHighlighted ? "true" : "false"}
                key={candidate.id}
              >
                <div className="pw-candidate-head">
                  <span className="pw-candidate-code">{candidate.requirement_code}</span>
                  <span className={`pw-status-pill ${cfg.pillClass}`}>{candidate.status}</span>
                  <span style={{ flex: 1 }} />
                  {confidence !== null && !isCandidateBusy ? (
                    <span
                      className="pw-num"
                      style={{
                        fontSize: "11px",
                        fontWeight: 600,
                        color:
                          confidence >= 80
                            ? "var(--positive)"
                            : confidence >= 50
                              ? "var(--text-2)"
                              : "var(--negative)"
                      }}
                    >
                      {confidence}%
                    </span>
                  ) : null}
                  {isCandidateBusy ? <span className="pw-spinner" /> : null}
                </div>

                <div className="pw-candidate-body">
                  <h3 className="pw-candidate-title">{candidate.title}</h3>
                  {candidate.description ? (
                    <p className="pw-candidate-desc">{candidate.description}</p>
                  ) : null}

                  <button
                    aria-label={`Locate source block for ${candidate.requirement_code}`}
                    className="pw-candidate-source"
                    disabled={targetBlockId == null}
                    onClick={() => onLocateCandidateSource(candidate, targetBlockId)}
                    title={
                      targetBlockId != null
                        ? "Jump to source block in document"
                        : "Source block is not on the active surface"
                    }
                    type="button"
                  >
                    <LocateFixed aria-hidden="true" size={12} style={{ flexShrink: 0 }} />
                    <span>
                      {candidate.source_section || "Unscoped"}
                      {candidate.source_block_key ? ` · ${candidate.source_block_key}` : ""}
                    </span>
                  </button>

                  {candidate.rejection_reason ? (
                    <div className="pw-code-box" style={{ padding: "6px 8px" }}>
                      <strong>Rejection:</strong> {candidate.rejection_reason}
                    </div>
                  ) : null}

                  {canEditContent && isPending ? (
                    <div className="pw-candidate-actions">
                      <button
                        aria-label={`Confirm ${candidate.requirement_code}`}
                        className="pw-btn pw-btn-primary pw-btn-sm"
                        disabled={isCandidateBusy || allBusy}
                        onClick={() => onAccept(candidate)}
                        type="button"
                      >
                        <CheckCircle2 aria-hidden="true" size={12} />
                        Confirm
                      </button>
                      <button
                        aria-label={`Reject ${candidate.requirement_code}`}
                        className="pw-btn pw-btn-secondary pw-btn-sm"
                        disabled={isCandidateBusy || allBusy}
                        onClick={() => onReject(candidate)}
                        type="button"
                      >
                        <XCircle aria-hidden="true" size={12} />
                        Reject
                      </button>
                    </div>
                  ) : null}
                </div>
              </article>
            );
          })}
        </div>
      ) : null}

      {!isCandidatesLoading && candidates.length > 0 && visibleCandidates.length === 0 ? (
        <div className="pw-empty-panel" style={{ padding: "24px 16px" }}>
          <p style={{ margin: 0, fontSize: "13px", color: "var(--muted)" }}>
            No {candidateStatusFilter} obligations.
          </p>
          <button
            className="pw-text-action"
            onClick={() => onSelectStatusFilter("all")}
            type="button"
          >
            Show all ({total})
          </button>
        </div>
      ) : null}

      {!isCandidatesLoading && candidates.length === 0 && canExtract ? (
        <div className="pw-empty-panel" style={{ padding: "28px 16px" }}>
          <Sparkles aria-hidden="true" size={20} style={{ color: "var(--muted)" }} />
          <p style={{ margin: 0, fontSize: "13px", fontWeight: 600, color: "var(--text)" }}>
            No obligations extracted yet
          </p>
          <p style={{ margin: 0, fontSize: "12px", color: "var(--muted)", lineHeight: 1.5 }}>
            Run <strong>Extract Obligations with AI</strong> to scan this parsed version.
          </p>
        </div>
      ) : null}
    </section>
  );
}

function InspectorDetailPanel({
  diagnostics,
  errorCount,
  onClearSelection,
  selectedInspector,
  selectedVersion,
  warningCount,
  workspace
}) {
  const summary = workspace?.summary;
  const pdfSummary = summary?.pdf ?? null;
  const coverage = summary?.coverage ?? null;

  return (
    <div className="pw-panel-stack">
      {/* Selected Item Details */}
      <div>
        <div className="pw-section-label">
          <span>Selected item</span>
          {selectedInspector ? (
            <button className="pw-text-action" onClick={onClearSelection} type="button">
              Clear
            </button>
          ) : null}
        </div>

        {selectedInspector?.kind === "block" ? (
          <div className="pw-panel-stack" style={{ gap: "10px" }}>
            <div className="pw-kv-well">
              <div className="pw-kv-row">
                <span className="pw-kv-key">Position</span>
                <span className="pw-kv-val pw-num">Slot #{selectedInspector.item.surface_order_index}</span>
              </div>
              <div className="pw-kv-row">
                <span className="pw-kv-key">Type</span>
                <span className="pw-kv-val">{selectedInspector.item.block_type || "block"}</span>
              </div>
              <div className="pw-kv-row">
                <span className="pw-kv-key">Block ID</span>
                <span className="pw-kv-val pw-num" style={{ fontFamily: "var(--font-app-mono)" }}>
                  {selectedInspector.item.block_id}
                </span>
              </div>
              {selectedInspector.item.section_title ? (
                <div className="pw-kv-row">
                  <span className="pw-kv-key">Section</span>
                  <span className="pw-kv-val" title={selectedInspector.item.section_title}>
                    {selectedInspector.item.section_title}
                  </span>
                </div>
              ) : null}
              <div className="pw-kv-row">
                <span className="pw-kv-key">Length</span>
                <span className="pw-kv-val pw-num">
                  {(selectedInspector.item.raw_content ?? "").length} chars
                </span>
              </div>
            </div>

            <div>
              <p className="pw-section-label" style={{ marginBottom: "4px" }}>Raw text</p>
              <div className="pw-code-box">{selectedInspector.item.raw_content || "—"}</div>
            </div>

            {selectedInspector.item.normalized_content &&
            selectedInspector.item.normalized_content !== selectedInspector.item.raw_content ? (
              <div>
                <p className="pw-section-label" style={{ marginBottom: "4px" }}>Normalized text</p>
                <div className="pw-code-box">{selectedInspector.item.normalized_content}</div>
              </div>
            ) : null}
          </div>
        ) : selectedInspector?.kind === "table" ? (
          <div className="pw-kv-well">
            <div className="pw-kv-row">
              <span className="pw-kv-key">Table key</span>
              <span className="pw-kv-val" style={{ fontFamily: "var(--font-app-mono)" }}>
                {selectedInspector.table.table_key}
              </span>
            </div>
            <div className="pw-kv-row">
              <span className="pw-kv-key">Header strategy</span>
              <span className="pw-kv-val">{selectedInspector.table.header_strategy || "—"}</span>
            </div>
            <div className="pw-kv-row">
              <span className="pw-kv-key">Dimensions</span>
              <span className="pw-kv-val pw-num">
                {selectedInspector.table.columns.length} cols × {getVisibleTableBodyRows(selectedInspector.table).length} rows
              </span>
            </div>
            {selectedInspector.table.section_title ? (
              <div className="pw-kv-row">
                <span className="pw-kv-key">Section</span>
                <span className="pw-kv-val">{selectedInspector.table.section_title}</span>
              </div>
            ) : null}
          </div>
        ) : selectedInspector?.kind === "row" ? (
          <div className="pw-panel-stack" style={{ gap: "10px" }}>
            <div className="pw-kv-well">
              <div className="pw-kv-row">
                <span className="pw-kv-key">Table</span>
                <span className="pw-kv-val" style={{ fontFamily: "var(--font-app-mono)" }}>
                  {selectedInspector.table.table_key}
                </span>
              </div>
              <div className="pw-kv-row">
                <span className="pw-kv-key">Row key</span>
                <span className="pw-kv-val" style={{ fontFamily: "var(--font-app-mono)" }}>
                  {selectedInspector.row.row_key}
                </span>
              </div>
              <div className="pw-kv-row">
                <span className="pw-kv-key">Row index</span>
                <span className="pw-kv-val pw-num">#{selectedInspector.row.row_index}</span>
              </div>
            </div>
            <div className="pw-kv-well">
              {(selectedInspector.row.cells ?? []).map((cell) => {
                const colHeader =
                  selectedInspector.table.columns?.[cell.column_index]?.header_text || cell.column_key;
                return (
                  <div className="pw-kv-row" key={`${selectedInspector.row.row_key}-${cell.column_index}`}>
                    <span className="pw-kv-key">{colHeader}</span>
                    <span className="pw-kv-val">{cell.raw_value || "—"}</span>
                  </div>
                );
              })}
            </div>
          </div>
        ) : (
          <p style={{ margin: 0, fontSize: "12px", color: "var(--muted)", lineHeight: 1.5 }}>
            Click any heading, paragraph, list item, or table row in the document to inspect its parsed fields.
          </p>
        )}
      </div>

      {/* Parse Telemetry */}
      <div>
        <p className="pw-section-label">Parse telemetry</p>
        <div className="pw-kv-well">
          <div className="pw-kv-row">
            <span className="pw-kv-key">Status</span>
            <span className="pw-kv-val">{formatParseStatus(selectedVersion?.parse_status)}</span>
          </div>
          <div className="pw-kv-row">
            <span className="pw-kv-key">Total blocks</span>
            <span className="pw-kv-val pw-num">{summary?.total_blocks ?? 0}</span>
          </div>
          <div className="pw-kv-row">
            <span className="pw-kv-key">Surfaces</span>
            <span className="pw-kv-val pw-num">{summary?.total_surfaces ?? 0}</span>
          </div>
          <div className="pw-kv-row">
            <span className="pw-kv-key">Tables / rows</span>
            <span className="pw-kv-val pw-num">
              {summary?.table_count ?? 0} / {summary?.row_count ?? 0}
            </span>
          </div>
          {workspace?.parse_run?.parser_version ? (
            <div className="pw-kv-row">
              <span className="pw-kv-key">Parser version</span>
              <span className="pw-kv-val" style={{ fontFamily: "var(--font-app-mono)" }}>
                {workspace.parse_run.parser_version}
              </span>
            </div>
          ) : null}
          {coverage?.coverage_ratio != null ? (
            <div className="pw-kv-row">
              <span className="pw-kv-key">Text coverage</span>
              <span className="pw-kv-val pw-num">{Math.round(coverage.coverage_ratio * 100)}%</span>
            </div>
          ) : null}
          {pdfSummary ? (
            <>
              <div className="pw-kv-row">
                <span className="pw-kv-key">PDF pages</span>
                <span className="pw-kv-val pw-num">
                  {pdfSummary.page_count} ({pdfSummary.text_layer_page_count} text · {pdfSummary.ocr_page_count} OCR)
                </span>
              </div>
              {pdfSummary.average_ocr_confidence != null ? (
                <div className="pw-kv-row">
                  <span className="pw-kv-key">OCR confidence</span>
                  <span className="pw-kv-val pw-num">
                    {Math.round(pdfSummary.average_ocr_confidence * 100)}%
                  </span>
                </div>
              ) : null}
            </>
          ) : null}
        </div>
      </div>

      {/* Diagnostics */}
      <div>
        <div className="pw-section-label">
          <span>Diagnostics</span>
          <span className="pw-num" style={{ fontWeight: 500 }}>
            {warningCount} warn · {errorCount} err
          </span>
        </div>

        {diagnostics.length > 0 ? (
          <div className="flex flex-col gap-2">
            {diagnostics.map((diagnostic, index) => {
              const isError = /^(error|failed?|critical)$/i.test(String(diagnostic.severity ?? ""));
              return (
                <div
                  className="pw-diag-item"
                  data-severity={isError ? "error" : "warning"}
                  key={`${diagnostic.code}-${index}`}
                >
                  {isError ? (
                    <XCircle aria-hidden="true" size={14} style={{ color: "var(--negative)", flexShrink: 0, marginTop: "2px" }} />
                  ) : (
                    <AlertTriangle aria-hidden="true" size={14} style={{ color: "var(--warning)", flexShrink: 0, marginTop: "2px" }} />
                  )}
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center justify-between gap-2 mb-0.5">
                      <span
                        style={{
                          fontSize: "12px",
                          fontWeight: 600,
                          color: isError ? "var(--negative)" : "var(--warning)"
                        }}
                      >
                        {diagnostic.code}
                      </span>
                      {diagnostic.source ? (
                        <span style={{ fontSize: "11px", color: "var(--muted)" }}>{diagnostic.source}</span>
                      ) : null}
                    </div>
                    <p style={{ margin: 0, fontSize: "12px", color: "var(--text-2)", lineHeight: 1.45 }}>
                      {diagnostic.message}
                    </p>
                    {diagnostic.metadata && Object.keys(diagnostic.metadata).length > 0 ? (
                      <p
                        style={{
                          margin: "4px 0 0",
                          fontSize: "11px",
                          color: "var(--muted)",
                          fontFamily: "var(--font-app-mono)"
                        }}
                      >
                        {Object.entries(diagnostic.metadata)
                          .slice(0, 3)
                          .map(([key, value]) => `${key}: ${String(value)}`)
                          .join(" · ")}
                      </p>
                    ) : null}
                  </div>
                </div>
              );
            })}
          </div>
        ) : (
          <p className="pw-num" style={{ margin: 0, fontSize: "12px", color: "var(--muted)" }}>
            0 warnings · 0 errors recorded for this parse run.
          </p>
        )}
      </div>
    </div>
  );
}

export function ParserWorkspacePage() {
  const { logout, token } = useAuth();
  const { setActiveProject } = useOptionalActiveProject();
  const { contractId: rawContractId, documentId: rawDocumentId } = useParams();
  const contractId = decodeId(rawContractId);
  const documentId = decodeId(rawDocumentId);
  const [searchParams] = useSearchParams();
  const routeDocumentId = documentId ?? contractId;
  const contractDetailHref = (contractId ?? routeDocumentId)
    ? `/contracts/${encodeId(contractId ?? routeDocumentId)}`
    : "/contracts";
  const compareSetupHref = contractId
    ? `/contracts/${encodeId(contractId)}`
    : routeDocumentId
      ? `/documents/${encodeId(routeDocumentId)}`
      : "/dashboard";

  const [workspace, setWorkspace] = useState(null);
  const [selectedVersionId, setSelectedVersionId] = useState(null);
  const [activeSurfaceGroup, setActiveSurfaceGroup] = useState("body");
  const [activeSurfaceId, setActiveSurfaceId] = useState(null);
  const [surfaceDetail, setSurfaceDetail] = useState(null);
  const [selectedInspector, setSelectedInspector] = useState(null);
  const [candidateResult, setCandidateResult] = useState(buildEmptyCandidateState());
  const [isWorkspaceLoading, setIsWorkspaceLoading] = useState(true);
  const [isSurfaceLoading, setIsSurfaceLoading] = useState(false);
  const [isCandidatesLoading, setIsCandidatesLoading] = useState(false);
  const [isGeneratingCandidates, setIsGeneratingCandidates] = useState(false);
  const [isBatchProcessing, setIsBatchProcessing] = useState(false);
  const [parseActionVersionId, setParseActionVersionId] = useState(null);
  const [pendingCandidateActionId, setPendingCandidateActionId] = useState(null);
  const [rejectionTarget, setRejectionTarget] = useState(null);
  const [rejectionReason, setRejectionReason] = useState("");
  const [error, setError] = useState("");

  // Redesigned workspace UI state
  const [searchQuery, setSearchQuery] = useState("");
  const [typeFilter, setTypeFilter] = useState("all");
  const [viewMode, setViewMode] = useState("document");
  const [rightTab, setRightTab] = useState("obligations");
  const [candidateStatusFilter, setCandidateStatusFilter] = useState("all");

  const requestedVersionId = parseRequestedVersionId(searchParams.get("version"));
  const workspaceRequestIdRef = useRef(0);
  const surfaceRequestIdRef = useRef(0);
  const candidatesRequestIdRef = useRef(0);
  const itemRefs = useRef(new Map());

  async function loadSurface(versionId, surfaceId) {
    const requestId = ++surfaceRequestIdRef.current;
    if (!versionId || !surfaceId) {
      setSurfaceDetail(null);
      setIsSurfaceLoading(false);
      return;
    }

    setIsSurfaceLoading(true);
    try {
      const payload = await getParserSurface(token, versionId, surfaceId);
      if (requestId !== surfaceRequestIdRef.current) {
        return;
      }
      setSurfaceDetail(payload);
    } catch (loadError) {
      if (requestId !== surfaceRequestIdRef.current) {
        return;
      }
      if (loadError instanceof ApiError && loadError.status === 401) {
        logout();
        return;
      }

      setError(loadError.message);
      setSurfaceDetail(null);
    } finally {
      if (requestId === surfaceRequestIdRef.current) {
        setIsSurfaceLoading(false);
      }
    }
  }

  async function loadRequirementCandidates(version) {
    const requestId = ++candidatesRequestIdRef.current;
    if (!isVersionCompareReady(version)) {
      setCandidateResult(buildEmptyCandidateState());
      setIsCandidatesLoading(false);
      return;
    }

    setIsCandidatesLoading(true);
    try {
      const payload = await listRequirementCandidates(token, version.id);
      if (requestId !== candidatesRequestIdRef.current) {
        return;
      }
      setCandidateResult(payload);
    } catch (loadError) {
      if (requestId !== candidatesRequestIdRef.current) {
        return;
      }
      if (loadError instanceof ApiError && loadError.status === 401) {
        logout();
        return;
      }

      setCandidateResult(buildEmptyCandidateState());
      setError(loadError.message);
    } finally {
      if (requestId === candidatesRequestIdRef.current) {
        setIsCandidatesLoading(false);
      }
    }
  }

  async function loadWorkspace(versionId = null, options = {}) {
    const { preferredGroup = "body", preferredSurfaceId = null } = options;
    const requestId = ++workspaceRequestIdRef.current;
    surfaceRequestIdRef.current += 1;
    candidatesRequestIdRef.current += 1;

    setIsWorkspaceLoading(true);
    setError("");

    if (!Number.isInteger(routeDocumentId) || routeDocumentId <= 0) {
      setWorkspace(null);
      setSelectedVersionId(null);
      setSurfaceDetail(null);
      setCandidateResult(buildEmptyCandidateState());
      setIsWorkspaceLoading(false);
      setError("Invalid document ID format.");
      return;
    }

    try {
      const payload = await getParserWorkspace(token, routeDocumentId, versionId);
      if (requestId !== workspaceRequestIdRef.current) {
        return;
      }
      const selectedVersionPayload = payload?.selected_version ?? null;
      setWorkspace(payload);
      if (payload?.document?.project_id) {
        setActiveProject({ id: payload.document.project_id, name: payload.document.project_name });
      }
      setSelectedVersionId(selectedVersionPayload?.id ?? null);
      const nextSurfaceSelection = getDefaultSurfaceSelection(
        payload?.surface_groups,
        preferredGroup,
        preferredSurfaceId
      );
      setActiveSurfaceGroup(nextSurfaceSelection.group);
      setActiveSurfaceId(nextSurfaceSelection.surfaceId);
      setSelectedInspector(null);
      setSearchQuery("");
      setTypeFilter("all");
      setCandidateStatusFilter("all");

      if (selectedVersionPayload?.id && nextSurfaceSelection.surfaceId) {
        await loadSurface(selectedVersionPayload.id, nextSurfaceSelection.surfaceId);
      } else {
        surfaceRequestIdRef.current += 1;
        setSurfaceDetail(null);
        setIsSurfaceLoading(false);
      }
      if (requestId !== workspaceRequestIdRef.current) {
        return;
      }
      await loadRequirementCandidates(selectedVersionPayload);
    } catch (loadError) {
      if (requestId !== workspaceRequestIdRef.current) {
        return;
      }
      if (loadError instanceof ApiError && loadError.status === 401) {
        logout();
        return;
      }

      setError(loadError.message);
    } finally {
      if (requestId === workspaceRequestIdRef.current) {
        setIsWorkspaceLoading(false);
      }
    }
  }

  useEffect(() => {
    void loadWorkspace(requestedVersionId);

    return () => {
      workspaceRequestIdRef.current += 1;
      surfaceRequestIdRef.current += 1;
      candidatesRequestIdRef.current += 1;
    };
  }, [routeDocumentId, requestedVersionId, token]);

  async function handleParseVersion(version) {
    if (!version) {
      return;
    }

    setParseActionVersionId(version.id);
    setError("");

    try {
      await parseDocumentVersion(token, version.id);
      await loadWorkspace(version.id, {
        preferredGroup: "body"
      });
    } catch (parseError) {
      if (parseError instanceof ApiError && parseError.status === 401) {
        logout();
        return;
      }

      const parseMessage = parseError.message;
      try {
        await loadWorkspace(version.id, {
          preferredGroup: "body"
        });
      } catch (refreshError) {
        if (refreshError instanceof ApiError && refreshError.status === 401) {
          logout();
          return;
        }
      }
      setError(parseMessage);
    } finally {
      setParseActionVersionId(null);
    }
  }

  const selectedVersionIdRef = useRef(null);
  selectedVersionIdRef.current = selectedVersionId ?? null;
  const candidateGenAbortRef = useRef(null);

  useEffect(() => {
    candidateGenAbortRef.current?.abort();
    candidateGenAbortRef.current = null;
    setIsGeneratingCandidates(false);
    return () => {
      candidateGenAbortRef.current?.abort();
      candidateGenAbortRef.current = null;
    };
  }, [selectedVersionId]);

  const projectRole = useProjectRole(workspace?.document?.project_id);
  const canEditContent = !projectRole || canEditProjectContent(projectRole);
  const selectedVersion =
    workspace?.versions?.find((version) => version.id === selectedVersionId) ?? workspace?.selected_version ?? null;
  const selectedGroupEntries = workspace?.surface_groups?.[activeSurfaceGroup] ?? [];
  const compareTarget = getCompareTarget(workspace?.versions ?? [], compareSetupHref);
  const diagnostics = buildDiagnostics(workspace, selectedVersion);
  const errorCount = diagnostics.filter((diagnostic) =>
    /^(error|failed?|critical)$/i.test(String(diagnostic.severity ?? ""))
  ).length;
  const warningCount = diagnostics.filter(
    (diagnostic) => !/^(error|failed?|critical)$/i.test(String(diagnostic.severity ?? ""))
  ).length;
  const selectedVersionReady = isVersionCompareReady(selectedVersion);

  const surfaceItems = useMemo(() => surfaceDetail?.items ?? [], [surfaceDetail]);
  const tablesById = useMemo(
    () => Object.fromEntries((surfaceDetail?.tables ?? []).map((table) => [table.id, table])),
    [surfaceDetail]
  );
  const typeCounts = useMemo(() => countSurfaceItemsByType(surfaceDetail), [surfaceDetail]);
  const filteredItems = useMemo(
    () => filterSurfaceItems(surfaceDetail, { searchQuery, typeFilter }),
    [surfaceDetail, searchQuery, typeFilter]
  );
  const outlineEntries = useMemo(() => buildDocumentOutline(surfaceDetail), [surfaceDetail]);
  const candidatesByBlockId = useMemo(
    () => indexCandidatesByBlock(candidateResult?.candidates ?? [], surfaceItems),
    [candidateResult, surfaceItems]
  );

  const hasActiveFilter = searchQuery.trim().length > 0 || typeFilter !== "all";
  const selectedBlockId =
    selectedInspector?.kind === "block" ? selectedInspector.item?.block_id ?? null : null;

  const activeOutlineKey = useMemo(() => {
    if (!selectedInspector || outlineEntries.length === 0) {
      return null;
    }
    const currentOrder =
      selectedInspector.kind === "block"
        ? selectedInspector.item?.surface_order_index
        : selectedInspector.kind === "table" || selectedInspector.kind === "row"
          ? surfaceItems.find(
              (item) => item.kind === "table" && item.table_id === selectedInspector.table?.id
            )?.surface_order_index
          : null;
    if (currentOrder == null) {
      return null;
    }
    let matched = outlineEntries[0].key;
    for (const entry of outlineEntries) {
      if (entry.orderIndex <= currentOrder) {
        matched = entry.key;
      } else {
        break;
      }
    }
    return matched;
  }, [selectedInspector, outlineEntries, surfaceItems]);

  async function handleGenerateRequirementCandidates(forceRegenerate = false) {
    if (!isVersionCompareReady(selectedVersion)) {
      return;
    }

    candidateGenAbortRef.current?.abort();
    const controller = new AbortController();
    candidateGenAbortRef.current = controller;
    const targetVersionId = selectedVersion.id;
    const requestEpoch = ++candidatesRequestIdRef.current;

    setIsGeneratingCandidates(true);
    setError("");
    try {
      const payload = await generateRequirementCandidates(
        token,
        targetVersionId,
        { force_regenerate: forceRegenerate },
        { signal: controller.signal }
      );
      if (
        controller.signal.aborted ||
        selectedVersionIdRef.current !== targetVersionId ||
        requestEpoch !== candidatesRequestIdRef.current
      ) {
        return;
      }
      setCandidateResult(payload);
    } catch (generateError) {
      if (
        generateError?.name === "AbortError" ||
        controller.signal.aborted ||
        selectedVersionIdRef.current !== targetVersionId
      ) {
        return;
      }
      if (generateError instanceof ApiError && generateError.status === 401) {
        logout();
        return;
      }

      setError(generateError.message);
    } finally {
      if (candidateGenAbortRef.current === controller) {
        candidateGenAbortRef.current = null;
      }
      if (!controller.signal.aborted && selectedVersionIdRef.current === targetVersionId) {
        setIsGeneratingCandidates(false);
      }
    }
  }

  async function handleAcceptRequirementCandidate(candidate) {
    setPendingCandidateActionId(candidate.id);
    setError("");
    try {
      const updatedCandidate = await acceptRequirementCandidate(token, candidate.id);
      setCandidateResult((currentResult) => updateCandidateResult(currentResult, updatedCandidate));
    } catch (acceptError) {
      if (acceptError instanceof ApiError && acceptError.status === 401) {
        logout();
        return;
      }

      setError(acceptError.message);
    } finally {
      setPendingCandidateActionId(null);
    }
  }

  async function handleRejectRequirementCandidate(candidate, reason = "") {
    setPendingCandidateActionId(candidate.id);
    setError("");
    try {
      const updatedCandidate = await rejectRequirementCandidate(
        token,
        candidate.id,
        reason.trim() || null
      );
      setCandidateResult((currentResult) => updateCandidateResult(currentResult, updatedCandidate));
    } catch (rejectError) {
      if (rejectError instanceof ApiError && rejectError.status === 401) {
        logout();
        return;
      }

      setError(rejectError.message);
    } finally {
      setPendingCandidateActionId(null);
    }
  }

  function openRejectionDialog(candidate) {
    setRejectionTarget(candidate);
    setRejectionReason("");
  }

  async function confirmRejection() {
    if (!rejectionTarget) {
      return;
    }
    const target = rejectionTarget;
    const reason = rejectionReason;
    setRejectionTarget(null);
    setRejectionReason("");
    await handleRejectRequirementCandidate(target, reason);
  }

  function cancelRejection() {
    setRejectionTarget(null);
    setRejectionReason("");
  }

  async function handleAcceptAllPending() {
    const pendingCandidates = (candidateResult?.candidates ?? []).filter((c) => c.status === "pending");
    if (pendingCandidates.length === 0) {
      return;
    }

    setIsBatchProcessing(true);
    setError("");
    try {
      for (const candidate of pendingCandidates) {
        const updatedCandidate = await acceptRequirementCandidate(token, candidate.id);
        setCandidateResult((currentResult) => updateCandidateResult(currentResult, updatedCandidate));
      }
    } catch (batchError) {
      if (batchError instanceof ApiError && batchError.status === 401) {
        logout();
        return;
      }
      setError(batchError.message);
    } finally {
      setIsBatchProcessing(false);
    }
  }

  async function handleRejectAllPending(reason = "") {
    const pendingCandidates = (candidateResult?.candidates ?? []).filter((c) => c.status === "pending");
    if (pendingCandidates.length === 0) {
      return;
    }

    setIsBatchProcessing(true);
    setError("");
    try {
      for (const candidate of pendingCandidates) {
        const updatedCandidate = await rejectRequirementCandidate(
          token,
          candidate.id,
          reason.trim() || null
        );
        setCandidateResult((currentResult) => updateCandidateResult(currentResult, updatedCandidate));
      }
    } catch (batchError) {
      if (batchError instanceof ApiError && batchError.status === 401) {
        logout();
        return;
      }
      setError(batchError.message);
    } finally {
      setIsBatchProcessing(false);
    }
  }

  function selectAndScrollToItem(item) {
    if (!item) {
      return;
    }
    if (item.kind === "table") {
      const table = tablesById[item.table_id];
      if (table) {
        setSelectedInspector({ kind: "table", table });
      }
    } else {
      setSelectedInspector({ kind: "block", item });
    }
    const domKey = getSurfaceItemDomKey(item);
    const node = itemRefs.current.get(domKey);
    node?.scrollIntoView?.({ behavior: "smooth", block: "start" });
  }

  function handleOutlineJump(entry) {
    if (hasActiveFilter) {
      setSearchQuery("");
      setTypeFilter("all");
    }
    const targetItem = surfaceItems.find((item) => getSurfaceItemDomKey(item) === entry.targetItemKey);
    if (targetItem) {
      selectAndScrollToItem(targetItem);
    }
  }

  function handleLocateCandidateSource(_candidate, targetBlockId) {
    if (targetBlockId == null) {
      return;
    }
    if (hasActiveFilter) {
      setSearchQuery("");
      setTypeFilter("all");
    }
    const blockItem = surfaceItems.find(
      (item) => item.kind !== "table" && item.block_id === targetBlockId
    );
    if (blockItem) {
      selectAndScrollToItem(blockItem);
    }
  }

  function handleFocusBlockObligations(blockItem) {
    setSelectedInspector({ kind: "block", item: blockItem });
    setRightTab("obligations");
  }

  // Keyboard navigation: J / K to step through visible parsed blocks
  useEffect(() => {
    function handleKeyDown(event) {
      if (
        rejectionTarget ||
        event.metaKey ||
        event.ctrlKey ||
        event.altKey ||
        isEditableElement(event.target)
      ) {
        return;
      }
      const key = event.key.toLowerCase();
      if (key !== "j" && key !== "k") {
        return;
      }
      if (filteredItems.length === 0) {
        return;
      }
      event.preventDefault();
      const currentKey =
        selectedInspector?.kind === "block"
          ? `block-${selectedInspector.item?.block_id}`
          : selectedInspector?.kind === "table" || selectedInspector?.kind === "row"
            ? `table-${selectedInspector.table?.id}`
            : null;
      const currentIndex = currentKey
        ? filteredItems.findIndex((item) => getSurfaceItemDomKey(item) === currentKey)
        : -1;
      const nextIndex =
        key === "j"
          ? currentIndex < filteredItems.length - 1
            ? currentIndex + 1
            : 0
          : currentIndex > 0
            ? currentIndex - 1
            : filteredItems.length - 1;
      const nextItem = filteredItems[nextIndex];
      if (!nextItem) {
        return;
      }
      if (nextItem.kind === "table") {
        const table = tablesById[nextItem.table_id];
        if (table) {
          setSelectedInspector({ kind: "table", table });
        }
      } else {
        setSelectedInspector({ kind: "block", item: nextItem });
      }
      itemRefs.current
        .get(getSurfaceItemDomKey(nextItem))
        ?.scrollIntoView?.({ behavior: "smooth", block: "nearest" });
    }

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [filteredItems, rejectionTarget, selectedInspector, tablesById]);

  const rejectionModalA11y = useModalA11y({
    open: Boolean(rejectionTarget),
    onClose: cancelRejection,
    titleId: "parser-rejection-dialog-title"
  });

  const totalBlocks = workspace?.summary?.total_blocks ?? 0;
  const totalSurfaces = workspace?.summary?.total_surfaces ?? 0;
  const totalTables = workspace?.summary?.table_count ?? 0;
  const pdfPageCount = workspace?.summary?.pdf?.page_count ?? 0;
  const obligationTotal = candidateResult?.summary?.total ?? 0;

  return (
    <div className="ws-root ws-panes pw-root">
      {/* Accessible page heading */}
      <h1 className="sr-only">Parser Workspace</h1>

      {/* ═══ LEFT RAIL: Document Context, Versions, Outline & Compare Footer ═══ */}
      <aside className="ws-pane pw-left-rail">
        <div className="pw-rail-header">
          <Link aria-label="Back to contract" className="pw-back-link" to={contractDetailHref}>
            <ArrowLeft aria-hidden="true" size={15} />
          </Link>
          <span className="pw-doc-title" title={workspace?.document?.title}>
            {workspace?.document?.title || "Parser Workspace"}
          </span>
          {workspace?.document?.document_type ? (
            <span className="pw-doc-type-chip">{workspace.document.document_type}</span>
          ) : null}
        </div>

        <div className="pw-rail-body">
          {/* Versions */}
          <div className="pw-rail-section">
            <div className="pw-rail-heading">
              <span>Versions</span>
              <span className="pw-num">{(workspace?.versions ?? []).length}</span>
            </div>

            {isWorkspaceLoading && !workspace ? (
              <div className="flex items-center gap-2 px-1 py-2" style={{ fontSize: "12px", color: "var(--muted)" }}>
                <span className="pw-spinner" />
                <span>Loading versions…</span>
              </div>
            ) : (workspace?.versions ?? []).length === 0 ? (
              <p className="pw-outline-empty">None uploaded.</p>
            ) : (
              <div className="pw-version-list">
                {(workspace?.versions ?? []).map((version) => {
                  const isActive = version.id === selectedVersion?.id;
                  return (
                    <button
                      className="pw-version-btn"
                      data-active={isActive ? "true" : "false"}
                      key={version.id}
                      onClick={() => {
                        setSelectedVersionId(version.id);
                        void loadWorkspace(version.id, { preferredGroup: "body" });
                      }}
                      type="button"
                    >
                      <div className="pw-version-label-wrap">
                        <span className="pw-version-label" title={version.version_label}>
                          {version.version_label}
                        </span>
                        <span className="pw-version-sub" title={version.file_name}>
                          {version.file_name || formatDateTime(version.uploaded_at)}
                        </span>
                      </div>
                      <VersionStatusIcon status={version.parse_status} />
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          {/* Document Outline */}
          <div className="pw-rail-section pw-rail-section-outline">
            <div className="pw-rail-heading">
              <span>Outline</span>
              {outlineEntries.length > 0 ? <span className="pw-num">{outlineEntries.length}</span> : null}
            </div>

            {selectedVersionReady && outlineEntries.length > 0 ? (
              <nav aria-label="Document outline" className="pw-outline-list">
                {outlineEntries.map((entry) => (
                  <button
                    className="pw-outline-btn"
                    data-active={activeOutlineKey === entry.key ? "true" : "false"}
                    key={entry.key}
                    onClick={() => handleOutlineJump(entry)}
                    title={entry.title}
                    type="button"
                  >
                    <span className="pw-outline-text">
                      <span aria-hidden="true" className="pw-outline-sigil">§</span>
                      <span className="pw-outline-title">{entry.title}</span>
                    </span>
                    <span className="pw-outline-count pw-num">{entry.itemCount}</span>
                  </button>
                ))}
              </nav>
            ) : (
              <p className="pw-outline-empty">
                {selectedVersionReady
                  ? "No section headings detected on this surface."
                  : "Parse a version to populate the document outline."}
              </p>
            )}
          </div>
        </div>

        {/* Pinned Compare Readiness Footer */}
        <div className="pw-compare-footer">
          <div className="pw-compare-status">
            <span
              aria-hidden="true"
              className="pw-status-dot"
              style={{ background: compareTarget.disabled ? "var(--control)" : "var(--positive)" }}
            />
            <span className="pw-num">
              {compareTarget.disabled
                ? `Compare needs 2+ parsed versions (${compareTarget.readyCount}/${compareTarget.totalCount})`
                : `${compareTarget.readyCount} parsed versions ready`}
            </span>
          </div>
          {compareTarget.disabled ? (
            <button className="pw-compare-link-disabled" disabled type="button">
              <GitCompare aria-hidden="true" size={13} />
              {compareTarget.label}
            </button>
          ) : (
            <Link className="pw-compare-link" to={compareTarget.href}>
              <GitCompare aria-hidden="true" size={13} />
              {compareTarget.label}
            </Link>
          )}
        </div>
      </aside>

      {/* ═══ CENTER WORKSPACE: Surface Tabs, Filters & Document Sheet ═══ */}
      <section className="ws-pane ws-pane-main pw-center">
        {/* Primary Toolbar */}
        <div className="pw-toolbar">
          <div aria-label="Parsed surfaces" className="pw-surface-tablist" role="tablist">
            {SURFACE_GROUP_ORDER.map(([groupKey, label]) => {
              const entries = workspace?.surface_groups?.[groupKey] ?? [];
              const totalItems = entries.reduce((sum, entry) => sum + (entry.item_count ?? 0), 0);
              if (totalItems === 0 && groupKey !== "body") {
                return null;
              }
              const isActive = activeSurfaceGroup === groupKey;
              return (
                <button
                  aria-selected={isActive}
                  className="pw-surface-tab"
                  key={groupKey}
                  onClick={() => {
                    const groupEntries = workspace?.surface_groups?.[groupKey] ?? [];
                    const firstSurfaceId = groupEntries.length > 0 ? groupEntries[0].id : null;
                    setActiveSurfaceGroup(groupKey);
                    setActiveSurfaceId(firstSurfaceId);
                    setSelectedInspector(null);
                    setSearchQuery("");
                    setTypeFilter("all");
                    if (selectedVersion && firstSurfaceId) {
                      void loadSurface(selectedVersion.id, firstSurfaceId);
                    } else {
                      setSurfaceDetail(null);
                    }
                  }}
                  role="tab"
                  type="button"
                >
                  {label}
                  <span className="pw-tab-count pw-num">{totalItems}</span>
                </button>
              );
            })}
          </div>

          <div className="pw-toolbar-right">
            {selectedVersionReady ? (
              <div className="pw-telemetry pw-num">
                <span>
                  <strong>{totalBlocks}</strong> {totalBlocks === 1 ? "block" : "blocks"}
                </span>
                <span aria-hidden="true">·</span>
                <span>
                  <strong>{totalSurfaces}</strong> {totalSurfaces === 1 ? "surface" : "surfaces"}
                </span>
                {totalTables > 0 ? (
                  <>
                    <span aria-hidden="true">·</span>
                    <span>
                      <strong>{totalTables}</strong> {totalTables === 1 ? "table" : "tables"}
                    </span>
                  </>
                ) : null}
                {pdfPageCount > 0 ? (
                  <>
                    <span aria-hidden="true">·</span>
                    <span>
                      <strong>{pdfPageCount}</strong> {pdfPageCount === 1 ? "page" : "pages"}
                    </span>
                  </>
                ) : null}
                {warningCount > 0 ? (
                  <>
                    <span aria-hidden="true">·</span>
                    <span className="pw-telemetry-warn">{warningCount} warn</span>
                  </>
                ) : null}
                {errorCount > 0 ? (
                  <>
                    <span aria-hidden="true">·</span>
                    <span className="pw-telemetry-err">{errorCount} err</span>
                  </>
                ) : null}
              </div>
            ) : null}

            {selectedVersionReady ? (
              <div aria-label="View mode" className="pw-mode-switch" role="group">
                <button
                  aria-pressed={viewMode === "document"}
                  className="pw-mode-btn"
                  onClick={() => setViewMode("document")}
                  type="button"
                >
                  <FileText aria-hidden="true" size={12} />
                  Document
                </button>
                <button
                  aria-pressed={viewMode === "ledger"}
                  className="pw-mode-btn"
                  onClick={() => setViewMode("ledger")}
                  type="button"
                >
                  <LayoutList aria-hidden="true" size={12} />
                  Ledger
                </button>
              </div>
            ) : null}

            {canEditContent && selectedVersion ? (
              <button
                aria-label={
                  parseActionVersionId === selectedVersion.id
                    ? "Parsing in progress…"
                    : `${getParseActionLabel(selectedVersion)} ${selectedVersion.version_label}`
                }
                className={`pw-btn ${selectedVersionReady ? "pw-btn-secondary" : "pw-btn-primary"}`}
                disabled={parseActionVersionId === selectedVersion.id}
                onClick={() => handleParseVersion(selectedVersion)}
                type="button"
              >
                {parseActionVersionId === selectedVersion.id ? (
                  <>
                    <span className={`pw-spinner ${selectedVersionReady ? "" : "pw-spinner-light"}`} />
                    Parsing…
                  </>
                ) : (
                  <>
                    <Play aria-hidden="true" size={12} />
                    {getParseActionLabel(selectedVersion)}
                  </>
                )}
              </button>
            ) : null}
          </div>
        </div>

        {/* Surface Instances Sub-bar (only when a surface group has >1 entry) */}
        {selectedGroupEntries.length > 1 ? (
          <div aria-label="Surface instances" className="pw-instance-bar" role="tablist">
            {selectedGroupEntries.map((entry) => (
              <button
                aria-selected={entry.id === activeSurfaceId}
                className="pw-instance-tab"
                key={entry.id}
                onClick={() => {
                  setActiveSurfaceId(entry.id);
                  setSelectedInspector(null);
                  setSearchQuery("");
                  setTypeFilter("all");
                  if (selectedVersion) {
                    void loadSurface(selectedVersion.id, entry.id);
                  }
                }}
                role="tab"
                type="button"
              >
                {entry.label}
              </button>
            ))}
          </div>
        ) : null}

        {/* Search & Block-Type Filter Bar */}
        {selectedVersionReady && surfaceItems.length > 0 ? (
          <div className="pw-filter-bar">
            <div className="pw-search-wrap">
              <Search aria-hidden="true" className="pw-search-icon" size={13} />
              <input
                aria-label="Filter parsed blocks"
                className="pw-search-input"
                onChange={(event) => setSearchQuery(event.target.value)}
                placeholder="Filter clauses or text…"
                type="search"
                value={searchQuery}
              />
              {searchQuery ? (
                <button
                  aria-label="Clear search"
                  className="pw-search-clear"
                  onClick={() => setSearchQuery("")}
                  type="button"
                >
                  <X aria-hidden="true" size={12} />
                </button>
              ) : null}
            </div>

            <div aria-label="Filter by block type" className="pw-chip-group" role="group">
              {BLOCK_TYPE_FILTERS.map((filter) => (
                <button
                  aria-pressed={typeFilter === filter.key}
                  className="pw-filter-chip"
                  key={filter.key}
                  onClick={() => setTypeFilter(filter.key)}
                  type="button"
                >
                  <span>{filter.label}</span>
                  <span className="pw-filter-count pw-num">{typeCounts[filter.key] ?? 0}</span>
                </button>
              ))}
            </div>

            {hasActiveFilter ? (
              <div className="pw-filter-summary pw-num">
                <span>
                  Showing {filteredItems.length} of {surfaceItems.length} items
                </span>
                {filteredItems.length > 0 ? (
                  <button
                    className="pw-text-action"
                    onClick={() => {
                      setSearchQuery("");
                      setTypeFilter("all");
                    }}
                    type="button"
                  >
                    Reset
                  </button>
                ) : null}
              </div>
            ) : (
              <div className="pw-filter-summary">
                <span className="pw-kbd-hint">
                  <kbd className="pw-kbd">J</kbd>
                  <kbd className="pw-kbd">K</kbd>
                  <span>navigate</span>
                </span>
              </div>
            )}
          </div>
        ) : null}

        {/* Scrollable Document Reading Canvas */}
        <div className="pw-canvas-scroll">
          <div className="pw-canvas-inner">
            {error ? (
              <div className="pw-notice-strip pw-notice-error" role="alert">
                <div className="flex items-start gap-2">
                  <XCircle aria-hidden="true" size={15} style={{ flexShrink: 0, marginTop: "2px" }} />
                  <span>{error}</span>
                </div>
              </div>
            ) : null}

            {!canEditContent ? (
              <p className="pw-notice-strip pw-notice-neutral" role="note" style={{ margin: 0 }}>
                <span>
                  You have <strong>{projectRole || "viewer"}</strong> access to this project. Only editors,
                  admins, and owners can parse versions or manage AI obligation candidates.
                </span>
              </p>
            ) : null}

            {diagnostics.length > 0 && rightTab !== "inspector" ? (
              <div
                className={`pw-notice-strip ${errorCount > 0 ? "pw-notice-error" : "pw-notice-warning"}`}
              >
                <div className="flex items-start gap-2 min-w-0">
                  {errorCount > 0 ? (
                    <XCircle aria-hidden="true" size={15} style={{ flexShrink: 0, marginTop: "2px" }} />
                  ) : (
                    <AlertTriangle aria-hidden="true" size={15} style={{ flexShrink: 0, marginTop: "2px" }} />
                  )}
                  <span className="min-w-0">
                    <strong className="pw-num">
                      {diagnostics.length} {diagnostics.length === 1 ? "diagnostic" : "diagnostics"}:
                    </strong>{" "}
                    {diagnostics[0].message}
                    {diagnostics.length > 1 ? ` (+${diagnostics.length - 1} more)` : ""}
                  </span>
                </div>
                <button
                  className="pw-text-action"
                  onClick={() => setRightTab("inspector")}
                  style={{ flexShrink: 0, color: "inherit" }}
                  type="button"
                >
                  Inspect
                </button>
              </div>
            ) : null}

            {isWorkspaceLoading || isSurfaceLoading ? (
              <div className="pw-empty-panel" style={{ borderStyle: "solid" }}>
                <div className="flex items-center gap-2.5" style={{ fontSize: "13px", color: "var(--muted)" }}>
                  <span className="pw-spinner" />
                  <span>Loading extracted document surface…</span>
                </div>
              </div>
            ) : selectedVersionReady ? (
              <StructuredDocumentSheet
                candidatesByBlockId={candidatesByBlockId}
                filteredItems={filteredItems}
                hasActiveFilter={hasActiveFilter}
                itemRefs={itemRefs}
                onClearFilters={() => {
                  setSearchQuery("");
                  setTypeFilter("all");
                }}
                onFocusBlockObligations={handleFocusBlockObligations}
                onSelectBlock={(item) => setSelectedInspector({ kind: "block", item })}
                onSelectRow={(table, row) => setSelectedInspector({ kind: "row", table, row })}
                onSelectTable={(table) => setSelectedInspector({ kind: "table", table })}
                selectedInspector={selectedInspector}
                surfaceDetail={surfaceDetail}
                viewMode={viewMode}
              />
            ) : (
              <div className="pw-empty-panel" style={{ minHeight: "320px" }}>
                {selectedVersion?.parse_status === "failed" ? (
                  <XCircle aria-hidden="true" size={32} style={{ color: "var(--negative)" }} />
                ) : (
                  <Layers aria-hidden="true" size={32} style={{ color: "var(--muted)", opacity: 0.6 }} />
                )}
                <h3 style={{ margin: "4px 0 0", fontSize: "16px", fontWeight: 600, color: "var(--text)" }}>
                  {!selectedVersion
                    ? "No versions uploaded yet"
                    : selectedVersion.parse_status === "failed"
                      ? "Parse failed"
                      : "Not parsed yet"}
                </h3>
                <p style={{ margin: 0, fontSize: "13px", color: "var(--muted)", maxWidth: "360px", lineHeight: 1.55 }}>
                  {!selectedVersion
                    ? "Upload a DOCX or PDF version to this document to inspect parsed structure."
                    : selectedVersion.parse_status === "failed"
                      ? "Open the Inspector tab to review parse errors, fix the source file, and re-run parse."
                      : "Run parse to extract headings, clauses, tables, and prepare this version for compare."}
                </p>
                {canEditContent && selectedVersion && selectedVersion.parse_status !== "failed" ? (
                  <button
                    className="pw-btn pw-btn-primary"
                    disabled={parseActionVersionId === selectedVersion?.id}
                    onClick={() => handleParseVersion(selectedVersion)}
                    style={{ marginTop: "8px" }}
                    type="button"
                  >
                    <Play aria-hidden="true" size={12} />
                    {parseActionVersionId === selectedVersion?.id
                      ? "Parsing…"
                      : getParseActionLabel(selectedVersion)}
                  </button>
                ) : null}
              </div>
            )}
          </div>
        </div>
      </section>

      {/* ═══ RIGHT RAIL: Tabbed AI Obligations & Inspector ═══ */}
      <aside className="ws-pane pw-right-rail">
        <div aria-label="Workspace inspector" className="pw-inspector-tabs" role="tablist">
          <button
            aria-selected={rightTab === "obligations"}
            className="pw-inspector-tab"
            id="pw-tab-obligations"
            onClick={() => setRightTab("obligations")}
            role="tab"
            type="button"
          >
            <Sparkles aria-hidden="true" size={13} />
            <span>AI Obligations</span>
            {obligationTotal > 0 ? (
              <span className="pw-tab-count pw-num">{obligationTotal}</span>
            ) : null}
          </button>

          <button
            aria-selected={rightTab === "inspector"}
            className="pw-inspector-tab"
            id="pw-tab-inspector"
            onClick={() => setRightTab("inspector")}
            role="tab"
            type="button"
          >
            <FileSearch aria-hidden="true" size={13} />
            <span>Inspector</span>
            {diagnostics.length > 0 ? (
              <span
                className="pw-tab-count pw-num"
                style={{
                  background: errorCount > 0 ? "var(--pill-negative-bg)" : "var(--pill-warning-bg)",
                  color: errorCount > 0 ? "var(--pill-negative-ink)" : "var(--pill-warning-ink)"
                }}
              >
                {diagnostics.length}
              </span>
            ) : selectedInspector ? (
              <span aria-hidden="true" className="pw-status-dot" style={{ background: "var(--text)" }} />
            ) : null}
          </button>
        </div>

        <div className="pw-inspector-scroll">
          {rightTab === "obligations" ? (
            <div aria-labelledby="pw-tab-obligations" role="tabpanel">
              <RequirementCandidatePanel
                canEditContent={canEditContent}
                candidateResult={candidateResult}
                candidateStatusFilter={candidateStatusFilter}
                isActionDisabled={isWorkspaceLoading || isSurfaceLoading}
                isBatchProcessing={isBatchProcessing}
                isCandidatesLoading={isCandidatesLoading}
                isGeneratingCandidates={isGeneratingCandidates}
                onAccept={handleAcceptRequirementCandidate}
                onAcceptAllPending={handleAcceptAllPending}
                onGenerate={() => handleGenerateRequirementCandidates(false)}
                onLocateCandidateSource={handleLocateCandidateSource}
                onRegenerate={() => handleGenerateRequirementCandidates(true)}
                onReject={openRejectionDialog}
                onRejectAllPending={() => {
                  setRejectionTarget({ _batch: true });
                  setRejectionReason("");
                }}
                onSelectStatusFilter={setCandidateStatusFilter}
                pendingCandidateActionId={pendingCandidateActionId}
                selectedBlockId={selectedBlockId}
                selectedVersion={selectedVersion}
                surfaceItems={surfaceItems}
              />
            </div>
          ) : (
            <div aria-labelledby="pw-tab-inspector" role="tabpanel">
              <InspectorDetailPanel
                diagnostics={diagnostics}
                errorCount={errorCount}
                onClearSelection={() => setSelectedInspector(null)}
                selectedInspector={selectedInspector}
                selectedVersion={selectedVersion}
                warningCount={warningCount}
                workspace={workspace}
              />
            </div>
          )}
        </div>
      </aside>

      {/* Rejection Dialog */}
      {rejectionTarget ? (
        <div
          className="fixed inset-0 z-[80] flex items-center justify-center px-4 py-6"
          onClick={cancelRejection}
          style={{ background: "rgba(0,0,0,0.5)" }}
        >
          <div
            {...rejectionModalA11y.dialogProps}
            className="w-full max-w-xl p-6"
            onClick={(event) => event.stopPropagation()}
            style={{
              borderRadius: "10px",
              border: "1px solid var(--border)",
              background: "var(--surface)",
              boxShadow: "0 20px 60px rgba(0,0,0,0.16)"
            }}
          >
            <div className="space-y-2">
              <p className="text-[12px] font-semibold" style={{ color: "var(--negative)" }}>
                Confirm Rejection
              </p>
              <h2 className="text-[20px] font-semibold" id={rejectionModalA11y.titleId} style={{ color: "var(--text)" }}>
                Rejection Reason
              </h2>
              <p className="text-[15px] font-semibold" style={{ color: "var(--text)" }}>
                {rejectionTarget._batch
                  ? `Reject all ${candidateResult?.summary?.pending ?? 0} pending candidates?`
                  : `Reject ${rejectionTarget.requirement_code}?`}
              </p>
              <p className="text-[14px]" style={{ color: "var(--text-2)" }}>
                {rejectionTarget._batch
                  ? "All pending candidates will be marked as rejected."
                  : `"${rejectionTarget.title}" will be marked as rejected.`}
              </p>
            </div>
            <div className="mt-5 flex flex-col gap-2">
              <label className="text-[12px] font-semibold" htmlFor="parser-rejection-reason" style={{ color: "var(--text-2)" }}>
                Reason (optional)
              </label>
              <textarea
                className="w-full p-3 text-[14px]"
                id="parser-rejection-reason"
                onChange={(event) => setRejectionReason(event.target.value)}
                placeholder="Why is this being rejected?"
                rows={2}
                style={{
                  borderRadius: "8px",
                  border: "1px solid var(--control)",
                  background: "var(--ground)",
                  color: "var(--text)",
                  resize: "vertical"
                }}
                value={rejectionReason}
              />
            </div>
            <div className="mt-5 flex flex-wrap gap-3">
              <button
                className="pw-btn pw-btn-danger"
                onClick={() => {
                  if (rejectionTarget._batch) {
                    setRejectionTarget(null);
                    void handleRejectAllPending(rejectionReason);
                  } else {
                    void confirmRejection();
                  }
                }}
                type="button"
              >
                Reject
              </button>
              <button className="pw-btn pw-btn-secondary" onClick={cancelRejection} type="button">
                Cancel
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
