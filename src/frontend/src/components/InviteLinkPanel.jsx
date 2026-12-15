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
      className="px-4 py-4 border border-[#E6E6E6] bg-[#F8F8F8]"
      style={{ borderRadius: "10px" }}
    >
      <div className="flex items-start justify-between gap-3 mb-2">
        <div className="flex items-center gap-2">
          <Link2 size={16} className="text-[#3D3D3D]" aria-hidden="true" />
          <p className="text-[14px] font-semibold text-[#0A0A0A]">Invite link for {email}</p>
        </div>
        <button
          aria-label="Dismiss invite link"
          className="p-1 text-[#6B6B6B] bg-transparent border-none cursor-pointer hover:text-[#0A0A0A]"
          onClick={onDismiss}
          type="button"
        >
          <X size={14} />
        </button>
      </div>
      <p className="text-[12px] text-[#6B6B6B] mb-3 leading-relaxed">
        Send this link to {email}. It only works for an account with that email address, and it is shown only now:
        if you lose it, create a new link from the pending invitation.
      </p>
      <div className="flex gap-2">
        <input
          ref={inputRef}
          aria-label="Invite link URL"
          className="flex-1 min-w-0 h-9 px-3 bg-white border border-[#E6E6E6] text-[12px] font-mono text-[#0A0A0A]"
          style={{ borderRadius: "8px" }}
          onFocus={(event) => event.target.select()}
          readOnly
          type="text"
          value={url}
        />
        <button
          className="inline-flex items-center gap-1.5 h-9 px-3 border border-[#E6E6E6] bg-white text-[12px] font-semibold text-[#0A0A0A] cursor-pointer hover:bg-[#F8F8F8]"
          style={{ borderRadius: "8px" }}
          onClick={handleCopy}
          type="button"
        >
          <Copy size={13} aria-hidden="true" />
          {copyState === "copied" ? "Copied" : "Copy link"}
        </button>
      </div>
      {copyState === "manual" && (
        <p role="status" className="text-[12px] text-[#6B6B6B] mt-2">
          Copying is not available here. The link is selected: press Ctrl+C (or Cmd+C) to copy it.
        </p>
      )}
    </section>
  );
}
