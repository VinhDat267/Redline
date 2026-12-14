import { useEffect, useId, useRef } from "react";

const FOCUSABLE_SELECTOR = [
  'a[href]:not([tabindex="-1"])',
  'area[href]:not([tabindex="-1"])',
  'button:not([disabled]):not([tabindex="-1"])',
  'input:not([disabled]):not([type="hidden"]):not([tabindex="-1"])',
  'select:not([disabled]):not([tabindex="-1"])',
  'textarea:not([disabled]):not([tabindex="-1"])',
  '[tabindex]:not([tabindex="-1"])',
  '[contenteditable="true"]:not([tabindex="-1"])'
].join(", ");

const activeModalStack = [];
let savedBodyOverflow = "";

function isElementFocusable(element) {
  if (
    !element ||
    element.disabled ||
    element.matches?.(":disabled") ||
    element.tabIndex < 0 ||
    element.hasAttribute("hidden") ||
    element.getAttribute("aria-hidden") === "true"
  ) {
    return false;
  }
  if (element.closest("[hidden], [inert]")) {
    return false;
  }
  const style = window.getComputedStyle(element);
  if (style.display === "none" || style.visibility === "hidden") {
    return false;
  }
  return true;
}

function getFocusableElements(container) {
  if (!container) {
    return [];
  }
  return Array.from(container.querySelectorAll(FOCUSABLE_SELECTOR)).filter(isElementFocusable);
}

function lockBodyScroll(token) {
  if (activeModalStack.length === 0 && typeof document !== "undefined") {
    savedBodyOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
  }
  activeModalStack.push(token);
}

function unlockBodyScroll(token) {
  const index = activeModalStack.lastIndexOf(token);
  if (index !== -1) {
    activeModalStack.splice(index, 1);
  }
  if (activeModalStack.length === 0 && typeof document !== "undefined") {
    document.body.style.overflow = savedBodyOverflow;
    savedBodyOverflow = "";
  }
}

/**
 * Shared accessibility hook for modal dialogs.
 *
 * Provides:
 * - Focus trap (Tab / Shift+Tab stays within the dialog)
 * - Escape key to close (respecting `disabled` / busy state and stacked modals)
 * - Reference-counted body scroll lock while open
 * - Focus restoration to the previously focused element on close
 * - Standard dialog ARIA props (`role="dialog"`, `aria-modal="true"`, `aria-labelledby`)
 */
export function useModalA11y({
  open,
  onClose,
  disabled = false,
  initialFocusRef = null,
  titleId: providedTitleId,
  descriptionId
} = {}) {
  const generatedTitleId = useId();
  const titleId = providedTitleId || generatedTitleId;
  const dialogRef = useRef(null);
  const previousFocusRef = useRef(null);
  const remountFocusRef = useRef(null);
  const wasOpenRef = useRef(false);
  const onCloseRef = useRef(onClose);
  const disabledRef = useRef(disabled);
  const initialFocusRefRef = useRef(initialFocusRef);

  onCloseRef.current = onClose;
  disabledRef.current = disabled;
  initialFocusRefRef.current = initialFocusRef;

  // Capture the trigger element during render (before React commits any autoFocus input inside the modal).
  if (open && !wasOpenRef.current && typeof document !== "undefined") {
    previousFocusRef.current = document.activeElement;
    remountFocusRef.current = null;
  }

  useEffect(() => {
    if (!open) {
      wasOpenRef.current = false;
      previousFocusRef.current = null;
      remountFocusRef.current = null;
      return undefined;
    }

    wasOpenRef.current = true;
    const modalToken = Symbol("modal");
    lockBodyScroll(modalToken);

    const dialogEl = dialogRef.current;
    if (dialogEl) {
      const remountTarget = remountFocusRef.current;
      remountFocusRef.current = null;
      const requestedTarget = initialFocusRefRef.current?.current;

      if (remountTarget && dialogEl.contains(remountTarget) && isElementFocusable(remountTarget)) {
        remountTarget.focus();
      } else if (requestedTarget && typeof requestedTarget.focus === "function" && !requestedTarget.disabled) {
        requestedTarget.focus();
      } else if (!dialogEl.contains(document.activeElement)) {
        const focusables = getFocusableElements(dialogEl);
        if (focusables.length > 0) {
          focusables[0].focus();
        } else {
          dialogEl.focus();
        }
      }
    }

    function handleKeyDown(event) {
      if (activeModalStack[activeModalStack.length - 1] !== modalToken) {
        return;
      }

      if (event.key === "Escape") {
        if (!disabledRef.current) {
          event.preventDefault();
          event.stopPropagation();
          onCloseRef.current?.();
        }
        return;
      }

      if (event.key === "Tab") {
        const currentDialog = dialogRef.current;
        if (!currentDialog) {
          return;
        }
        const focusables = getFocusableElements(currentDialog);
        if (focusables.length === 0) {
          event.preventDefault();
          currentDialog.focus();
          return;
        }

        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        const active = document.activeElement;

        if (event.shiftKey) {
          if (!currentDialog.contains(active) || active === first || active === currentDialog) {
            event.preventDefault();
            last.focus();
          }
        } else if (!currentDialog.contains(active) || active === last) {
          event.preventDefault();
          first.focus();
        }
      }
    }

    document.addEventListener("keydown", handleKeyDown);

    return () => {
      // Preserve in-dialog focus across React.StrictMode simulated cleanup/remount cycles.
      if (dialogEl && dialogEl.isConnected && dialogEl.contains(document.activeElement)) {
        remountFocusRef.current = document.activeElement;
      }
      wasOpenRef.current = false;
      document.removeEventListener("keydown", handleKeyDown);
      unlockBodyScroll(modalToken);

      const previousFocus = previousFocusRef.current;
      if (
        previousFocus &&
        typeof previousFocus.focus === "function" &&
        previousFocus.isConnected &&
        previousFocus !== document.body
      ) {
        previousFocus.focus();
      }
    };
  }, [open]);

  const dialogProps = {
    ref: dialogRef,
    role: "dialog",
    "aria-modal": "true",
    "aria-labelledby": titleId,
    ...(descriptionId ? { "aria-describedby": descriptionId } : {}),
    tabIndex: -1
  };

  return {
    dialogRef,
    titleId,
    dialogProps
  };
}
