import { useId, useRef } from "react";

import { useModalA11y } from "../hooks/useModalA11y";

export function ConfirmDialog({
  open,
  title,
  description,
  confirmLabel,
  cancelLabel = "Cancel",
  onConfirm,
  onCancel,
  isProcessing = false
}) {
  const descriptionId = useId();
  const cancelButtonRef = useRef(null);
  const { titleId, dialogProps } = useModalA11y({
    open,
    onClose: onCancel,
    disabled: isProcessing,
    initialFocusRef: cancelButtonRef,
    descriptionId
  });

  if (!open) {
    return null;
  }

  return (
    <div
      className="fixed inset-0 z-[80] flex items-center justify-center px-4 py-6"
      style={{ backgroundColor: "rgba(30, 32, 38, 0.4)", backdropFilter: "blur(4px)" }}
      onClick={() => {
        if (!isProcessing) {
          onCancel();
        }
      }}
    >
      <div
        {...dialogProps}
        className="bg-white border border-[#E6E6E6] overflow-hidden"
        style={{
          borderRadius: "12px",
          boxShadow: "rgba(32, 32, 37, 0.05) 0px 3px 5px 0px",
          width: "100%",
          maxWidth: "420px",
          animation: "modalFadeIn 0.2s ease-out",
        }}
        onClick={(event) => event.stopPropagation()}
      >
        {/* Header — Heading 4: 20px/600 per spec */}
        <div className="px-6 pt-6 pb-2">
          <p className="text-[12px] font-semibold text-[#6B6B6B] mb-1">Confirm action</p>
          <h2 className="text-[20px] font-semibold text-[#0A0A0A]" id={titleId} style={{ lineHeight: "1.25" }}>
            {title}
          </h2>
        </div>

        {/* Description — Body: 16px/500 per spec */}
        <div className="px-6 pb-6">
          <p className="text-[16px] font-medium text-[#6B6B6B]" id={descriptionId} style={{ lineHeight: "1.50" }}>
            {description}
          </p>
        </div>

        {/* Actions — 6px radius buttons per spec */}
        <div className="flex items-center justify-end gap-3 px-6 py-4 border-t border-[#E6E6E6]">
          {/* Secondary button — White outlined per spec */}
          <button
            className="px-6 py-1.5 bg-white border border-[#E6E6E6] text-[#0A0A0A] text-[16px] font-semibold cursor-pointer hover:bg-[#F8F8F8] hover:border-[#0A0A0A] hover:text-[#0A0A0A] disabled:opacity-50 disabled:cursor-not-allowed"
            style={{ borderRadius: "6px", transition: "background-color 150ms ease, border-color 150ms ease, color 150ms ease", }}
            disabled={isProcessing}
            onClick={onCancel}
            ref={cancelButtonRef}
            type="button"
          >
            {cancelLabel}
          </button>
          {/* Primary button — Binance Yellow with Focus Blue hover per spec */}
          <button
            className="px-6 py-1.5 bg-[#141414] border-none text-white text-[16px] font-semibold cursor-pointer hover:bg-[#141414] hover:text-white disabled:bg-[#F3F3F3] disabled:text-[#6B6B6B] disabled:cursor-not-allowed"
            style={{ borderRadius: "6px", transition: "background 200ms ease, color 200ms ease", }}
            disabled={isProcessing}
            onClick={onConfirm}
            type="button"
          >
            {confirmLabel}
          </button>
        </div>
      </div>
      <style>{`@keyframes modalFadeIn { from { opacity: 0; transform: translateY(8px); } to { opacity: 1; transform: translateY(0); } }`}</style>
    </div>
  );
}
