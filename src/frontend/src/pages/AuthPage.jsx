import { startTransition, useCallback, useEffect, useRef, useState } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { AlertCircle, ArrowLeft, Check, Eye, EyeOff } from "lucide-react";

import { useAuth } from "../auth/AuthContext";
import BrandMark from "../components/BrandMark";

const LOGIN_MODE = "login";
const REGISTER_MODE = "register";
const MIN_PASSWORD_LENGTH = 8;
const GOOGLE_IDENTITY_SCRIPT_SRC = "https://accounts.google.com/gsi/client";

let googleIdentityScriptPromise = null;

const SHOWCASE_CLAUSES = [
  {
    id: "1.4",
    title: "Services",
    changeType: "mod",
    changeLabel: "Modified",
    reviewed: true,
  },
  {
    id: "2.1",
    title: "Confidentiality",
    changeType: "mod",
    changeLabel: "Modified",
    reviewed: true,
  },
  {
    id: "4.2",
    title: "Payment terms",
    changeType: "mod",
    changeLabel: "Modified",
    interactive: true,
    position: "4 of 12",
    riskLevel: "medium",
    riskLabel: "Risk: medium",
    sources: "Sources: §4.2 v1.0, §4.2 v2.0",
    aiNote:
      "Net payment window doubles from 30 to 60 days while late-payment interest drops by half. Confirm cash-flow approval with Finance.",
    reviewerInitials: "DK",
    reviewerStatus: "In review",
    reviewerStatusTone: "warning",
    reviewerComment: "Checking with Finance on 45-day counter-proposal before sign-off.",
    renderDiff: () => (
      <>
        Undisputed invoices are payable within{" "}
        <del className="whitespace-nowrap rounded-sm bg-[#FFEDEA] px-0.5 text-[#C4242A] line-through decoration-[1.5px]">
          thirty (30)
        </del>{" "}
        <ins className="whitespace-nowrap rounded-sm bg-[#EAF1FB] px-0.5 text-[#1D5FBF] underline decoration-[1.5px] underline-offset-[3px]">
          sixty (60)
        </ins>{" "}
        calendar days of receipt. Overdue amounts accrue interest at{" "}
        <del className="whitespace-nowrap rounded-sm bg-[#FFEDEA] px-0.5 text-[#C4242A] line-through decoration-[1.5px]">
          1.5%
        </del>{" "}
        <ins className="whitespace-nowrap rounded-sm bg-[#EAF1FB] px-0.5 text-[#1D5FBF] underline decoration-[1.5px] underline-offset-[3px]">
          0.75%
        </ins>{" "}
        per month.
      </>
    ),
  },
  {
    id: "5.4",
    title: "Data security",
    changeType: "ins",
    changeLabel: "Added",
    interactive: true,
    position: "6 of 12",
    riskLevel: "high",
    riskLabel: "Risk: high",
    sources: "Sources: §5.4 v2.0 (new clause)",
    aiNote:
      "New sub-processor clause permits cross-border hosting changes with only 14 days' notice and no objection window.",
    reviewerInitials: "LN",
    reviewerStatus: "Send back",
    reviewerStatusTone: "negative",
    reviewerComment: "Require 30 days' written notice and right to object on security grounds.",
    renderDiff: () => (
      <>
        <ins className="rounded-sm bg-[#EAF1FB] px-0.5 text-[#1D5FBF] underline decoration-[1.5px] underline-offset-[3px]">
          Vendor may appoint regional sub-processors and transfer Customer Data upon 14 days&apos; portal notice
          without prior written consent.
        </ins>
      </>
    ),
  },
  {
    id: "7.2",
    title: "Limitation of liability",
    changeType: "mod",
    changeLabel: "Modified",
    interactive: true,
    position: "8 of 12",
    riskLevel: "high",
    riskLabel: "Risk: high",
    sources: "Sources: §7.2 v1.0, §7.2 v2.0",
    aiNote:
      "The liability cap falls from 12 to 6 months of fees, and gross negligence is no longer carved out. Ask to restore both.",
    reviewerInitials: "LN",
    reviewerStatus: "Resolved",
    reviewerStatusTone: "positive",
    reviewerComment: "Send back: keep the 12-month cap and restore the gross negligence carve-out.",
    renderDiff: () => (
      <>
        Each party&apos;s total liability under this Agreement is limited to the fees paid in the{" "}
        <del className="whitespace-nowrap rounded-sm bg-[#FFEDEA] px-0.5 text-[#C4242A] line-through decoration-[1.5px]">
          twelve (12)
        </del>{" "}
        <ins className="whitespace-nowrap rounded-sm bg-[#EAF1FB] px-0.5 text-[#1D5FBF] underline decoration-[1.5px] underline-offset-[3px]">
          six (6)
        </ins>{" "}
        months before the claim. This limit does not apply to breach of confidentiality
        <del className="whitespace-nowrap rounded-sm bg-[#FFEDEA] px-0.5 text-[#C4242A] line-through decoration-[1.5px]">
          , gross negligence
        </del>{" "}
        or wilful misconduct. Neither party is liable for{" "}
        <ins className="whitespace-nowrap rounded-sm bg-[#EAF1FB] px-0.5 text-[#1D5FBF] underline decoration-[1.5px] underline-offset-[3px]">
          indirect or{" "}
        </ins>
        consequential loss.
      </>
    ),
  },
  {
    id: "9.4",
    title: "Termination",
    changeType: "del",
    changeLabel: "Removed",
    reviewed: false,
  },
  {
    id: "12.1",
    title: "Governing law",
    changeType: "mod",
    changeLabel: "Modified",
    reviewed: true,
  },
];

