import { StrictMode, useRef, useState } from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { useModalA11y } from "./useModalA11y";
import { ConfirmDialog } from "../components/ConfirmDialog";

function TestModalHarness({
  disabled = false,
  withAutoFocus = false,
  withInitialFocus = false,
  onCloseSpy
}) {
  const [open, setOpen] = useState(false);
  const [inputValue, setInputValue] = useState("");
  const secondaryRef = useRef(null);

  const handleClose = () => {
    onCloseSpy?.();
    setOpen(false);
  };

  const { titleId, dialogProps } = useModalA11y({
    open,
    onClose: handleClose,
    disabled,
    initialFocusRef: withInitialFocus ? secondaryRef : null
  });

  return (
    <div>
      <button type="button" onClick={() => setOpen(true)}>
        Open Dialog
      </button>
      <button type="button">Outside Button</button>
      {open && (
        <div>
          <div {...dialogProps}>
            <h2 id={titleId}>Sample Modal</h2>
            <input
              aria-label="Modal field"
              autoFocus={withAutoFocus}
              value={inputValue}
              onChange={(event) => setInputValue(event.target.value)}
            />
            <button ref={secondaryRef} type="button" onClick={handleClose}>
              Cancel
            </button>
            <button type="button">Confirm</button>
          </div>
        </div>
      )}
    </div>
  );
}

function StackedModalHarness() {
  const [firstOpen, setFirstOpen] = useState(false);
  const [secondOpen, setSecondOpen] = useState(false);

  const first = useModalA11y({ open: firstOpen, onClose: () => setFirstOpen(false) });
  const second = useModalA11y({ open: secondOpen, onClose: () => setSecondOpen(false) });

  return (
    <div>
      <button type="button" onClick={() => setFirstOpen(true)}>
        Open First
      </button>
      {firstOpen && (
        <div {...first.dialogProps}>
          <h2 id={first.titleId}>First Modal</h2>
          <button type="button" onClick={() => setSecondOpen(true)}>
            Open Second
          </button>
        </div>
      )}
      {secondOpen && (
        <div {...second.dialogProps}>
          <h2 id={second.titleId}>Second Modal</h2>
          <button type="button" onClick={() => setSecondOpen(false)}>
            Close Second
          </button>
        </div>
      )}
    </div>
  );
}

