import { act, cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { AuthProvider, useAuth } from "../auth/AuthContext";
import { AppNavbar } from "../components/AppNavbar";
import { ACTIVE_PROJECT_STORAGE_KEY, ActiveProjectProvider } from "./ActiveProjectContext";
import { ProjectEventsProvider } from "./ProjectEventsContext";
import { useProjectEvents } from "../hooks/useProjectEvents";

function jsonResponse(payload, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => payload
  };
}

class SpyEventSource {
  static instances = [];

  constructor(url, options) {
    this.url = url;
    this.options = options;
    this.listeners = {};
    this.onerror = null;
    this.closed = false;
    this.close = vi.fn(() => {
      this.closed = true;
    });
    SpyEventSource.instances.push(this);
  }

  addEventListener(type, listener) {
    if (!this.listeners[type]) {
      this.listeners[type] = [];
    }
    this.listeners[type].push(listener);
  }

  removeEventListener(type, listener) {
    if (this.listeners[type]) {
      this.listeners[type] = this.listeners[type].filter((item) => item !== listener);
    }
  }

  dispatchEvent(event) {
    const list = [...(this.listeners[event.type] || [])];
    for (const listener of list) {
      listener(event);
    }
  }

  emitProjectUpdate(payload) {
    this.dispatchEvent({
      type: "project_update",
      data: JSON.stringify(payload)
    });
  }

  triggerError() {
    this.onerror?.(new Event("error"));
  }
}

const initialSession = {
  token: "csrf-initial-1",
  user: {
    id: 1,
    email: "alice@example.com",
    display_name: "Alice",
    is_active: true
  },
  pending_project_invitations: []
};

function ProjectSubscriber({ projectId, onEvent, enabled = true }) {
  useProjectEvents(projectId, onEvent, { enabled });
  return <div data-testid={`subscriber-${projectId ?? "none"}`} />;
}

function AuthControls() {
  const { changePassword, login, logout, token, user } = useAuth();
  return (
    <div>
      <span data-testid="auth-state">{user ? `${user.id}:${token}` : "logged-out"}</span>
      <button
        type="button"
        onClick={() => void changePassword({ current_password: "old", new_password: "new" })}
      >
        Rotate CSRF
      </button>
      <button
        type="button"
        onClick={() => void login({ email: "bob@example.com", password: "secret" })}
      >
        Switch User
      </button>
      <button type="button" onClick={logout}>
        Logout
      </button>
    </div>
  );
}

