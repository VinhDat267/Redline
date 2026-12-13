import { useEffect, useRef } from "react";
import { useOptionalAuth } from "../auth/AuthContext";
import {
  createProjectEventConnection,
  normalizeProjectEventId,
  useOptionalProjectEvents
} from "../context/ProjectEventsContext";

/**
 * Hook that connects to the SSE endpoint for real-time project events.
 *
 * Uses the shared ProjectEventsProvider when available so multiple consumers on
 * the same projectId share one ref-counted EventSource. Falls back to a direct
 * connection when rendered outside ProjectEventsProvider.
 *
 * Uses `withCredentials: true` so the httpOnly session cookie is sent
 * cross-origin (requires SameSite=None; Secure on the backend cookie).
 *
 * @param {number|null} projectId  - The project to subscribe to (null = disconnected)
 * @param {function}    onEvent    - Callback receiving { type, data, actor_display_name, ... }
 * @param {object}      [options]
 * @param {boolean}     [options.enabled=true]
 */
export function useProjectEvents(projectId, onEvent, { enabled = true } = {}) {
  const auth = useOptionalAuth();
  const projectEvents = useOptionalProjectEvents();
  const onEventRef = useRef(onEvent);
  onEventRef.current = onEvent;

  const normalizedProjectId = normalizeProjectEventId(projectId);
  const isAuthenticated = Boolean(auth?.isAuthenticated);
  const userId = auth?.user?.id ?? null;

  useEffect(() => {
    if (!projectEvents || !normalizedProjectId || !enabled) {
      return undefined;
    }

    return projectEvents.subscribe(normalizedProjectId, (payload) => {
      onEventRef.current?.(payload);
    });
  }, [projectEvents, normalizedProjectId, enabled]);

  useEffect(() => {
    if (projectEvents || !normalizedProjectId || !enabled || !isAuthenticated) {
      return undefined;
    }

    const connection = createProjectEventConnection(normalizedProjectId, (payload) => {
      onEventRef.current?.(payload);
    });

    return () => {
      connection.dispose();
    };
  }, [projectEvents, normalizedProjectId, enabled, isAuthenticated, userId]);
}
