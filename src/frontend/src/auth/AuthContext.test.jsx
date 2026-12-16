import { useRef } from "react";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { AuthProvider, useAuth } from "./AuthContext";

const AUTH_STORAGE_KEY = "redline.week7.session";
const AUTH_LOGOUT_EVENT_KEY = `${AUTH_STORAGE_KEY}.logout`;
const ACTIVE_PROJECT_STORAGE_KEY = "redline_active_project";

function jsonResponse(payload, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => payload
  };
}

const storedSession = {
  csrf_token: "stale-csrf-token",
  user: {
    id: 1,
    email: "reviewer@example.com",
    display_name: "Reviewer",
    is_active: true
  },
  pending_project_invitations: []
};

function AuthProbe() {
  const { isAuthenticated, isAuthReady, logout, user } = useAuth();

  return (
    <div>
      <output data-testid="auth-state">
        {isAuthReady ? "ready" : "checking"}:{isAuthenticated ? "signed-in" : "signed-out"}
      </output>
      <output data-testid="user-email">{user?.email ?? "none"}</output>
      <button type="button" onClick={logout}>
        Log out
      </button>
    </div>
  );
}

function AuthMutationProbe() {
  const { changePassword, loginWithGoogle, updateProfile, uploadAvatar, removeAvatar, user } = useAuth();

  return (
    <div>
      <output data-testid="display-name">{user?.display_name ?? "none"}</output>
      <output data-testid="avatar-url">{user?.avatar_url ?? "none"}</output>
      <button type="button" onClick={() => loginWithGoogle("google-id-token")}>
        Login with Google
      </button>
      <button type="button" onClick={() => updateProfile({ display_name: "Updated Reviewer" })}>
        Update Profile
      </button>
      <button
        type="button"
        onClick={() => changePassword({ current_password: "redline123", new_password: "newpass123" })}
      >
        Change Password
      </button>
      <button
        type="button"
        onClick={() => {
          const file = new File(["fake"], "avatar.png", { type: "image/png" });
          uploadAvatar(file);
        }}
      >
        Upload Avatar
      </button>
      <button type="button" onClick={() => removeAvatar()}>
        Remove Avatar
      </button>
    </div>
  );
}

