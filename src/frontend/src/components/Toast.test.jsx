import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { Toast } from "./Toast";

describe("Toast", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    cleanup();
    vi.useRealTimers();
  });

  test("does not restart auto-dismiss timer when parent re-renders with a new onClose callback", () => {
    const firstOnClose = vi.fn();
    const secondOnClose = vi.fn();

    const { rerender } = render(
      <Toast message="Saved" type="success" onClose={firstOnClose} duration={3000} />
    );

    act(() => {
      vi.advanceTimersByTime(2000);
    });

    // Parent re-renders with a fresh inline callback reference after 2s.
    rerender(<Toast message="Saved" type="success" onClose={secondOnClose} duration={3000} />);

    // Only 1000ms + 300ms exit transition should remain — NOT another full 3000ms.
    act(() => {
      vi.advanceTimersByTime(1300);
    });

    expect(firstOnClose).not.toHaveBeenCalled();
    expect(secondOnClose).toHaveBeenCalledTimes(1);
  });

  test("clears pending auto-dismiss and exit timers on unmount", () => {
    const onClose = vi.fn();

    const { unmount } = render(
      <Toast message="Saved" type="success" onClose={onClose} duration={3000} />
    );

    // Advance past duration so the 300ms exit timer is armed, then unmount before it fires.
    act(() => {
      vi.advanceTimersByTime(3050);
    });
    unmount();

    act(() => {
      vi.advanceTimersByTime(1000);
    });

    expect(onClose).not.toHaveBeenCalled();
  });

  test("clears manual dismiss exit timer on unmount", () => {
    const onClose = vi.fn();

    const { unmount } = render(
      <Toast message="Saved" type="success" onClose={onClose} duration={3000} />
    );

    fireEvent.click(screen.getByRole("button", { name: /dismiss notification/i }));
    unmount();

    act(() => {
      vi.advanceTimersByTime(1000);
    });

    expect(onClose).not.toHaveBeenCalled();
  });
});