function validateAuthForm(mode, form) {
  const email = form.email.trim();
  const displayName = form.displayName.trim();

  if (!email) {
    return "Email is required.";
  }

  if (mode === REGISTER_MODE && !displayName) {
    return "Display name is required.";
  }

  if (!form.password) {
    return "Password is required.";
  }

  if (form.password.length < MIN_PASSWORD_LENGTH) {
    return `Password must be at least ${MIN_PASSWORD_LENGTH} characters.`;
  }

  return "";
}

const FIELD_CLASS =
  "auth-input h-11 w-full rounded-[7px] border border-[#D4D4D4] bg-white px-3.5 text-[15px] text-[#0A0A0A] placeholder-[#8A8A8A] outline-none transition-colors hover:border-[#A3A3A3] focus:border-[#0A0A0A] focus:ring-2 focus:ring-[#0A0A0A]/10";
const LABEL_CLASS = "text-[13.5px] font-medium text-[#0A0A0A]";

function getGoogleClientId() {
  const raw = import.meta.env.VITE_GOOGLE_CLIENT_ID?.trim() ?? "";
  if (
    raw.length >= 2 &&
    ((raw.startsWith('"') && raw.endsWith('"')) || (raw.startsWith("'") && raw.endsWith("'")))
  ) {
    return raw.slice(1, -1).trim();
  }
  return raw;
}