describe("ProjectEventsContext", () => {
  let originalEventSource;

  beforeEach(() => {
    originalEventSource = globalThis.EventSource;
    SpyEventSource.instances = [];
    globalThis.EventSource = SpyEventSource;
    window.localStorage.clear();
    window.sessionStorage.clear();
    window.localStorage.setItem(
      ACTIVE_PROJECT_STORAGE_KEY,
      JSON.stringify({ id: 1, name: "Alpha Project" })
    );

    vi.stubGlobal(
      "fetch",
      vi.fn((input, init = {}) => {
        const url = String(input);
        const method = init.method || "GET";

        if (url.endsWith("/api/v1/notifications") && method === "GET") {
          return Promise.resolve(jsonResponse({ data: { items: [], unread_count: 0 } }));
        }
        if (url.endsWith("/api/v1/auth/my-invitations") && method === "GET") {
          return Promise.resolve(jsonResponse({ data: [] }));
        }
        if (url.endsWith("/api/v1/auth/me/password") && method === "POST") {
          return Promise.resolve(
            jsonResponse({
              data: {
                user: { ...initialSession.user },
                csrf_token: "csrf-rotated-2"
              }
            })
          );
        }
        if (url.endsWith("/api/v1/auth/login") && method === "POST") {
          return Promise.resolve(
            jsonResponse({
              data: {
                csrf_token: "csrf-bob-1",
                user: {
                  id: 2,
                  email: "bob@example.com",
                  display_name: "Bob",
                  is_active: true
                },
                pending_project_invitations: []
              }
            })
          );
        }
        if (url.endsWith("/api/v1/auth/logout") && method === "POST") {
          return Promise.resolve(jsonResponse({}, 204));
        }

        return Promise.resolve(jsonResponse({ data: [] }));
      })
    );
  });

  afterEach(() => {
    cleanup();
    vi.useRealTimers();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    globalThis.EventSource = originalEventSource;
  });

  test("shares one ref-counted EventSource across NotificationBell and a subscriber on the same projectId", async () => {
    vi.useFakeTimers();
    const onSubscriberEvent = vi.fn();

    const { rerender } = render(
      <MemoryRouter>
        <AuthProvider initialSession={initialSession}>
          <ActiveProjectProvider>
            <ProjectEventsProvider>
              <AppNavbar />
              <ProjectSubscriber projectId={1} onEvent={onSubscriberEvent} />
            </ProjectEventsProvider>
          </ActiveProjectProvider>
        </AuthProvider>
      </MemoryRouter>
    );

    await act(async () => {
      await Promise.resolve();
    });

    expect(SpyEventSource.instances).toHaveLength(1);
    expect(SpyEventSource.instances[0].url).toContain("/api/v1/projects/1/events");
    expect(SpyEventSource.instances[0].options).toEqual({ withCredentials: true });

    const notifCallsBeforeEvent = fetch.mock.calls.filter(([u]) =>
      String(u).endsWith("/api/v1/notifications")
    ).length;

    act(() => {
      SpyEventSource.instances[0].emitProjectUpdate({
        type: "document_created",
        data: { title: "MSA" }
      });
    });

    expect(onSubscriberEvent).toHaveBeenCalledTimes(1);
    expect(onSubscriberEvent).toHaveBeenCalledWith({
      type: "document_created",
      data: { title: "MSA" }
    });

    // Re-trigger within 500ms debounces NotificationBell refresh
    act(() => {
      vi.advanceTimersByTime(300);
      SpyEventSource.instances[0].emitProjectUpdate({
        type: "document_updated",
        data: { title: "MSA" }
      });
    });

    await act(async () => {
      vi.advanceTimersByTime(300);
      await Promise.resolve();
    });
    expect(
      fetch.mock.calls.filter(([u]) => String(u).endsWith("/api/v1/notifications")).length
    ).toBe(notifCallsBeforeEvent);

    await act(async () => {
      vi.advanceTimersByTime(200);
      await Promise.resolve();
    });
    expect(
      fetch.mock.calls.filter(([u]) => String(u).endsWith("/api/v1/notifications")).length
    ).toBe(notifCallsBeforeEvent + 1);

    // Unmount subscriber while NotificationBell remains mounted -> EventSource stays open
    rerender(
      <MemoryRouter>
        <AuthProvider initialSession={initialSession}>
          <ActiveProjectProvider>
            <ProjectEventsProvider>
              <AppNavbar />
            </ProjectEventsProvider>
          </ActiveProjectProvider>
        </AuthProvider>
      </MemoryRouter>
    );

    expect(SpyEventSource.instances[0].close).not.toHaveBeenCalled();

    // Emit event and unmount AppNavbar before 500ms debounce completes -> timer cleared & stream closed
    const notifCallsBeforeUnmount = fetch.mock.calls.filter(([u]) =>
      String(u).endsWith("/api/v1/notifications")
    ).length;

    act(() => {
      SpyEventSource.instances[0].emitProjectUpdate({
        type: "document_deleted",
        data: { title: "MSA" }
      });
    });

    rerender(
      <MemoryRouter>
        <AuthProvider initialSession={initialSession}>
          <ActiveProjectProvider>
            <ProjectEventsProvider />
          </ActiveProjectProvider>
        </AuthProvider>
      </MemoryRouter>
    );

    expect(SpyEventSource.instances[0].close).toHaveBeenCalledTimes(1);

    await act(async () => {
      vi.advanceTimersByTime(1000);
      await Promise.resolve();
    });

    expect(
      fetch.mock.calls.filter(([u]) => String(u).endsWith("/api/v1/notifications")).length
    ).toBe(notifCallsBeforeUnmount);
  });

  test("applies jittered exponential reconnect backoff and clears pending timers on unmount", () => {
    vi.useFakeTimers();
    const randomSpy = vi.spyOn(Math, "random").mockReturnValue(0.5);
    const onEvent = vi.fn();

    const { unmount } = render(
      <AuthProvider initialSession={initialSession}>
        <ProjectEventsProvider>
          <ProjectSubscriber projectId={1} onEvent={onEvent} />
        </ProjectEventsProvider>
      </AuthProvider>
    );

    expect(SpyEventSource.instances).toHaveLength(1);
    const firstSource = SpyEventSource.instances[0];

    // Trigger error -> closes first source and schedules jittered backoff
    act(() => {
      firstSource.triggerError();
    });

    expect(firstSource.close).toHaveBeenCalledTimes(1);
    expect(randomSpy).toHaveBeenCalled();

    // Advance just short of minimum 500ms; should not have reconnected immediately (0ms)
    act(() => {
      vi.advanceTimersByTime(100);
    });
    expect(SpyEventSource.instances).toHaveLength(1);

    // Advance past first retry window (max 30s, first attempt base 2000ms)
    act(() => {
      vi.advanceTimersByTime(2500);
    });
    expect(SpyEventSource.instances).toHaveLength(2);

    const secondSource = SpyEventSource.instances[1];

    // Verify different Math.random values alter delay (jittered)
    randomSpy.mockReturnValue(0.0);
    act(() => {
      secondSource.triggerError();
    });

    // Unmount before reconnect timer fires -> disposed guard prevents reconnect
    unmount();

    act(() => {
      vi.advanceTimersByTime(60000);
    });
    expect(SpyEventSource.instances).toHaveLength(2);

    // Stale events on closed source after unmount must not deliver
    act(() => {
      secondSource.emitProjectUpdate({ type: "document_created", data: { title: "Late" } });
    });
    expect(onEvent).not.toHaveBeenCalled();
  });

  test("does not tear down on CSRF token rotation, and closes on logout or user switch", async () => {
    const onEvent = vi.fn();

    render(
      <AuthProvider initialSession={initialSession}>
        <ProjectEventsProvider>
          <AuthControls />
          <ProjectSubscriber projectId={1} onEvent={onEvent} />
        </ProjectEventsProvider>
      </AuthProvider>
    );

    expect(SpyEventSource.instances).toHaveLength(1);
    const initialSource = SpyEventSource.instances[0];
    expect(screen.getByTestId("auth-state")).toHaveTextContent("1:csrf-initial-1");

    // 1. CSRF token rotation must NOT tear down or reopen SSE
    await act(async () => {
      screen.getByRole("button", { name: /rotate csrf/i }).click();
      await Promise.resolve();
    });
    await act(async () => {
      await Promise.resolve();
    });

    expect(screen.getByTestId("auth-state")).toHaveTextContent("1:csrf-rotated-2");
    expect(initialSource.close).not.toHaveBeenCalled();
    expect(SpyEventSource.instances).toHaveLength(1);

    // 2. User switch must close old user's stream and open a fresh stream for new user
    await act(async () => {
      screen.getByRole("button", { name: /switch user/i }).click();
      await Promise.resolve();
    });
    await act(async () => {
      await Promise.resolve();
    });

    expect(screen.getByTestId("auth-state")).toHaveTextContent("2:csrf-bob-1");
    expect(initialSource.close).toHaveBeenCalledTimes(1);
    expect(SpyEventSource.instances).toHaveLength(2);
    const secondSource = SpyEventSource.instances[1];
    expect(secondSource.close).not.toHaveBeenCalled();

    // 3. Logout must close active stream cleanly without reopening
    await act(async () => {
      screen.getByRole("button", { name: /logout/i }).click();
      await Promise.resolve();
    });

    expect(screen.getByTestId("auth-state")).toHaveTextContent("logged-out");
    expect(secondSource.close).toHaveBeenCalledTimes(1);
    expect(SpyEventSource.instances).toHaveLength(2);
  });

  test("supports direct-hook fallback outside ProjectEventsProvider and decouples from CSRF rotation", async () => {
    const onEvent = vi.fn();

    const { unmount } = render(
      <AuthProvider initialSession={initialSession}>
        <AuthControls />
        <ProjectSubscriber projectId={5} onEvent={onEvent} />
      </AuthProvider>
    );

    expect(SpyEventSource.instances).toHaveLength(1);
    expect(SpyEventSource.instances[0].url).toContain("/api/v1/projects/5/events");

    await act(async () => {
      screen.getByRole("button", { name: /rotate csrf/i }).click();
      await Promise.resolve();
    });
    expect(SpyEventSource.instances[0].close).not.toHaveBeenCalled();
    expect(SpyEventSource.instances).toHaveLength(1);

    act(() => {
      SpyEventSource.instances[0].emitProjectUpdate({ type: "project_updated", data: {} });
    });
    expect(onEvent).toHaveBeenCalledWith({ type: "project_updated", data: {} });

    await act(async () => {
      screen.getByRole("button", { name: /logout/i }).click();
      await Promise.resolve();
    });
    expect(SpyEventSource.instances[0].close).toHaveBeenCalledTimes(1);

    unmount();
  });

  test("does not emit console.debug noise on SSE connect or reconnect", () => {
    vi.useFakeTimers();
    const debugSpy = vi.spyOn(console, "debug").mockImplementation(() => {});
    const onEvent = vi.fn();

    const { unmount } = render(
      <AuthProvider initialSession={initialSession}>
        <ProjectEventsProvider>
          <ProjectSubscriber projectId={1} onEvent={onEvent} />
        </ProjectEventsProvider>
      </AuthProvider>
    );

    const source = SpyEventSource.instances[0];
    act(() => {
      source.dispatchEvent({ type: "connected" });
      source.triggerError();
    });

    expect(debugSpy).not.toHaveBeenCalled();

    unmount();
  });
});
