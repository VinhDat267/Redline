import { useRef, useState } from "react";
import { Copy, Link2, X } from "lucide-react";

/**
 * Shows a freshly issued invite link once, so the inviter can share it.
 * The backend only stores a hash of the token, so a lost link can only be replaced.
 */
export function InviteLinkPanel({ email, url, onDismiss }) {
  const inputRef = useRef(null);
  const [copyState, setCopyState] = useState("idle");

  async function handleCopy() {
    try {
      if (!navigator.clipboard?.writeText) {
        throw new Error("Clipboard API unavailable");
      }
      await navigator.clipboard.writeText(url);
      setCopyState("copied");
    } catch {
      inputRef.current?.select();
      setCopyState("manual");
    }
  }

  return (
    <section
      aria-label="Invite link"
      className="px-4 py-4 border border-[#F0B90B66] bg-[#FFFBEF]"
      style={{ borderRadius: "10px" }}
    >
      <div className="flex items-start justify-between gap-3 mb-2">
        <div className="flex items-center gap-2">
          <Link2 size={16} className="text-[#B07D00]" aria-hidden="true" />
          <p className="text-[13px] font-semibold text-[#1E2026]">Invite link for {email}</p>
        </div>
        <button
          aria-label="Dismiss invite link"
          className="p-1 text-[#848E9C] bg-transparent border-none cursor-pointer hover:text-[#1E2026]"
          onClick={onDismiss}
          type="button"
        >
          <X size={14} />
        </button>
      </div>
      <p className="text-[12px] text-[#848E9C] mb-3 leading-relaxed">
        Send this link to {email}. It only works for an account with that email address, and it is shown only now:
        if you lose it, create a new link from the pending invitation.
      </p>
      <div className="flex gap-2">
        <input
          ref={inputRef}
          aria-label="Invite link URL"
          className="flex-1 min-w-0 h-9 px-3 bg-white border border-[#E6E8EA] text-[12px] font-mono text-[#1E2026]"
          style={{ borderRadius: "8px" }}
          onFocus={(event) => event.target.select()}
          readOnly
          type="text"
          value={url}
        />
        <button
          className="inline-flex items-center gap-1.5 h-9 px-3 border border-[#E6E8EA] bg-white text-[12px] font-semibold text-[#1E2026] cursor-pointer hover:bg-[#F5F5F5]"
          style={{ borderRadius: "8px" }}
          onClick={handleCopy}
          type="button"
        >
          <Copy size={13} aria-hidden="true" />
          {copyState === "copied" ? "Copied" : "Copy link"}
        </button>
      </div>
      {copyState === "manual" && (
        <p role="status" className="text-[12px] text-[#848E9C] mt-2">
          Copying is not available here. The link is selected: press Ctrl+C (or Cmd+C) to copy it.
        </p>
      )}
    </section>
  );
}