describe("useModalA11y", () => {
  afterEach(() => {
    cleanup();
    document.body.style.overflow = "";
  });

  test("sets role=dialog, aria-modal=true, aria-labelledby, locks scroll, moves focus inside, and closes on Escape", () => {
    document.body.style.overflow = "auto";
    render(<TestModalHarness />);

    const trigger = screen.getByRole("button", { name: "Open Dialog" });
    trigger.focus();
    fireEvent.click(trigger);

    const dialog = screen.getByRole("dialog", { name: "Sample Modal" });
    expect(dialog).toHaveAttribute("aria-modal", "true");
    const labelledBy = dialog.getAttribute("aria-labelledby");
    expect(labelledBy).toBeTruthy();
    expect(document.getElementById(labelledBy)).toHaveTextContent("Sample Modal");
    expect(document.body.style.overflow).toBe("hidden");
    expect(dialog.contains(document.activeElement)).toBe(true);

    fireEvent.keyDown(document, { key: "Escape" });

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(document.body.style.overflow).toBe("auto");
    expect(document.activeElement).toBe(trigger);
  });

  test("traps Tab and Shift+Tab focus within the modal", () => {
    render(<TestModalHarness />);

    const trigger = screen.getByRole("button", { name: "Open Dialog" });
    trigger.focus();
    fireEvent.click(trigger);

    const input = screen.getByLabelText("Modal field");
    const confirmButton = screen.getByRole("button", { name: "Confirm" });

    // Initial focus lands on the first focusable element inside the modal
    expect(document.activeElement).toBe(input);

    // Shift+Tab from first focusable wraps to the last focusable
    fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(confirmButton);

    // Tab from last focusable wraps back to the first focusable
    fireEvent.keyDown(document, { key: "Tab" });
    expect(document.activeElement).toBe(input);
  });

  test("restores focus to trigger even when an input inside the modal uses autoFocus", () => {
    render(<TestModalHarness withAutoFocus />);

    const trigger = screen.getByRole("button", { name: "Open Dialog" });
    trigger.focus();
    fireEvent.click(trigger);

    expect(document.activeElement).toBe(screen.getByLabelText("Modal field"));

    fireEvent.keyDown(document, { key: "Escape" });
    expect(document.activeElement).toBe(trigger);
  });

  test("does not close on Escape while disabled and preserves input focus across re-renders", () => {
    const onCloseSpy = vi.fn();
    render(<TestModalHarness disabled onCloseSpy={onCloseSpy} withInitialFocus />);

    fireEvent.click(screen.getByRole("button", { name: "Open Dialog" }));
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Cancel" }));

    const input = screen.getByLabelText("Modal field");
    input.focus();
    fireEvent.change(input, { target: { value: "typing" } });
    expect(document.activeElement).toBe(input);

    fireEvent.keyDown(document, { key: "Escape" });
    expect(onCloseSpy).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog", { name: "Sample Modal" })).toBeInTheDocument();
  });

  test("handles stacked modals so Escape closes only the top modal and scroll stays locked until all close", () => {
    render(<StackedModalHarness />);

    const openFirst = screen.getByRole("button", { name: "Open First" });
    openFirst.focus();
    fireEvent.click(openFirst);
    expect(document.body.style.overflow).toBe("hidden");

    const openSecond = screen.getByRole("button", { name: "Open Second" });
    openSecond.focus();
    fireEvent.click(openSecond);
    expect(screen.getByRole("dialog", { name: "Second Modal" })).toBeInTheDocument();

    // First Escape closes only Second Modal and keeps body locked
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Second Modal" })).not.toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "First Modal" })).toBeInTheDocument();
    expect(document.body.style.overflow).toBe("hidden");
    expect(document.activeElement).toBe(openSecond);

    // Second Escape closes First Modal and unlocks body scroll
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(document.body.style.overflow).toBe("");
    expect(document.activeElement).toBe(openFirst);
  });

  test("ConfirmDialog traps focus, closes on Escape, and restores focus to trigger", () => {
    function ConfirmWrapper() {
      const [open, setOpen] = useState(false);
      return (
        <div>
          <button type="button" onClick={() => setOpen(true)}>
            Delete Item
          </button>
          <ConfirmDialog
            open={open}
            title="Confirm Delete"
            description="Are you sure?"
            confirmLabel="Delete"
            cancelLabel="Cancel"
            onCancel={() => setOpen(false)}
            onConfirm={() => setOpen(false)}
          />
        </div>
      );
    }

    render(<ConfirmWrapper />);
    const trigger = screen.getByRole("button", { name: "Delete Item" });
    trigger.focus();
    fireEvent.click(trigger);

    const dialog = screen.getByRole("dialog", { name: "Confirm Delete" });
    const cancelBtn = screen.getByRole("button", { name: "Cancel" });
    const confirmBtn = screen.getByRole("button", { name: "Delete" });

    expect(document.activeElement).toBe(cancelBtn);
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(dialog.getAttribute("aria-labelledby")).toBeTruthy();

    // Shift+Tab from first button wraps to last button
    fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(confirmBtn);

    // Tab from last button wraps to first button
    fireEvent.keyDown(document, { key: "Tab" });
    expect(document.activeElement).toBe(cancelBtn);

    // Escape closes and returns focus to trigger
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(document.activeElement).toBe(trigger);
  });

  test("preserves autoFocus and restores focus to trigger for mount-open modals under React.StrictMode", () => {
    function MountOpenDialog({ onClose }) {
      const { titleId, dialogProps } = useModalA11y({ open: true, onClose });
      return (
        <div {...dialogProps}>
          <h2 id={titleId}>Mount-Open Modal</h2>
          <button type="button" onClick={onClose}>
            Close
          </button>
          <input aria-label="Auto-focused input" autoFocus />
        </div>
      );
    }

    function StrictHarness() {
      const [open, setOpen] = useState(false);
      return (
        <div>
          <button type="button" onClick={() => setOpen(true)}>
            Launch
          </button>
          {open && <MountOpenDialog onClose={() => setOpen(false)} />}
        </div>
      );
    }

    render(
      <StrictMode>
        <StrictHarness />
      </StrictMode>
    );

    const trigger = screen.getByRole("button", { name: "Launch" });
    trigger.focus();
    fireEvent.click(trigger);

    expect(document.activeElement).toBe(screen.getByLabelText("Auto-focused input"));

    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(document.activeElement).toBe(trigger);
  });

  test("skips disabled controls and negative-tabindex elements in the Tab trap", () => {
    function EdgeFocusModal() {
      const [open, setOpen] = useState(false);
      const { titleId, dialogProps } = useModalA11y({ open, onClose: () => setOpen(false) });
      return (
        <div>
          <button type="button" onClick={() => setOpen(true)}>
            Open Edge Modal
          </button>
          {open && (
            <div {...dialogProps}>
              <h2 id={titleId}>Edge Modal</h2>
              <a href="#skip" tabIndex={-1}>
                Skipped Link
              </a>
              <button type="button">First Valid</button>
              <button type="button">Last Valid</button>
              <button type="button" disabled tabIndex={0}>
                Disabled Button
              </button>
              <div tabIndex={-2}>Negative Tabindex</div>
            </div>
          )}
        </div>
      );
    }

    render(<EdgeFocusModal />);
    fireEvent.click(screen.getByRole("button", { name: "Open Edge Modal" }));

    const firstValid = screen.getByRole("button", { name: "First Valid" });
    const lastValid = screen.getByRole("button", { name: "Last Valid" });

    expect(document.activeElement).toBe(firstValid);

    fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(lastValid);

    fireEvent.keyDown(document, { key: "Tab" });
    expect(document.activeElement).toBe(firstValid);
  });
});
