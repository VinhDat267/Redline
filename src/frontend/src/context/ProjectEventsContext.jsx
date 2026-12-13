import { createContext, useCallback, useContext, useEffect, useMemo, useRef } from "react";
import { useOptionalAuth } from "../auth/AuthContext";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000";
const MAX_RETRIES = 10;

const ProjectEventsContext = createContext(null);

export function normalizeProjectEventId(rawId) {
  if (typeof rawId === "boolean" || rawId === null || rawId === undefined || rawId === "") {
    return null;
  }
  const parsed = Number(rawId);
  return Number.isInteger(parsed) && parsed > 0 ? parsed : null;
}

function computeReconnectDelay(retryCount) {
  const baseDelay = Math.min(1000 * 2 ** retryCount, 30000);
  return Math.round(baseDelay * (0.5 + Math.random() * 0.5));
}

export function createProjectEventConnection(projectId, onEvent) {
  let eventSource = null;
  let reconnectTimer = null;
  let detachCurrentListeners = null;
  let retryCount = 0;
  let disposed = false;

  function clearReconnectTimer() {
    if (reconnectTimer !== null) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
  }

  function closeCurrentSource() {
    detachCurrentListeners?.();
    detachCurrentListeners = null;
    if (eventSource) {
      const sourceToClose = eventSource;
      eventSource = null;
      sourceToClose.close();
    }
  }

  function connect() {
    if (disposed) {
      return;
    }

    const url = `${API_BASE_URL}/api/v1/projects/${projectId}/events`;
    const currentSource = new EventSource(url, { withCredentials: true });
    eventSource = currentSource;

    const handleConnected = () => {
      if (disposed || eventSource !== currentSource) {
        return;
      }
      retryCount = 0;
      console.debug("[SSE] Connected to project", projectId);
    };

    const handleProjectUpdate = (e) => {
      if (disposed || eventSource !== currentSource) {
        return;
      }
      try {
        const payload = JSON.parse(e.data);
        onEvent?.(payload);
      } catch (err) {
        console.warn("[SSE] Failed to parse event:", err);
      }
    };

    const handleError = () => {
      if (disposed || eventSource !== currentSource) {
        return;
      }
      closeCurrentSource();
      if (disposed) {
        return;
      }
      if (retryCount < MAX_RETRIES) {
        retryCount += 1;
        const delay = computeReconnectDelay(retryCount);
        console.debug(`[SSE] Reconnecting in ${delay}ms (attempt ${retryCount})`);
        reconnectTimer = setTimeout(() => {
          reconnectTimer = null;
          if (!disposed) {
            connect();
          }
        }, delay);
      } else {
        console.warn("[SSE] Max retries reached, stopping reconnection");
      }
    };

    detachCurrentListeners = () => {
      currentSource.removeEventListener("connected", handleConnected);
      currentSource.removeEventListener("project_update", handleProjectUpdate);
      currentSource.removeEventListener("error", handleError);
      currentSource.onerror = null;
    };

    currentSource.addEventListener("connected", handleConnected);
    currentSource.addEventListener("project_update", handleProjectUpdate);
    currentSource.addEventListener("error", handleError);
    currentSource.onerror = handleError;
  }

  connect();

  return {
    dispose() {
      if (disposed) {
        return;
      }
      disposed = true;
      clearReconnectTimer();
      closeCurrentSource();
    }
  };
}

export function ProjectEventsProvider({ children }) {
  const auth = useOptionalAuth();
  const isAuthenticated = Boolean(auth?.isAuthenticated);
  const userId = auth?.user?.id ?? null;

  const authStateRef = useRef({ isAuthenticated, userId });
  authStateRef.current = { isAuthenticated, userId };

  const subscribersRef = useRef(new Map());
  const connectionsRef = useRef(new Map());

  const openConnection = useCallback((projectId) => {
    const { isAuthenticated: authed, userId: currentUserId } = authStateRef.current;
    if (!authed || connectionsRef.current.has(projectId)) {
      return;
    }

    const connection = createProjectEventConnection(projectId, (payload) => {
      const listeners = Array.from(subscribersRef.current.get(projectId) ?? []);
      for (const listener of listeners) {
        try {
          listener(payload);
        } catch (err) {
          console.warn("[SSE] Subscriber error:", err);
        }
      }
    });

    connectionsRef.current.set(projectId, { userId: currentUserId, connection });
  }, []);

  const closeConnection = useCallback((projectId) => {
    const entry = connectionsRef.current.get(projectId);
    if (!entry) {
      return;
    }
    connectionsRef.current.delete(projectId);
    entry.connection.dispose();
  }, []);

  const closeAllConnections = useCallback(() => {
    for (const entry of connectionsRef.current.values()) {
      entry.connection.dispose();
    }
    connectionsRef.current.clear();
  }, []);

  useEffect(() => {
    if (!isAuthenticated) {
      closeAllConnections();
      return () => {
        closeAllConnections();
      };
    }

    for (const [projectId, entry] of Array.from(connectionsRef.current.entries())) {
      if (entry.userId !== userId) {
        connectionsRef.current.delete(projectId);
        entry.connection.dispose();
      }
    }

    for (const [projectId, listeners] of subscribersRef.current.entries()) {
      if (listeners.size > 0 && !connectionsRef.current.has(projectId)) {
        openConnection(projectId);
      }
    }

    return () => {
      closeAllConnections();
    };
  }, [isAuthenticated, userId, openConnection, closeAllConnections]);

  const subscribe = useCallback((rawProjectId, listener) => {
    const projectId = normalizeProjectEventId(rawProjectId);
    if (!projectId || typeof listener !== "function") {
      return () => {};
    }

    let listeners = subscribersRef.current.get(projectId);
    if (!listeners) {
      listeners = new Set();
      subscribersRef.current.set(projectId, listeners);
    }
    listeners.add(listener);

    if (authStateRef.current.isAuthenticated && !connectionsRef.current.has(projectId)) {
      openConnection(projectId);
    }

    return () => {
      const currentListeners = subscribersRef.current.get(projectId);
      if (!currentListeners) {
        return;
      }
      currentListeners.delete(listener);
      if (currentListeners.size === 0) {
        subscribersRef.current.delete(projectId);
        closeConnection(projectId);
      }
    };
  }, [openConnection, closeConnection]);

  const value = useMemo(() => ({ subscribe }), [subscribe]);

  return (
    <ProjectEventsContext.Provider value={value}>
      {children}
    </ProjectEventsContext.Provider>
  );
}

export function useOptionalProjectEvents() {
  return useContext(ProjectEventsContext);
}