export function sanitizeNextPath(rawPath) {
  if (typeof rawPath !== "string") {
    return "/dashboard";
  }
  const trimmed = rawPath.trim();
  if (
    // eslint-disable-next-line no-control-regex
    /[\u0000-\u001f\u007f]/.test(trimmed) ||
    !trimmed.startsWith("/") ||
    trimmed.startsWith("//") ||
    trimmed.startsWith("/\\") ||
    /^\/login(?:[/?#]|$)/i.test(trimmed)
  ) {
    return "/dashboard";
  }
  return trimmed;
}

function loadGoogleIdentityScript() {
  if (window.google?.accounts?.id) {
    return Promise.resolve();
  }

  if (googleIdentityScriptPromise) {
    return googleIdentityScriptPromise;
  }

  googleIdentityScriptPromise = new Promise((resolve, reject) => {
    const fail = (message, scriptNode = null) => {
      googleIdentityScriptPromise = null;
      if (scriptNode) {
        scriptNode.dataset.redlineLoadState = "error";
        scriptNode.remove();
      }
      reject(new Error(message));
    };

    const succeed = (scriptNode = null) => {
      if (scriptNode) {
        scriptNode.dataset.redlineLoadState = "loaded";
      }
      if (window.google?.accounts?.id) {
        resolve();
        return;
      }
      fail("Google sign-in is not available.", scriptNode);
    };

    const existingScript = document.querySelector(`script[src="${GOOGLE_IDENTITY_SCRIPT_SRC}"]`);
    if (existingScript) {
      if (existingScript.dataset.redlineLoadState === "error") {
        existingScript.remove();
      } else if (existingScript.dataset.redlineLoadState === "loaded") {
        succeed(existingScript);
        return;
      } else {
        existingScript.addEventListener("load", () => succeed(existingScript), { once: true });
        existingScript.addEventListener(
          "error",
          () => fail("Google sign-in failed to load.", existingScript),
          { once: true }
        );
        return;
      }
    }

    const script = document.createElement("script");
    script.src = GOOGLE_IDENTITY_SCRIPT_SRC;
    script.async = true;
    script.defer = true;
    script.onload = () => succeed(script);
    script.onerror = () => fail("Google sign-in failed to load.", script);
    document.head.appendChild(script);
  });

  return googleIdentityScriptPromise;
}

function GoogleSignInButton({ disabled = false, mode = LOGIN_MODE, onCredential, onError }) {
  const clientId = getGoogleClientId();
  const wrapperRef = useRef(null);
  const buttonContainerRef = useRef(null);
  const initializedClientIdRef = useRef("");
  const onCredentialRef = useRef(onCredential);
  const onErrorRef = useRef(onError);
  const [status, setStatus] = useState("loading");
  const [retryCount, setRetryCount] = useState(0);
  const [containerWidth, setContainerWidth] = useState(400);

  useEffect(() => {
    onCredentialRef.current = onCredential;
    onErrorRef.current = onError;
  }, [onCredential, onError]);

  useEffect(() => {
    const node = wrapperRef.current;
    if (!node || typeof window === "undefined" || !("ResizeObserver" in window)) {
      return undefined;
    }

    const observer = new window.ResizeObserver(() => {
      const measured = Math.round(node.getBoundingClientRect().width);
      if (measured > 0) {
        const clamped = Math.min(400, Math.max(200, measured));
        setContainerWidth((prev) => (prev === clamped ? prev : clamped));
      }
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (!clientId) return undefined;

    let isCancelled = false;

    async function initGoogle() {
      try {
        await loadGoogleIdentityScript();
        if (isCancelled) return;

        const googleIdentity = window.google?.accounts?.id;
        if (
          !googleIdentity ||
          typeof googleIdentity.initialize !== "function" ||
          typeof googleIdentity.renderButton !== "function"
        ) {
          throw new Error("Google sign-in is not available.");
        }

        if (initializedClientIdRef.current !== clientId) {
          googleIdentity.initialize({
            client_id: clientId,
            ux_mode: "popup",
            callback: (response) => {
              if (response?.credential) {
                onCredentialRef.current(response.credential);
                return;
              }
              onErrorRef.current("Google did not return a credential. Please try again.");
            },
          });
          initializedClientIdRef.current = clientId;
        }

        if (!isCancelled) {
          setStatus("ready");
        }
      } catch (error) {
        if (!isCancelled) {
          setStatus("error");
          onErrorRef.current(error?.message || "Google sign-in failed to load.");
        }
      }
    }

    initGoogle();
    return () => {
      isCancelled = true;
    };
  }, [clientId, retryCount]);

  useEffect(() => {
    if (status !== "ready") return;
    const container = buttonContainerRef.current;
    const googleIdentity = window.google?.accounts?.id;
    if (!container || !googleIdentity || typeof googleIdentity.renderButton !== "function") {
      return;
    }

    container.innerHTML = "";
    googleIdentity.renderButton(container, {
      type: "standard",
      theme: "outline",
      size: "large",
      text: mode === REGISTER_MODE ? "signup_with" : "continue_with",
      shape: "rectangular",
      logo_alignment: "left",
      width: containerWidth,
    });
  }, [status, mode, containerWidth]);

  if (!clientId) return null;

  function handleRetry() {
    initializedClientIdRef.current = "";
    onErrorRef.current("");
    setStatus("loading");
    setRetryCount((count) => count + 1);
  }

  return (
    <div ref={wrapperRef} className="w-full">
      {status === "error" ? (
        <button
          type="button"
          disabled={disabled}
          onClick={handleRetry}
          className="h-10 w-full flex items-center justify-center rounded-[7px] border border-[#D4D4D4] bg-[#F8F8F8] text-[14px] font-medium text-[#0A0A0A] cursor-pointer transition-colors hover:bg-[#EEEEEE] disabled:opacity-50 disabled:cursor-not-allowed"
        >
          Retry Google sign-in
        </button>
      ) : (
        <div
          className={`relative min-h-[40px] w-full flex items-center justify-center ${
            disabled ? "pointer-events-none opacity-50" : ""
          }`}
          aria-disabled={disabled || status !== "ready" ? "true" : undefined}
        >
          {status === "loading" && (
            <div
              role="status"
              className="h-10 w-full flex items-center justify-center rounded-[7px] border border-[#E6E6E6] bg-[#F8F8F8] text-[13.5px] text-[#6B6B6B]"
            >
              Loading Google sign-in…
            </div>
          )}
          <div
            ref={buttonContainerRef}
            className={status === "ready" ? "w-full flex justify-center" : "hidden"}
          />
        </div>
      )}
    </div>
  );
}

function getChangeBadgeClasses(changeType) {
  if (changeType === "ins") {
    return "bg-[#EAF1FB] text-[#1D5FBF]";
  }
  if (changeType === "del") {
    return "bg-[#FFEDEA] text-[#C4242A]";
  }
  return "bg-[#EEEEEE] text-[#3D3D3D]";
}

function getReviewerStatusClasses(tone) {
  if (tone === "positive") {
    return { pill: "bg-[#DCFAE5] text-[#04250E]", dot: "bg-[#2E7D32]" };
  }
  if (tone === "negative") {
    return { pill: "bg-[#FFEDEA] text-[#831C1E]", dot: "bg-[#C4242A]" };
  }
  return { pill: "bg-[#FFFBEB] text-[#92400E] shadow-[inset_0_0_0_1px_#FDE68A]", dot: "bg-[#B45309]" };
}

/* Right-hand interactive product window: the real compare & review workspace in miniature. */
function InteractiveShowcasePanel() {
  const [selectedClauseId, setSelectedClauseId] = useState("7.2");
  const activeClause =
    SHOWCASE_CLAUSES.find((item) => item.id === selectedClauseId && item.interactive) ??
    SHOWCASE_CLAUSES.find((item) => item.id === "7.2");
  const reviewerTone = getReviewerStatusClasses(activeClause.reviewerStatusTone);

  return (
    <aside
      aria-label="Example: compare workspace for Master Services Agreement drafts"
      className="auth-showcase-ground hidden lg:flex flex-col justify-center border-l border-[#E6E6E6] px-8 xl:px-12 py-10 overflow-hidden"
    >
      <div className="mx-auto w-full max-w-[740px]">
        <div
          className="auth-window-shadow rounded-[12px] bg-white overflow-hidden"
          style={{ fontVariantNumeric: "tabular-nums" }}
        >
          {/* Workspace top navigation bar */}
          <div className="flex items-center gap-3 h-11 px-4 border-b border-[#0A0A0A]/[0.08]">
            <span className="inline-flex items-center gap-2 text-[13px] font-medium text-[#0A0A0A]">
              <BrandMark size={20} />
              Redline
            </span>
            <span className="h-3.5 w-px bg-[#0A0A0A]/[0.12]" aria-hidden="true" />
            <span className="text-[12.5px] text-[#6B6B6B] truncate">Vendor agreements</span>
            <div className="ml-auto flex items-center gap-1 text-[12px]" aria-hidden="true">
              <span className="hidden xl:inline-block px-2 py-1 rounded-[5px] text-[#6B6B6B]">Parser</span>
              <span className="px-2 py-1 rounded-[5px] bg-[#0A0A0A]/[0.07] font-medium text-[#0A0A0A]">Compare</span>
              <span className="hidden xl:inline-block px-2 py-1 rounded-[5px] text-[#6B6B6B]">Review</span>
              <span className="hidden xl:inline-block px-2 py-1 rounded-[5px] text-[#6B6B6B]">Q&amp;A</span>
            </div>
            <span className="inline-flex items-center h-[22px] px-2 rounded-full text-[11.5px] font-medium text-[#6B6B6B] shadow-[inset_0_0_0_1px_rgba(10,10,10,0.12)]">
              Example
            </span>
          </div>

          {/* Compare run summary toolbar */}
          <div className="flex flex-wrap items-center justify-between gap-2 min-h-[40px] px-4 py-2 border-b border-[#0A0A0A]/[0.08] bg-[#FAFAFA] text-[12px]">
            <div className="flex items-center gap-1.5 text-[#6B6B6B]">
              <span className="font-medium text-[#0A0A0A]">Master Services Agreement</span>
              <span>/</span>
              <code
                className="text-[11.5px] font-medium text-[#0A0A0A]"
                style={{ fontFamily: "var(--font-app-mono)" }}
              >
                v1.0 → v2.0
              </code>
            </div>
            <div className="flex items-center gap-3 text-[11.5px] text-[#6B6B6B]">
              <span>
                <strong className="font-medium text-[#0A0A0A]">12</strong> changes
              </span>
              <span className="inline-flex items-center gap-1">
                <span className="h-1.5 w-1.5 rounded-full bg-[#1D5FBF]" aria-hidden="true" />
                4 added
              </span>
              <span className="inline-flex items-center gap-1">
                <span className="h-1.5 w-1.5 rounded-full bg-[#C4242A]" aria-hidden="true" />
                3 removed
              </span>
              <span className="hidden xl:inline-flex items-center gap-1">
                <span className="h-1.5 w-1.5 rounded-full bg-[#737373]" aria-hidden="true" />
                5 modified
              </span>
            </div>
          </div>

          {/* Two-pane workspace body */}
          <div className="grid grid-cols-[204px_minmax(0,1fr)] xl:grid-cols-[242px_minmax(0,1fr)] min-h-[420px]">
            {/* Left Clause Queue */}
            <div className="flex flex-col border-r border-[#0A0A0A]/[0.08] bg-[#F8F8F8]">
              <ul className="m-0 py-1.5 px-0 list-none flex-1" aria-label="Changed clauses">
                {SHOWCASE_CLAUSES.map((clause) => {
                  const isSelected = clause.id === activeClause.id;
                  const badgeClasses = getChangeBadgeClasses(clause.changeType);

                  if (clause.interactive) {
                    return (
                      <li key={clause.id}>
                        <button
                          type="button"
                          aria-pressed={isSelected}
                          onClick={() => setSelectedClauseId(clause.id)}
                          className={`relative w-full grid grid-cols-[32px_minmax(0,1fr)_auto] items-center gap-1.5 h-9 px-3 border-none text-left text-[12.5px] cursor-pointer transition-colors ${
                            isSelected
                              ? "bg-white font-medium text-[#0A0A0A] shadow-[inset_0_1px_0_rgba(10,10,10,0.08),inset_0_-1px_0_rgba(10,10,10,0.08)]"
                              : "bg-transparent text-[#1F1F1F] hover:bg-white/80"
                          }`}
                        >
                          {isSelected && (
                            <span className="absolute left-0 top-0 bottom-0 w-[2.5px] bg-[#0A0A0A]" aria-hidden="true" />
                          )}
                          <code
                            className="text-[11.5px] text-[#525252]"
                            style={{ fontFamily: "var(--font-app-mono)" }}
                          >
                            {clause.id}
                          </code>
                          <span className="truncate">{clause.title}</span>
                          <span className={`px-1.5 py-0.5 rounded-[4px] text-[10.5px] font-medium leading-none ${badgeClasses}`}>
                            {clause.changeLabel}
                          </span>
                        </button>
                      </li>
                    );
                  }

                  return (
                    <li
                      key={clause.id}
                      className="grid grid-cols-[32px_minmax(0,1fr)_auto] items-center gap-1.5 h-9 px-3 text-[12.5px] text-[#737373] opacity-75"
                    >
                      <code className="text-[11.5px] text-[#8A8A8A]" style={{ fontFamily: "var(--font-app-mono)" }}>
                        {clause.id}
                      </code>
                      <span className="truncate">{clause.title}</span>
                      <span className="inline-flex items-center gap-1">
                        {clause.reviewed && (
                          <Check size={11} className="text-[#2E7D32] shrink-0" aria-hidden="true" />
                        )}
                        <span className={`px-1.5 py-0.5 rounded-[4px] text-[10.5px] font-medium leading-none ${badgeClasses}`}>
                          {clause.changeLabel}
                        </span>
                      </span>
                    </li>
                  );
                })}
              </ul>
              <p className="px-3 py-2.5 border-t border-[#0A0A0A]/[0.07] text-[11px] text-[#6B6B6B]">
                Select §4.2, §5.4 or §7.2 to inspect.
              </p>
            </div>

            {/* Right Clause Detail & Review Pane */}
            <div className="flex flex-col gap-4 p-5 xl:p-6 bg-white">
              <div className="flex flex-wrap items-center gap-2">
                <p className="m-0 inline-flex items-baseline gap-2 text-[15.5px] font-semibold tracking-[-0.01em] text-[#0A0A0A]">
                  <code className="text-[13px] font-normal text-[#6B6B6B]" style={{ fontFamily: "var(--font-app-mono)" }}>
                    {activeClause.id}
                  </code>
                  <span>{activeClause.title}</span>
                </p>
                <span
                  className={`inline-flex items-center h-[21px] px-2 rounded-[5px] text-[11.5px] font-medium ${getChangeBadgeClasses(
                    activeClause.changeType
                  )}`}
                >
                  {activeClause.changeLabel}
                </span>
                <span className="ml-auto inline-flex items-center gap-1 text-[11.5px] text-[#6B6B6B]">
                  <span>{activeClause.position}</span>
                  <kbd className="px-1.5 py-0.5 rounded-[4px] text-[10.5px] font-sans text-[#6B6B6B] shadow-[inset_0_0_0_1px_rgba(10,10,10,0.14)]">
                    J
                  </kbd>
                  <kbd className="px-1.5 py-0.5 rounded-[4px] text-[10.5px] font-sans text-[#6B6B6B] shadow-[inset_0_0_0_1px_rgba(10,10,10,0.14)]">
                    K
                  </kbd>
                </span>
              </div>

              {/* Blackline contract diff */}
              <p className="m-0 text-[14.5px] leading-[1.72] text-[#0A0A0A]">
                {activeClause.renderDiff()}
              </p>

              {/* Grounded AI draft note */}
              <div className="rounded-[8px] bg-[#F8F8F8] p-3.5 shadow-[inset_0_0_0_1px_rgba(10,10,10,0.08)] flex flex-col gap-1.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[12px] font-medium text-[#525252]">AI draft note</span>
                  <span
                    className={`inline-flex items-center h-[21px] px-2 rounded-[5px] text-[11.5px] font-medium ${
                      activeClause.riskLevel === "high"
                        ? "bg-[#FFEDEA] text-[#831C1E]"
                        : "bg-[#FFFBEB] text-[#92400E] shadow-[inset_0_0_0_1px_#FDE68A]"
                    }`}
                  >
                    {activeClause.riskLabel}
                  </span>
                </div>
                <p className="m-0 text-[13px] leading-[1.55] text-[#1F1F1F]">{activeClause.aiNote}</p>
                <p
                  className="m-0 text-[11.5px] text-[#6B6B6B]"
                  style={{ fontFamily: "var(--font-app-mono)" }}
                >
                  {activeClause.sources}
                </p>
              </div>

              {/* Reviewer decision footer */}
              <div className="mt-auto pt-3 border-t border-[#0A0A0A]/[0.08] flex flex-col gap-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-2 text-[12px] text-[#6B6B6B]">
                    <span className="inline-grid place-items-center h-5 w-5 rounded-full bg-[#0A0A0A]/[0.08] text-[10px] font-semibold text-[#0A0A0A]">
                      {activeClause.reviewerInitials}
                    </span>
                    Reviewer decision
                  </span>
                  <span
                    className={`inline-flex items-center gap-1.5 h-6 px-2.5 rounded-[5px] text-[11.5px] font-medium ${reviewerTone.pill}`}
                  >
                    <span className={`h-1.5 w-1.5 rounded-full ${reviewerTone.dot}`} aria-hidden="true" />
                    {activeClause.reviewerStatus}
                  </span>
                </div>
                <div className="rounded-[6px] bg-[#FAFAFA] px-3 py-2 text-[12.5px] leading-snug text-[#262626] shadow-[inset_0_0_0_1px_rgba(10,10,10,0.09)]">
                  {activeClause.reviewerComment}
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* Quiet ledger fact bar under the window */}
        <div className="mt-5 flex flex-wrap items-center justify-between gap-x-6 gap-y-2 px-1 text-[12.5px] text-[#525252]">
          <span>Deterministic clause diff</span>
          <span className="h-3 w-px bg-[#0A0A0A]/[0.14]" aria-hidden="true" />
          <span>Cited AI draft notes</span>
          <span className="h-3 w-px bg-[#0A0A0A]/[0.14]" aria-hidden="true" />
          <span>Every decision confirmed by a reviewer</span>
        </div>
      </div>
    </aside>
  );
}

/* Auth Page */
export function AuthPage() {
  const { isAuthenticated, isAuthReady, login, loginWithGoogle, register } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [mode, setMode] = useState(() =>
    new URLSearchParams(location.search).get("mode") === REGISTER_MODE ? REGISTER_MODE : LOGIN_MODE
  );
  const [form, setForm] = useState({
    email: "",
    displayName: "",
    password: ""
  });
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState("");
  const signInTabRef = useRef(null);
  const createAccountTabRef = useRef(null);
  const nextPath = sanitizeNextPath(location.state?.from);
  const isVerifyEmailRedirect = /^\/verify-email(?:[#]|$)/i.test(nextPath);
  const hasGoogleAuth = Boolean(getGoogleClientId());

  const handleGoogleCredential = useCallback(async (credential) => {
    setError("");
    setIsSubmitting(true);

    try {
      await loginWithGoogle(credential);
      startTransition(() => {
        navigate(nextPath, { replace: true });
      });
    } catch (submissionError) {
      setError(submissionError.message);
    } finally {
      setIsSubmitting(false);
    }
  }, [loginWithGoogle, navigate, nextPath]);

  const handleGoogleError = useCallback((message) => {
    setError(message);
  }, []);

  if (!isAuthReady) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-white" role="status">
        <div className="flex flex-col items-center gap-3">
          <BrandMark size={40} />
          <p className="text-[14px] text-[#6B6B6B]">Checking your session…</p>
        </div>
      </div>
    );
  }

  if (isAuthenticated) {
    return <Navigate replace to={nextPath} />;
  }

  const isRegisterMode = mode === REGISTER_MODE;
  const passwordLengthSatisfied = form.password.length >= MIN_PASSWORD_LENGTH;

  function updateField(fieldName, value) {
    setForm((currentForm) => ({
      ...currentForm,
      [fieldName]: value
    }));
  }

  function switchMode(newMode) {
    setError("");
    setMode(newMode);
  }

  function handleTabKeyDown(event) {
    if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
      event.preventDefault();
      const targetMode = mode === LOGIN_MODE ? REGISTER_MODE : LOGIN_MODE;
      switchMode(targetMode);
      const targetRef = targetMode === LOGIN_MODE ? signInTabRef : createAccountTabRef;
      targetRef.current?.focus();
    }
  }

  async function handleSubmit(event) {
    event.preventDefault();
    const validationError = validateAuthForm(mode, form);
    if (validationError) {
      setError(validationError);
      return;
    }

    setError("");
    setIsSubmitting(true);

    try {
      if (isRegisterMode) {
        await register({
          email: form.email.trim(),
          display_name: form.displayName.trim(),
          password: form.password
        });
      } else {
        await login({
          email: form.email.trim(),
          password: form.password
        });
      }

      startTransition(() => {
        navigate(nextPath, { replace: true });
      });
    } catch (submissionError) {
      setError(submissionError.message);
    } finally {
      setIsSubmitting(false);
    }
  }

  const titles = {
    [LOGIN_MODE]: {
      heading: "Sign in to Redline",
      sub: "Open your projects, compare runs and reviews.",
    },
    [REGISTER_MODE]: {
      heading: "Create your account",
      sub: "An account holds your projects, drafts and reviews.",
    },
  };

  return (
    <div
      className="min-h-screen grid bg-white text-[#0A0A0A] lg:grid-cols-[minmax(440px,45%)_minmax(0,1fr)]"
      style={{ fontFamily: "var(--font-app)" }}
    >
      <div className="flex min-h-screen flex-col px-6 py-6 sm:px-10 bg-white">
        <header className="flex items-center justify-between gap-4">
          <a
            className="inline-flex w-fit items-center gap-2.5 text-[16.5px] font-semibold tracking-[-0.01em] text-[#0A0A0A] no-underline"
            href="/"
          >
            <BrandMark size={28} />
            Redline
          </a>
          <a
            className="inline-flex items-center gap-1.5 text-[13px] font-medium text-[#6B6B6B] no-underline transition-colors hover:text-[#0A0A0A]"
            href="/"
          >
            <ArrowLeft size={14} aria-hidden="true" />
            Overview
          </a>
        </header>

        <main className="flex flex-1 flex-col items-center justify-center py-10">
          <div className="w-full max-w-[400px]">
            {/* Top segmented mode switcher */}
            <div
              role="tablist"
              aria-label="Authentication mode"
              className="grid grid-cols-2 rounded-[8px] bg-[#F3F3F3] p-1 border border-[#E6E6E6]/90"
            >
              <button
                ref={signInTabRef}
                type="button"
                role="tab"
                id="auth-tab-login"
                aria-selected={!isRegisterMode}
                tabIndex={!isRegisterMode ? 0 : -1}
                onClick={() => switchMode(LOGIN_MODE)}
                onKeyDown={handleTabKeyDown}
                className={`h-9 rounded-[6px] border-none text-[13.5px] font-medium cursor-pointer transition-all ${
                  !isRegisterMode
                    ? "bg-white text-[#0A0A0A] shadow-[0_1px_2px_rgba(10,10,10,0.08),0_0_0_1px_rgba(10,10,10,0.06)]"
                    : "bg-transparent text-[#6B6B6B] hover:text-[#0A0A0A]"
                }`}
              >
                Sign in
              </button>
              <button
                ref={createAccountTabRef}
                type="button"
                role="tab"
                id="auth-tab-register"
                aria-selected={isRegisterMode}
                tabIndex={isRegisterMode ? 0 : -1}
                onClick={() => switchMode(REGISTER_MODE)}
                onKeyDown={handleTabKeyDown}
                className={`h-9 rounded-[6px] border-none text-[13.5px] font-medium cursor-pointer transition-all ${
                  isRegisterMode
                    ? "bg-white text-[#0A0A0A] shadow-[0_1px_2px_rgba(10,10,10,0.08),0_0_0_1px_rgba(10,10,10,0.06)]"
                    : "bg-transparent text-[#6B6B6B] hover:text-[#0A0A0A]"
                }`}
              >
                Create account
              </button>
            </div>

            <div className="mt-6">
              <h1 className="text-[26px] sm:text-[28px] font-semibold leading-[1.15] tracking-[-0.02em] text-[#0A0A0A]">
                {titles[mode].heading}
              </h1>
              <p className="mt-1.5 text-[14.5px] leading-relaxed text-[#525252]">{titles[mode].sub}</p>
            </div>

            {isVerifyEmailRedirect && (
              <p
                role="status"
                className="mt-4 rounded-[8px] border border-[#E6E6E6] bg-[#F8F8F8] px-3.5 py-2.5 text-[13.5px] leading-relaxed text-[#0A0A0A]"
              >
                Sign in to the account you registered to confirm this email address.
              </p>
            )}

            {hasGoogleAuth && (
              <div className="mt-6">
                <GoogleSignInButton
                  disabled={isSubmitting}
                  mode={mode}
                  onCredential={handleGoogleCredential}
                  onError={handleGoogleError}
                />
                <div className="my-5 flex items-center gap-3">
                  <div className="h-px flex-1 bg-[#E6E6E6]" />
                  <span className="text-[12px] font-medium text-[#737373]">or</span>
                  <div className="h-px flex-1 bg-[#E6E6E6]" />
                </div>
              </div>
            )}

            <form
              onSubmit={handleSubmit}
              className={`${hasGoogleAuth ? "" : "mt-6"} flex flex-col gap-4`}
              noValidate
            >
              <div className="flex flex-col gap-1.5">
                <label className={LABEL_CLASS} htmlFor="auth-email">Email address</label>
                <input
                  autoCapitalize="none"
                  autoComplete="email"
                  className={FIELD_CLASS}
                  enterKeyHint="next"
                  id="auth-email"
                  inputMode="email"
                  name="email"
                  onChange={(event) => updateField("email", event.target.value)}
                  placeholder="name@company.com"
                  required
                  spellCheck={false}
                  type="email"
                  value={form.email}
                />
              </div>

              {isRegisterMode && (
                <div className="flex flex-col gap-1.5">
                  <label className={LABEL_CLASS} htmlFor="auth-display-name">Display name</label>
                  <input
                    autoComplete="name"
                    className={FIELD_CLASS}
                    enterKeyHint="next"
                    id="auth-display-name"
                    name="displayName"
                    onChange={(event) => updateField("displayName", event.target.value)}
                    placeholder="Alex Nguyen"
                    required
                    type="text"
                    value={form.displayName}
                  />
                </div>
              )}

              <div className="flex flex-col gap-1.5">
                <label className={LABEL_CLASS} htmlFor="auth-password">Password</label>
                <div className="relative">
                  <input
                    aria-describedby={isRegisterMode ? "auth-password-hint" : undefined}
                    autoComplete={isRegisterMode ? "new-password" : "current-password"}
                    className={`${FIELD_CLASS} pr-11`}
                    enterKeyHint="done"
                    id="auth-password"
                    minLength={MIN_PASSWORD_LENGTH}
                    name="password"
                    onChange={(event) => updateField("password", event.target.value)}
                    required
                    type={showPassword ? "text" : "password"}
                    value={form.password}
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword(!showPassword)}
                    className="absolute right-1 top-1/2 grid h-9 w-9 -translate-y-1/2 place-items-center rounded-[6px] border-none bg-transparent p-0 text-[#6B6B6B] cursor-pointer transition-colors hover:bg-[#F3F3F3] hover:text-[#0A0A0A]"
                    aria-label={showPassword ? "Hide password" : "Show password"}
                  >
                    {showPassword ? <EyeOff size={17} /> : <Eye size={17} />}
                  </button>
                </div>
                {isRegisterMode && (
                  <p
                    className={`mt-0.5 inline-flex items-center gap-1.5 text-[12.5px] transition-colors ${
                      passwordLengthSatisfied ? "text-[#04250E]" : "text-[#6B6B6B]"
                    }`}
                    data-satisfied={passwordLengthSatisfied ? "true" : "false"}
                    id="auth-password-hint"
                  >
                    <span
                      className={`inline-flex h-4 w-4 items-center justify-center rounded-full ${
                        passwordLengthSatisfied
                          ? "bg-[#DCFAE5] text-[#2E7D32]"
                          : "bg-[#EEEEEE] text-[#6B6B6B]"
                      }`}
                      aria-hidden="true"
                    >
                      <Check size={10} strokeWidth={2.5} />
                    </span>
                    <span>At least {MIN_PASSWORD_LENGTH} characters</span>
                  </p>
                )}
              </div>

              {error && (
                <div
                  className="flex items-start gap-2.5 rounded-[8px] border border-[#C4242A]/25 bg-[#FFEDEA]/75 px-3.5 py-2.5 text-[13.5px] leading-snug text-[#831C1E]"
                  role="alert"
                >
                  <AlertCircle size={16} className="mt-0.5 shrink-0 text-[#C4242A]" aria-hidden="true" />
                  <span>{error}</span>
                </div>
              )}

              <button
                className="mt-1 h-11 w-full rounded-[7px] border-none bg-[#141414] text-[14.5px] font-medium text-white shadow-[0_1px_2px_rgba(10,10,10,0.18)] cursor-pointer transition-colors hover:bg-[#2B2B2B] active:bg-[#0A0A0A] disabled:cursor-not-allowed disabled:bg-[#D4D4D4] disabled:text-[#6B6B6B] disabled:shadow-none"
                disabled={isSubmitting}
                type="submit"
              >
                {isSubmitting
                  ? (isRegisterMode ? "Creating account…" : "Signing in…")
                  : (isRegisterMode ? "Create account" : "Sign in")}
              </button>
            </form>

            <p className="mt-6 text-center text-[13.5px] text-[#525252]">
              {isRegisterMode ? (
                <button
                  className="border-none bg-transparent p-0 text-[13.5px] text-[#525252] cursor-pointer"
                  onClick={() => switchMode(LOGIN_MODE)}
                  type="button"
                >
                  Already have an account?{" "}
                  <span className="font-medium text-[#0A0A0A] underline underline-offset-4">Sign in</span>
                </button>
              ) : (
                <button
                  className="border-none bg-transparent p-0 text-[13.5px] text-[#525252] cursor-pointer"
                  onClick={() => switchMode(REGISTER_MODE)}
                  type="button"
                >
                  No account?{" "}
                  <span className="font-medium text-[#0A0A0A] underline underline-offset-4">Create one</span>
                </button>
              )}
            </p>

            {/* Compact mobile blackline preview */}
            <div
              className="mt-8 lg:hidden rounded-[10px] border border-[#E6E6E6] bg-[#F8F8F8] p-4"
              aria-hidden="true"
            >
              <div className="flex items-center justify-between gap-2 text-[11.5px] text-[#6B6B6B]">
                <span className="font-medium text-[#0A0A0A]">§7.2 Limitation of liability</span>
                <span className="inline-flex items-center px-1.5 py-0.5 rounded-[4px] bg-[#FFEDEA] text-[#831C1E] font-medium">
                  Risk: high
                </span>
              </div>
              <p className="mt-2 mb-0 text-[13px] leading-[1.6] text-[#1F1F1F]">
                Liability limited to fees paid in the{" "}
                <del className="whitespace-nowrap rounded-sm bg-[#FFEDEA] px-0.5 text-[#C4242A] line-through decoration-[1.5px]">
                  twelve (12)
                </del>{" "}
                <ins className="whitespace-nowrap rounded-sm bg-[#EAF1FB] px-0.5 text-[#1D5FBF] underline decoration-[1.5px] underline-offset-2">
                  six (6)
                </ins>{" "}
                months before the claim.
              </p>
            </div>
          </div>
        </main>

        <footer className="flex flex-wrap items-center justify-between gap-2 pt-4 text-[12.5px] text-[#6B6B6B]">
          <span>© 2026 Redline</span>
          <span>DOCX &amp; PDF · EN / VI OCR</span>
        </footer>
      </div>

      <InteractiveShowcasePanel />
    </div>
  );
}
