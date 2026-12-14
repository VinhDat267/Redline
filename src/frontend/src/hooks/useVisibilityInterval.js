import { useEffect } from "react";

/**
 * Runs a polling callback immediately (when visible) and on a fixed interval,
 * pausing automatically while `document.hidden` is true and resuming on
 * `visibilitychange`.
 */
export function useVisibilityInterval(callback, intervalMs, { enabled = true } = {}) {
  useEffect(() => {
    if (!enabled) {
      return undefined;
    }

    let timer = null;

    function start() {
      if (timer !== null) {
        return;
      }
      timer = setInterval(callback, intervalMs);
    }

    function stop() {
      if (timer !== null) {
        clearInterval(timer);
        timer = null;
      }
    }

    function handleVisibilityChange() {
      if (document.hidden) {
        stop();
      } else if (timer === null) {
        callback();
        start();
      }
    }

    if (!document.hidden) {
      callback();
      start();
    }

    document.addEventListener("visibilitychange", handleVisibilityChange);

    return () => {
      stop();
      document.removeEventListener("visibilitychange", handleVisibilityChange);
    };
  }, [callback, intervalMs, enabled]);
}
