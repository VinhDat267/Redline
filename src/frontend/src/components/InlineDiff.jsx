import { useMemo, useState } from "react";
import { Columns2, FileText, Rows3 } from "lucide-react";

import { summarizeWordDelta } from "../lib/compareWorkspace";
import { computeWordDiff } from "../lib/textDiff";

const VIEW_MODES = {
  PLAIN: "plain",
  SIDE_BY_SIDE: "side-by-side",
  UNIFIED: "unified"
};

function DiffTokenSpan({ part }) {
  if (part.added) {
    return <span className="diff-token diff-token-added">{part.value}</span>;
  }

  if (part.removed) {
    return <span className="diff-token diff-token-removed">{part.value}</span>;
  }

  return <span className="diff-token">{part.value}</span>;
}

function SideBySideView({ oldText, newText, parts }) {
  const oldTokens = parts
    .filter((part) => !part.added)
    .map((part, i) => <DiffTokenSpan key={i} part={part} />);

  const newTokens = parts
    .filter((part) => !part.removed)
    .map((part, i) => <DiffTokenSpan key={i} part={part} />);

  return (
    <div className="idiff-halves">
      <div className="idiff-col">
        <p className="idiff-col-head">
          <span
            aria-hidden="true"
            className="pw-status-dot"
            style={{ background: "var(--del)", width: "6px", height: "6px" }}
          />
          <span>Old content</span>
        </p>
        <p className="diff-content idiff-prose">{oldText ? oldTokens : "\u2014"}</p>
      </div>
      <div className="idiff-col">
        <p className="idiff-col-head">
          <span
            aria-hidden="true"
            className="pw-status-dot"
            style={{ background: "var(--ins)", width: "6px", height: "6px" }}
          />
          <span>New content</span>
        </p>
        <p className="diff-content idiff-prose">{newText ? newTokens : "\u2014"}</p>
      </div>
    </div>
  );
}

function UnifiedView({ parts }) {
  return (
    <div className="idiff-col">
      <p className="idiff-col-head">
        <span>Unified Diff</span>
      </p>
      <p className="diff-content idiff-prose">
        {parts.map((part, i) => (
          <DiffTokenSpan key={i} part={part} />
        ))}
      </p>
    </div>
  );
}

function PlainView({ oldText, newText, oldIcon, newIcon }) {
  return (
    <div className="idiff-halves">
      <div className="idiff-col">
        <p className="idiff-col-head">
          {oldIcon}
          <span>Old content</span>
        </p>
        <p className="workspace-diff-copy idiff-prose">{oldText || "\u2014"}</p>
      </div>
      <div className="idiff-col">
        <p className="idiff-col-head">
          {newIcon}
          <span>New content</span>
        </p>
        <p className="workspace-diff-copy idiff-prose">{newText || "\u2014"}</p>
      </div>
    </div>
  );
}

export function InlineDiff({
  oldText,
  newText,
  oldIcon = null,
  newIcon = null,
  defaultMode = VIEW_MODES.SIDE_BY_SIDE
}) {
  const [viewMode, setViewMode] = useState(defaultMode);

  const hasContent = Boolean(oldText) || Boolean(newText);
  const hasBothSides = Boolean(oldText) && Boolean(newText);

  const parts = useMemo(
    () => (hasBothSides ? computeWordDiff(oldText, newText) : []),
    [hasBothSides, oldText, newText]
  );
  const wordDelta = useMemo(() => summarizeWordDelta(parts), [parts]);
  const hasDelta = wordDelta.addedWords > 0 || wordDelta.removedWords > 0;

  return (
    <div className="idiff-sheet">
      {hasContent && hasBothSides ? (
        <div className="idiff-bar">
          <div className="idiff-bar-meta">
            <span>{viewMode === VIEW_MODES.PLAIN ? "Plain comparison" : "Word-level redline"}</span>
            {hasDelta ? (
              <span aria-label="Word changes" className="idiff-delta-stat cw-num">
                {wordDelta.addedWords > 0 ? (
                  <span className="idiff-delta-add">+{wordDelta.addedWords}</span>
                ) : null}
                {wordDelta.removedWords > 0 ? (
                  <span className="idiff-delta-del">−{wordDelta.removedWords}</span>
                ) : null}
                <span>words</span>
              </span>
            ) : null}
          </div>

          <div aria-label="Diff view mode" className="idiff-modes" role="group">
            <button
              aria-pressed={viewMode === VIEW_MODES.SIDE_BY_SIDE}
              className="idiff-mode-btn"
              onClick={() => setViewMode(VIEW_MODES.SIDE_BY_SIDE)}
              title="Side-by-side with word highlighting"
              type="button"
            >
              <Columns2 aria-hidden="true" size={12} />
              <span>Side-by-side</span>
            </button>
            <button
              aria-pressed={viewMode === VIEW_MODES.UNIFIED}
              className="idiff-mode-btn"
              onClick={() => setViewMode(VIEW_MODES.UNIFIED)}
              title="Unified inline diff"
              type="button"
            >
              <Rows3 aria-hidden="true" size={12} />
              <span>Unified</span>
            </button>
            <button
              aria-pressed={viewMode === VIEW_MODES.PLAIN}
              className="idiff-mode-btn"
              onClick={() => setViewMode(VIEW_MODES.PLAIN)}
              title="Plain text (no highlighting)"
              type="button"
            >
              <FileText aria-hidden="true" size={12} />
              <span>Plain</span>
            </button>
          </div>
        </div>
      ) : null}

      {!hasContent ? (
        <div className="idiff-halves">
          <div className="idiff-col">
            <p className="idiff-col-head">Old content</p>
            <p className="workspace-diff-copy idiff-prose">{"\u2014"}</p>
          </div>
          <div className="idiff-col">
            <p className="idiff-col-head">New content</p>
            <p className="workspace-diff-copy idiff-prose">{"\u2014"}</p>
          </div>
        </div>
      ) : !hasBothSides ? (
        <PlainView newIcon={newIcon} newText={newText} oldIcon={oldIcon} oldText={oldText} />
      ) : viewMode === VIEW_MODES.UNIFIED ? (
        <UnifiedView parts={parts} />
      ) : viewMode === VIEW_MODES.SIDE_BY_SIDE ? (
        <SideBySideView newText={newText} oldText={oldText} parts={parts} />
      ) : (
        <PlainView newIcon={newIcon} newText={newText} oldIcon={oldIcon} oldText={oldText} />
      )}
    </div>
  );
}

export { VIEW_MODES };