describe("AuthProvider session security", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn());
    window.localStorage.clear();
    window.sessionStorage.clear();
  });

  afterEach(() => {
    cleanup();
    vi.useRealTimers();
    vi.unstubAllGlobals();
    window.localStorage.clear();
    window.sessionStorage.clear();
  });

  test("validates a stored session with the backend before trusting it", async () => {
    window.sessionStorage.setItem(AUTH_STORAGE_KEY, JSON.stringify(storedSession));
    fetch.mockResolvedValueOnce(jsonResponse({ detail: "Invalid token" }, 401));

    render(
      <AuthProvider>
        <AuthProbe />
      </AuthProvider>
    );

    expect(screen.getByTestId("auth-state")).toHaveTextContent("checking:signed-out");

    await waitFor(() => {
      expect(screen.getByTestId("auth-state")).toHaveTextContent("ready:signed-out");
    });

    expect(window.sessionStorage.getItem(AUTH_STORAGE_KEY)).toBeNull();
    expect(window.localStorage.getItem(AUTH_STORAGE_KEY)).toBeNull();
    expect(fetch).toHaveBeenCalledWith(
      expect.stringContaining("/api/v1/auth/me"),
      expect.objectContaining({
        credentials: "include"
      })
    );
    expect(fetch.mock.calls[0][1].headers.Authorization).toBeUndefined();
  });

  test("clears stored session when /auth/me fails with 403 Forbidden", async () => {
    window.sessionStorage.setItem(AUTH_STORAGE_KEY, JSON.stringify(storedSession));
    fetch.mockResolvedValueOnce(jsonResponse({ detail: "Forbidden" }, 403));

    render(
      <AuthProvider>
        <AuthProbe />
      </AuthProvider>
    );

    expect(screen.getByTestId("auth-state")).toHaveTextContent("checking:signed-out");

    await waitFor(() => {
      expect(screen.getByTestId("auth-state")).toHaveTextContent("ready:signed-out");
    });

    expect(window.sessionStorage.getItem(AUTH_STORAGE_KEY)).toBeNull();
    expect(window.localStorage.getItem(AUTH_STORAGE_KEY)).toBeNull();
  });

  test("preserves stored session when /auth/me fails with HTTP 502", async () => {
    window.sessionStorage.setItem(AUTH_STORAGE_KEY, JSON.stringify(storedSession));
    fetch.mockImplementation((input) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(jsonResponse({ detail: "Bad Gateway" }, 502));
      }
      if (url.includes("/api/v1/auth/my-invitations")) {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      return Promise.resolve(jsonResponse({}));
    });

    render(
      <AuthProvider>
        <AuthProbe />
      </AuthProvider>
    );

    expect(screen.getByTestId("auth-state")).toHaveTextContent("checking:signed-out");

    await waitFor(() => {
      expect(screen.getByTestId("auth-state")).toHaveTextContent("ready:signed-in");
    });

    expect(screen.getByTestId("user-email")).toHaveTextContent("reviewer@example.com");
    expect(JSON.parse(window.sessionStorage.getItem(AUTH_STORAGE_KEY))).toMatchObject({
      csrf_token: "stale-csrf-token",
      user: {
        email: "reviewer@example.com"
      }
    });
  });

  test("preserves stored session when /auth/me fails with a network error (status 0)", async () => {
    window.sessionStorage.setItem(AUTH_STORAGE_KEY, JSON.stringify(storedSession));
    fetch.mockImplementation((input) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/me")) {
        return Promise.reject(new TypeError("Failed to fetch"));
      }
      if (url.includes("/api/v1/auth/my-invitations")) {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      return Promise.resolve(jsonResponse({}));
    });

    render(
      <AuthProvider>
        <AuthProbe />
      </AuthProvider>
    );

    expect(screen.getByTestId("auth-state")).toHaveTextContent("checking:signed-out");

    await waitFor(() => {
      expect(screen.getByTestId("auth-state")).toHaveTextContent("ready:signed-in");
    });

    expect(screen.getByTestId("user-email")).toHaveTextContent("reviewer@example.com");
    expect(JSON.parse(window.sessionStorage.getItem(AUTH_STORAGE_KEY))).toMatchObject({
      csrf_token: "stale-csrf-token",
      user: {
        email: "reviewer@example.com"
      }
    });
  });

  test("refreshes user details when a stored session is accepted", async () => {
    window.sessionStorage.setItem(AUTH_STORAGE_KEY, JSON.stringify(storedSession));
    fetch.mockResolvedValueOnce(
      jsonResponse({
        data: {
          id: 1,
          email: "fresh@example.com",
          display_name: "Fresh Reviewer",
          is_active: true
        }
      })
    );

    render(
      <AuthProvider>
        <AuthProbe />
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByTestId("auth-state")).toHaveTextContent("ready:signed-in");
    });

    expect(screen.getByTestId("user-email")).toHaveTextContent("fresh@example.com");
    expect(JSON.parse(window.sessionStorage.getItem(AUTH_STORAGE_KEY))).toMatchObject({
      csrf_token: "stale-csrf-token",
      user: {
        email: "fresh@example.com"
      }
    });
    expect(window.localStorage.getItem(AUTH_STORAGE_KEY)).toBeNull();
  });

  test("logout clears session storage and synchronizes across tabs without storing auth token in local storage", async () => {
    window.sessionStorage.setItem(AUTH_STORAGE_KEY, JSON.stringify(storedSession));
    window.localStorage.setItem(ACTIVE_PROJECT_STORAGE_KEY, JSON.stringify({ id: 42, name: "Stale Project" }));

    render(
      <AuthProvider initialSession={storedSession}>
        <AuthProbe />
      </AuthProvider>
    );

    expect(screen.getByTestId("auth-state")).toHaveTextContent("ready:signed-in");

    fireEvent.click(screen.getByRole("button", { name: /log out/i }));

    await waitFor(() => {
      expect(screen.getByTestId("auth-state")).toHaveTextContent("ready:signed-out");
    });
    expect(window.sessionStorage.getItem(AUTH_STORAGE_KEY)).toBeNull();
    expect(window.localStorage.getItem(AUTH_STORAGE_KEY)).toBeNull();
    expect(window.localStorage.getItem(ACTIVE_PROJECT_STORAGE_KEY)).toBeNull();
    expect(window.localStorage.getItem(AUTH_LOGOUT_EVENT_KEY)).toBeTruthy();

    window.sessionStorage.setItem(AUTH_STORAGE_KEY, JSON.stringify(storedSession));
    window.localStorage.setItem(ACTIVE_PROJECT_STORAGE_KEY, JSON.stringify({ id: 43, name: "Cross Tab Stale" }));

    render(
      <AuthProvider initialSession={storedSession}>
        <AuthProbe />
      </AuthProvider>
    );

    act(() => {
      window.dispatchEvent(
        new StorageEvent("storage", {
          key: AUTH_LOGOUT_EVENT_KEY,
          oldValue: null,
          newValue: "2026-05-09T00:00:00.000Z"
        })
      );
    });

    await waitFor(() => {
      expect(screen.getAllByTestId("auth-state").at(-1)).toHaveTextContent("ready:signed-out");
    });
    expect(window.sessionStorage.getItem(AUTH_STORAGE_KEY)).toBeNull();
    expect(window.localStorage.getItem(ACTIVE_PROJECT_STORAGE_KEY)).toBeNull();
  });

  test("commits Google sessions and refreshes stored user profile details", async () => {
    let mockUser = {
      id: 5,
      email: "google@example.com",
      display_name: "Google Reviewer",
      has_password: false,
      google_linked: true,
      is_active: true
    };

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.includes("/api/v1/auth/google") && method === "POST") {
        return Promise.resolve(
          jsonResponse({
            data: {
              csrf_token: "google-csrf-token",
              user: mockUser,
              pending_project_invitations: []
            }
          })
        );
      }

      if (url.includes("/api/v1/auth/me/invitations") && method === "GET") {
        return Promise.resolve(jsonResponse([]));
      }

      if (url.includes("/api/v1/auth/me") && method === "PATCH") {
        mockUser = { ...mockUser, display_name: "Updated Reviewer" };
        return Promise.resolve(jsonResponse({ data: mockUser }));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    render(
      <AuthProvider>
        <AuthMutationProbe />
      </AuthProvider>
    );

    fireEvent.click(screen.getByRole("button", { name: /login with google/i }));

    await waitFor(() => {
      expect(screen.getByTestId("display-name")).toHaveTextContent("Google Reviewer");
    });
    expect(JSON.parse(window.sessionStorage.getItem(AUTH_STORAGE_KEY))).toMatchObject({
      csrf_token: "google-csrf-token",
      user: {
        email: "google@example.com"
      }
    });
    expect(window.localStorage.getItem(AUTH_STORAGE_KEY)).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: /update profile/i }));

    await waitFor(() => {
      expect(screen.getByTestId("display-name")).toHaveTextContent("Updated Reviewer");
    });

    expect(fetch).toHaveBeenCalledWith(
      expect.stringContaining("/api/v1/auth/google"),
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ credential: "google-id-token" })
      })
    );
    expect(fetch).toHaveBeenCalledWith(
      expect.stringContaining("/api/v1/auth/me"),
      expect.objectContaining({
        method: "PATCH",
        headers: expect.objectContaining({
          "X-CSRF-Token": "google-csrf-token"
        }),
        credentials: "include",
        body: JSON.stringify({ display_name: "Updated Reviewer" })
      })
    );
    const updateCall = fetch.mock.calls.find(
      ([url, opts]) => String(url).includes("/api/v1/auth/me") && opts?.method === "PATCH"
    );
    expect(updateCall?.[1]?.headers?.Authorization).toBeUndefined();
  });

  test("uploadAvatar sends multipart POST and updates user avatar_url in session", async () => {
    const sessionWithCsrf = {
      csrf_token: "upload-csrf-token",
      user: {
        id: 10,
        email: "uploader@example.com",
        display_name: "Uploader",
        is_active: true,
        avatar_url: null
      },
      pending_project_invitations: []
    };

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.includes("/api/v1/auth/me/invitations") && method === "GET") {
        return Promise.resolve(jsonResponse([]));
      }

      if (url.includes("/api/v1/auth/me/avatar") && method === "POST") {
        return Promise.resolve(
          jsonResponse({
            data: {
              id: 10,
              email: "uploader@example.com",
              display_name: "Uploader",
              is_active: true,
              avatar_url: "/uploads/avatars/user-10/abc.webp"
            }
          })
        );
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    render(
      <AuthProvider initialSession={sessionWithCsrf}>
        <AuthMutationProbe />
      </AuthProvider>
    );

    expect(screen.getByTestId("avatar-url")).toHaveTextContent("none");

    fireEvent.click(screen.getByRole("button", { name: /upload avatar/i }));

    await waitFor(() => {
      expect(screen.getByTestId("avatar-url")).toHaveTextContent("/uploads/avatars/user-10/abc.webp");
    });

    expect(fetch).toHaveBeenCalledWith(
      expect.stringContaining("/api/v1/auth/me/avatar"),
      expect.objectContaining({
        method: "POST",
        credentials: "include"
      })
    );

    // Verify FormData was sent (not JSON)
    const callBody = fetch.mock.calls.find(
      ([url, opts]) => String(url).includes("/api/v1/auth/me/avatar") && opts?.method === "POST"
    )?.[1]?.body;
    expect(callBody).toBeInstanceOf(FormData);

    // Verify session storage updated
    const stored = JSON.parse(window.sessionStorage.getItem(AUTH_STORAGE_KEY));
    expect(stored.user.avatar_url).toBe("/uploads/avatars/user-10/abc.webp");
  });

  test("removeAvatar sends DELETE and clears avatar_url in session", async () => {
    const sessionWithAvatar = {
      csrf_token: "remove-csrf-token",
      user: {
        id: 11,
        email: "remover@example.com",
        display_name: "Remover",
        is_active: true,
        avatar_url: "/uploads/avatars/user-11/old.webp"
      },
      pending_project_invitations: []
    };

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.includes("/api/v1/auth/me/invitations") && method === "GET") {
        return Promise.resolve(jsonResponse([]));
      }

      if (url.includes("/api/v1/auth/me/avatar") && method === "DELETE") {
        return Promise.resolve(
          jsonResponse({
            data: {
              id: 11,
              email: "remover@example.com",
              display_name: "Remover",
              is_active: true,
              avatar_url: null
            }
          })
        );
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    render(
      <AuthProvider initialSession={sessionWithAvatar}>
        <AuthMutationProbe />
      </AuthProvider>
    );

    expect(screen.getByTestId("avatar-url")).toHaveTextContent("/uploads/avatars/user-11/old.webp");

    fireEvent.click(screen.getByRole("button", { name: /remove avatar/i }));

    await waitFor(() => {
      expect(screen.getByTestId("avatar-url")).toHaveTextContent("none");
    });

    expect(fetch).toHaveBeenCalledWith(
      expect.stringContaining("/api/v1/auth/me/avatar"),
      expect.objectContaining({
        method: "DELETE",
        credentials: "include",
        headers: expect.objectContaining({
          "X-CSRF-Token": "remove-csrf-token"
        })
      })
    );

    // No auth token in localStorage
    expect(window.localStorage.getItem(AUTH_STORAGE_KEY)).toBeNull();

    // Session storage updated
    const stored = JSON.parse(window.sessionStorage.getItem(AUTH_STORAGE_KEY));
    expect(stored.user.avatar_url).toBeNull();
  });

  test("clears liveInvitations and cached contract chat partials on logout and session switch", async () => {
    function SessionIsolationProbe() {
      const { isAuthenticated, login, logout, pendingProjectInvitations, user } = useAuth();

      return (
        <div>
          <output data-testid="probe-auth">{isAuthenticated ? `in:${user?.id}` : "out"}</output>
          <output data-testid="probe-invites">{JSON.stringify(pendingProjectInvitations)}</output>
          <button
            type="button"
            onClick={() => login({ email: "user-a@example.com", password: "secret" })}
          >
            Login User A
          </button>
          <button
            type="button"
            onClick={() => login({ email: "user-b@example.com", password: "secret" })}
          >
            Login User B
          </button>
          <button type="button" onClick={logout}>
            Logout Probe
          </button>
        </div>
      );
    }

    let activeEmail = null;
    let userBInvitesResolve;
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.includes("/api/v1/auth/login") && method === "POST") {
        const body = JSON.parse(init.body || "{}");
        activeEmail = body.email;
        if (body.email === "user-a@example.com") {
          return Promise.resolve(
            jsonResponse({
              data: {
                csrf_token: "csrf-user-a",
                user: { id: 1, email: "user-a@example.com", display_name: "User A", is_active: true },
                pending_project_invitations: []
              }
            })
          );
        }
        return Promise.resolve(
          jsonResponse({
            data: {
              csrf_token: "csrf-user-b",
              user: { id: 2, email: "user-b@example.com", display_name: "User B", is_active: true },
              pending_project_invitations: []
            }
          })
        );
      }

      if (url.includes("/api/v1/auth/my-invitations") && method === "GET") {
        if (activeEmail === "user-a@example.com") {
          return Promise.resolve(
            jsonResponse({
              data: [
                { id: 99, project_id: 50, project_name: "Secret Project A", role: "reviewer" }
              ]
            })
          );
        }
        return new Promise((resolve) => {
          userBInvitesResolve = resolve;
        });
      }

      if (url.includes("/api/v1/auth/logout") && method === "POST") {
        return Promise.resolve(jsonResponse({ ok: true }));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    render(
      <AuthProvider>
        <SessionIsolationProbe />
      </AuthProvider>
    );

    fireEvent.click(screen.getByRole("button", { name: /login user a/i }));

    await waitFor(() => {
      expect(screen.getByTestId("probe-auth")).toHaveTextContent("in:1");
      expect(screen.getByTestId("probe-invites")).toHaveTextContent("Secret Project A");
    });

    window.localStorage.setItem("redline.contractChat.partial.1.2", "Confidential clause text");
    window.sessionStorage.setItem("redline.contractChat.partial.1.10.2", "Confidential session text");

    fireEvent.click(screen.getByRole("button", { name: /logout probe/i }));

    await waitFor(() => {
      expect(screen.getByTestId("probe-auth")).toHaveTextContent("out");
    });

    expect(screen.getByTestId("probe-invites")).not.toHaveTextContent("Secret Project A");
    expect(window.localStorage.getItem("redline.contractChat.partial.1.2")).toBeNull();
    expect(window.sessionStorage.getItem("redline.contractChat.partial.1.10.2")).toBeNull();

    // Log in User B while User B's invitation poll is still pending: User A's invite must not leak
    fireEvent.click(screen.getByRole("button", { name: /login user b/i }));
    await waitFor(() => {
      expect(screen.getByTestId("probe-auth")).toHaveTextContent("in:2");
    });
    expect(screen.getByTestId("probe-invites")).not.toHaveTextContent("Secret Project A");

    await act(async () => {
      userBInvitesResolve?.(jsonResponse([]));
    });

    // Also verify direct session switch (User A -> User B without explicit logout)
    fireEvent.click(screen.getByRole("button", { name: /login user a/i }));
    await waitFor(() => {
      expect(screen.getByTestId("probe-auth")).toHaveTextContent("in:1");
      expect(screen.getByTestId("probe-invites")).toHaveTextContent("Secret Project A");
    });

    window.localStorage.setItem("redline.contractChat.partial.1.2", "Confidential clause text");
    window.sessionStorage.setItem("redline.contractChat.partial.1.10.2", "Confidential session text");

    fireEvent.click(screen.getByRole("button", { name: /login user b/i }));
    await waitFor(() => {
      expect(screen.getByTestId("probe-auth")).toHaveTextContent("in:2");
    });

    expect(screen.getByTestId("probe-invites")).not.toHaveTextContent("Secret Project A");
    expect(window.localStorage.getItem("redline.contractChat.partial.1.2")).toBeNull();
    expect(window.sessionStorage.getItem("redline.contractChat.partial.1.10.2")).toBeNull();

    await act(async () => {
      userBInvitesResolve?.(jsonResponse([]));
    });
  });

  test("keeps logout identity stable and avoids redundant re-renders on unchanged 30s invitation polls", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let pollCalls = 0;
    const renderSnapshots = [];

    function PollStabilityProbe() {
      const auth = useAuth();
      const renderCountRef = useRef(0);
      renderCountRef.current += 1;
      renderSnapshots.push({
        renderCount: renderCountRef.current,
        contextValue: auth,
        logout: auth.logout
      });

      return (
        <div>
          <output data-testid="stability-renders">{renderCountRef.current}</output>
          <output data-testid="stability-invites">{JSON.stringify(auth.pendingProjectInvitations)}</output>
        </div>
      );
    }

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.includes("/api/v1/auth/my-invitations") && method === "GET") {
        pollCalls += 1;
        if (pollCalls <= 2) {
          return Promise.resolve(jsonResponse({ data: [] }));
        }
        return Promise.resolve(
          jsonResponse({
            data: [{ id: 99, project_id: 50, project_name: "New Invite", role: "reviewer" }]
          })
        );
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    render(
      <AuthProvider initialSession={storedSession}>
        <PollStabilityProbe />
      </AuthProvider>
    );

    await waitFor(() => {
      expect(pollCalls).toBe(1);
    });
    await act(async () => {
      await Promise.resolve();
    });

    const baselineSnapshot = renderSnapshots.at(-1);

    // 30s tick with unchanged [] payload must not recreate logout, context value, or re-render consumers
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });

    expect(pollCalls).toBe(2);
    const snapshotAfterUnchangedPoll = renderSnapshots.at(-1);
    expect(snapshotAfterUnchangedPoll.renderCount).toBe(baselineSnapshot.renderCount);
    expect(snapshotAfterUnchangedPoll.contextValue).toBe(baselineSnapshot.contextValue);
    expect(snapshotAfterUnchangedPoll.logout).toBe(baselineSnapshot.logout);

    // 60s tick with a real invitation change updates UI, but logout identity remains strictly identical
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });

    expect(pollCalls).toBe(3);
    expect(screen.getByTestId("stability-invites")).toHaveTextContent("New Invite");
    const snapshotAfterChangedPoll = renderSnapshots.at(-1);
    expect(snapshotAfterChangedPoll.logout).toBe(baselineSnapshot.logout);

    // 90s tick with identical non-empty invitation payload must not trigger redundant re-renders
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });

    expect(pollCalls).toBe(4);
    const snapshotAfterRepeatInvitePoll = renderSnapshots.at(-1);
    expect(snapshotAfterRepeatInvitePoll.renderCount).toBe(snapshotAfterChangedPoll.renderCount);
    expect(snapshotAfterRepeatInvitePoll.contextValue).toBe(snapshotAfterChangedPoll.contextValue);
    expect(snapshotAfterRepeatInvitePoll.logout).toBe(baselineSnapshot.logout);
  });

  test("synchronizes sessionCsrfRef across changePassword CSRF rotation so immediate logout sends the rotated token", async () => {
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.includes("/api/v1/auth/my-invitations") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.includes("/api/v1/auth/me/password") && method === "POST") {
        return Promise.resolve(
          jsonResponse({
            data: {
              user: { ...storedSession.user },
              csrf_token: "rotated-csrf-token"
            }
          })
        );
      }

      if (url.includes("/api/v1/auth/logout") && method === "POST") {
        return Promise.resolve(jsonResponse({}, 204));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    function RotationLogoutProbe() {
      const { changePassword, logout } = useAuth();
      return (
        <button
          type="button"
          onClick={async () => {
            await changePassword({ current_password: "old-password", new_password: "new-password" });
            logout();
          }}
        >
          Rotate and logout
        </button>
      );
    }

    render(
      <AuthProvider initialSession={storedSession}>
        <RotationLogoutProbe />
      </AuthProvider>
    );

    fireEvent.click(screen.getByRole("button", { name: /rotate and logout/i }));

    await waitFor(() => {
      const logoutCall = fetch.mock.calls.find(
        ([url, opts]) => String(url).includes("/api/v1/auth/logout") && opts?.method === "POST"
      );
      expect(logoutCall).toBeTruthy();
      expect(logoutCall[1].headers["X-CSRF-Token"]).toBe("rotated-csrf-token");
    });
  });

  test("tracks passwordRemovedNotice from Google login and clears it after setPassword with CSRF rotation", async () => {
    const googleUser = {
      id: 12,
      email: "victim@example.com",
      display_name: "Real Owner",
      has_password: false,
      google_linked: true,
      is_active: true
    };

    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";

      if (url.includes("/api/v1/auth/google") && method === "POST") {
        return Promise.resolve(
          jsonResponse({
            data: {
              csrf_token: "google-removed-csrf",
              user: googleUser,
              pending_project_invitations: [],
              password_removed: true
            }
          })
        );
      }

      if (url.includes("/api/v1/auth/me/password/set") && method === "POST") {
        return Promise.resolve(
          jsonResponse({
            data: {
              user: { ...googleUser, has_password: true },
              csrf_token: "after-set-csrf"
            }
          })
        );
      }

      if (url.includes("/api/v1/auth/my-invitations") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: [] }));
      }

      if (url.includes("/api/v1/auth/logout") && method === "POST") {
        return Promise.resolve(jsonResponse({}, 204));
      }

      return Promise.reject(new Error(`Unhandled request: ${url} ${method}`));
    });

    function PasswordSetupProbe() {
      const { loginWithGoogle, setPassword, logout, passwordRemovedNotice, user } = useAuth();
      return (
        <div>
          <output data-testid="notice">{passwordRemovedNotice ? "removed" : "none"}</output>
          <output data-testid="has-password">{user?.has_password ? "yes" : "no"}</output>
          <button type="button" onClick={() => void loginWithGoogle("google-token")}>
            Google Sign In
          </button>
          <button
            type="button"
            onClick={async () => {
              await setPassword({ new_password: "new-password-123" });
              logout();
            }}
          >
            Set Password And Logout
          </button>
        </div>
      );
    }

    render(
      <AuthProvider>
        <PasswordSetupProbe />
      </AuthProvider>
    );

    expect(screen.getByTestId("notice")).toHaveTextContent("none");

    fireEvent.click(screen.getByRole("button", { name: /google sign in/i }));

    await waitFor(() => {
      expect(screen.getByTestId("notice")).toHaveTextContent("removed");
      expect(screen.getByTestId("has-password")).toHaveTextContent("no");
    });

    const storedAfterGoogle = JSON.parse(window.sessionStorage.getItem(AUTH_STORAGE_KEY));
    expect(storedAfterGoogle.password_removed).toBeUndefined();

    fireEvent.click(screen.getByRole("button", { name: /set password and logout/i }));

    await waitFor(() => {
      const logoutCall = fetch.mock.calls.find(
        ([url, opts]) => String(url).includes("/api/v1/auth/logout") && opts?.method === "POST"
      );
      expect(logoutCall).toBeTruthy();
      expect(logoutCall[1].headers["X-CSRF-Token"]).toBe("after-set-csrf");
    });
    expect(screen.getByTestId("notice")).toHaveTextContent("none");
  });

  test("pauses invitation polling while document is hidden and resumes on visibilitychange", async () => {
    vi.useFakeTimers();
    const originalHidden = Object.getOwnPropertyDescriptor(document, "hidden");
    const setDocumentHidden = (hidden) => {
      Object.defineProperty(document, "hidden", {
        configurable: true,
        get: () => hidden
      });
    };
    setDocumentHidden(false);

    fetch.mockImplementation((input) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/my-invitations")) {
        return Promise.resolve(jsonResponse({ data: [] }));
      }
      return Promise.resolve(jsonResponse({ data: [] }));
    });

    try {
      render(
        <AuthProvider initialSession={storedSession}>
          <AuthProbe />
        </AuthProvider>
      );

      await act(async () => {
        await Promise.resolve();
      });

      const countInvitationCalls = () =>
        fetch.mock.calls.filter(([url]) => String(url).includes("/api/v1/auth/my-invitations")).length;

      expect(countInvitationCalls()).toBe(1);

      await act(async () => {
        vi.advanceTimersByTime(30_000);
        await Promise.resolve();
      });
      expect(countInvitationCalls()).toBe(2);

      // Hide tab -> polling stops
      setDocumentHidden(true);
      act(() => {
        document.dispatchEvent(new Event("visibilitychange"));
      });

      await act(async () => {
        vi.advanceTimersByTime(90_000);
        await Promise.resolve();
      });
      expect(countInvitationCalls()).toBe(2);

      // Show tab again -> refreshes immediately and resumes 30s interval
      setDocumentHidden(false);
      await act(async () => {
        document.dispatchEvent(new Event("visibilitychange"));
        await Promise.resolve();
      });
      expect(countInvitationCalls()).toBe(3);

      await act(async () => {
        vi.advanceTimersByTime(30_000);
        await Promise.resolve();
      });
      expect(countInvitationCalls()).toBe(4);

      // Redundant visibilitychange while already visible does not fire an extra poll
      await act(async () => {
        document.dispatchEvent(new Event("visibilitychange"));
        await Promise.resolve();
      });
      expect(countInvitationCalls()).toBe(4);
    } finally {
      if (originalHidden) {
        Object.defineProperty(document, "hidden", originalHidden);
      } else {
        delete document.hidden;
      }
    }
  });

  test("defers initial invitation poll when mounted while document is hidden until tab becomes visible", async () => {
    vi.useFakeTimers();
    const originalHidden = Object.getOwnPropertyDescriptor(document, "hidden");
    const setDocumentHidden = (hidden) => {
      Object.defineProperty(document, "hidden", {
        configurable: true,
        get: () => hidden
      });
    };
    setDocumentHidden(true);

    fetch.mockImplementation(() => Promise.resolve(jsonResponse({ data: [] })));

    try {
      render(
        <AuthProvider initialSession={storedSession}>
          <AuthProbe />
        </AuthProvider>
      );

      await act(async () => {
        vi.advanceTimersByTime(60_000);
        await Promise.resolve();
      });

      const countInvitationCalls = () =>
        fetch.mock.calls.filter(([url]) => String(url).includes("/api/v1/auth/my-invitations")).length;
      expect(countInvitationCalls()).toBe(0);

      setDocumentHidden(false);
      await act(async () => {
        document.dispatchEvent(new Event("visibilitychange"));
        await Promise.resolve();
      });
      expect(countInvitationCalls()).toBe(1);
    } finally {
      if (originalHidden) {
        Object.defineProperty(document, "hidden", originalHidden);
      } else {
        delete document.hidden;
      }
    }
  });

  test("logout clears pending timed-out AI task job IDs so the next user starts fresh", async () => {
    const { generateCompareRunAiSummaryDraft } = await import("../lib/api");
    const storedSession = {
      csrf_token: "user-a-csrf",
      user: { id: 1, email: "a@example.com", display_name: "User A", is_active: true },
      pending_project_invitations: []
    };

    let postCount = 0;
    fetch.mockImplementation((input, init = {}) => {
      const url = String(input);
      const method = init.method || "GET";
      if (url.endsWith("/api/v1/compare-runs/77/ai-summary-drafts/generate") && method === "POST") {
        postCount += 1;
        return Promise.resolve(
          jsonResponse({ data: { job_id: postCount === 1 ? 501 : 502, status: "queued", active: true } }, 202)
        );
      }
      if (url.endsWith("/api/v1/ai-jobs/501") && method === "GET") {
        return Promise.resolve(jsonResponse({ data: { job_id: 501, status: "running", active: true } }));
      }
      if (url.endsWith("/api/v1/ai-jobs/502") && method === "GET") {
        return Promise.resolve(
          jsonResponse({
            data: { job_id: 502, status: "completed", active: false, result: { summary_text: "Fresh user B summary" } }
          })
        );
      }
      if (url.endsWith("/api/v1/auth/logout") && method === "POST") {
        return Promise.resolve(jsonResponse(null, 204));
      }
      return Promise.resolve(jsonResponse({ data: [] }));
    });

    // User A triggers an AI task that times out -> job 501 is cached in pendingTimedOutAiJobs.
    await expect(
      generateCompareRunAiSummaryDraft("user-a-csrf", 77, { pollIntervalMs: 1, timeoutMs: 0 })
    ).rejects.toMatchObject({ status: 504 });

    render(
      <AuthProvider initialSession={storedSession}>
        <AuthProbe />
      </AuthProvider>
    );
    fireEvent.click(screen.getByRole("button", { name: /log out/i }));
    await waitFor(() => {
      expect(screen.getByTestId("auth-state")).toHaveTextContent("ready:signed-out");
    });

    // After logout, User B calling the same action starts a fresh POST (502) instead of querying job 501.
    const nextResult = await generateCompareRunAiSummaryDraft("user-b-csrf", 77, {
      pollIntervalMs: 1,
      timeoutMs: 5000
    });
    expect(nextResult.summary_text).toBe("Fresh user B summary");
    expect(postCount).toBe(2);
    const job501Calls = fetch.mock.calls.filter(([url]) => String(url).endsWith("/api/v1/ai-jobs/501"));
    expect(job501Calls).toHaveLength(1);
  });
});
