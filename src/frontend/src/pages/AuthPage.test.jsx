import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { AuthProvider } from "../auth/AuthContext";
import { AuthPage } from "./AuthPage";

function jsonResponse(payload, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => payload
  };
}

function renderAuthPage() {
  return render(
    <AuthProvider>
      <MemoryRouter>
        <AuthPage />
      </MemoryRouter>
    </AuthProvider>
  );
}

function switchToRegisterMode() {
  const toggleBtn = screen.getByRole("button", { name: /no account\? create one/i });
  fireEvent.click(toggleBtn);
}

function createMockGoogleIdentity({ credential = "google-id-token" } = {}) {
  let latestCallback = null;
  const prompt = vi.fn();
  const initialize = vi.fn((options) => {
    latestCallback = options.callback;
  });
  const renderButton = vi.fn((container, options = {}) => {
    container.innerHTML = "";
    const btn = document.createElement("button");
    btn.type = "button";
    btn.textContent = options.text === "signup_with" ? "Sign up with Google" : "Continue with Google";
    btn.addEventListener("click", () => {
      if (latestCallback) {
        latestCallback({ credential });
      }
    });
    container.appendChild(btn);
  });

  return {
    api: {
      accounts: {
        id: {
          initialize,
          renderButton,
          prompt
        }
      }
    },
    initialize,
    renderButton,
    prompt,
    triggerCredential(nextCredential = credential) {
      latestCallback?.({ credential: nextCredential });
    }
  };
}

describe("AuthPage", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn());
    window.localStorage.clear();
    window.sessionStorage.clear();
    delete window.google;
    document.querySelectorAll('script[src="https://accounts.google.com/gsi/client"]').forEach((node) => node.remove());
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
    window.localStorage.clear();
    window.sessionStorage.clear();
    delete window.google;
    document.querySelectorAll('script[src="https://accounts.google.com/gsi/client"]').forEach((node) => node.remove());
  });

  test("opens the create-account form when the link asks for it", async () => {
    render(
      <AuthProvider>
        <MemoryRouter initialEntries={["/login?mode=register"]}>
          <AuthPage />
        </MemoryRouter>
      </AuthProvider>
    );

    expect(await screen.findByRole("heading", { name: /create your account/i })).toBeInTheDocument();
    expect(screen.getByLabelText("Display name")).toHaveAttribute("autocomplete", "name");
    expect(screen.getByRole("button", { name: /^create account$/i })).toBeInTheDocument();
  });

  test("opens the sign-in form by default", async () => {
    renderAuthPage();

    expect(await screen.findByRole("heading", { name: /sign in to redline/i })).toBeInTheDocument();
    expect(screen.queryByLabelText("Display name")).not.toBeInTheDocument();
  });

  test("renders readable backend validation feedback when registration fails", async () => {
    fetch.mockResolvedValueOnce(
      jsonResponse(
        {
          detail: [
            {
              type: "string_too_long",
              loc: ["body", "display_name"],
              msg: "String should have at most 255 characters"
            }
          ]
        },
        422
      )
    );

    renderAuthPage();

    // Switch to register mode
    switchToRegisterMode();

    // Fill form
    fireEvent.change(screen.getByLabelText("Email address"), {
      target: { value: "new-user@example.com" }
    });
    fireEvent.change(screen.getByLabelText("Display name"), {
      target: { value: "N".repeat(256) }
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "redline123" }
    });

    // Submit button is the one with type="submit"
    const submitButton = screen.getAllByRole("button", { name: /create account/i })
      .find(btn => btn.type === "submit");
    fireEvent.click(submitButton);

    expect(await screen.findByText("display_name: String should have at most 255 characters")).toBeInTheDocument();
    expect(screen.queryByText("[object Object]")).not.toBeInTheDocument();
  });

  test("blocks registration with a short password before calling the API", async () => {
    fetch.mockResolvedValueOnce(jsonResponse({ data: {} }, 201));

    renderAuthPage();

    // Switch to register mode
    switchToRegisterMode();

    // Fill form
    fireEvent.change(screen.getByLabelText("Email address"), {
      target: { value: "new-user@example.com" }
    });
    fireEvent.change(screen.getByLabelText("Display name"), {
      target: { value: "New User" }
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "short" }
    });

    // Submit via the submit-type button
    const submitButton = screen.getAllByRole("button", { name: /create account/i })
      .find(btn => btn.type === "submit");
    fireEvent.click(submitButton);

    expect(await screen.findByText("Password must be at least 8 characters.")).toBeInTheDocument();
    expect(fetch).not.toHaveBeenCalled();
  });

  test("does not render Google login when no Google client id is configured", () => {
    vi.stubEnv("VITE_GOOGLE_CLIENT_ID", "");

    renderAuthPage();

    expect(screen.queryByRole("button", { name: /continue with google/i })).not.toBeInTheDocument();
  });

  test("renders official Google Identity button via renderButton (never One Tap prompt) and switches text for register mode", async () => {
    vi.stubEnv("VITE_GOOGLE_CLIENT_ID", "google-client-id");
    const mockGoogle = createMockGoogleIdentity();
    window.google = mockGoogle.api;

    renderAuthPage();

    expect(await screen.findByRole("button", { name: /continue with google/i })).toBeInTheDocument();
    await waitFor(() =>
      expect(mockGoogle.initialize).toHaveBeenCalledWith(
        expect.objectContaining({
          client_id: "google-client-id",
          ux_mode: "popup",
          callback: expect.any(Function)
        })
      )
    );
    expect(mockGoogle.renderButton).toHaveBeenCalledWith(
      expect.any(HTMLElement),
      expect.objectContaining({
        type: "standard",
        theme: "outline",
        size: "large",
        text: "continue_with",
        shape: "rectangular",
        logo_alignment: "left"
      })
    );
    expect(mockGoogle.prompt).not.toHaveBeenCalled();

    switchToRegisterMode();

    expect(await screen.findByRole("button", { name: /sign up with google/i })).toBeInTheDocument();
    expect(mockGoogle.renderButton).toHaveBeenLastCalledWith(
      expect.any(HTMLElement),
      expect.objectContaining({
        text: "signup_with"
      })
    );
    expect(mockGoogle.prompt).not.toHaveBeenCalled();
  });

  test("commits a Redline session after Google credential succeeds", async () => {
    vi.stubEnv("VITE_GOOGLE_CLIENT_ID", "google-client-id");
    const mockGoogle = createMockGoogleIdentity({ credential: "google-id-token" });
    window.google = mockGoogle.api;
    fetch.mockResolvedValueOnce(
      jsonResponse({
        data: {
          csrf_token: "redline-google-csrf",
          user: {
            id: 7,
            email: "google-user@example.com",
            display_name: "Google User",
            has_password: false,
            google_linked: true,
            is_active: true,
            created_at: "2026-05-06T00:00:00Z",
            updated_at: "2026-05-06T00:00:00Z"
          },
          pending_project_invitations: []
        }
      })
    );

    renderAuthPage();

    const googleButton = await screen.findByRole("button", { name: /continue with google/i });
    await waitFor(() => expect(googleButton).toBeEnabled());
    fireEvent.click(googleButton);

    expect(mockGoogle.prompt).not.toHaveBeenCalled();
    expect(fetch).toHaveBeenCalledWith(
      expect.stringContaining("/api/v1/auth/google"),
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ credential: "google-id-token" })
      })
    );
    await waitFor(() => {
      expect(JSON.parse(window.sessionStorage.getItem("redline.week7.session"))).toMatchObject({
        csrf_token: "redline-google-csrf",
        user: {
          email: "google-user@example.com",
          google_linked: true
        }
      });
    });
    expect(window.localStorage.getItem("redline.week7.session")).toBeNull();
  });

  test("strips surrounding quotes and whitespace from VITE_GOOGLE_CLIENT_ID", async () => {
    vi.stubEnv("VITE_GOOGLE_CLIENT_ID", ' "quoted-client-id.apps.googleusercontent.com" ');
    const mockGoogle = createMockGoogleIdentity();
    window.google = mockGoogle.api;

    renderAuthPage();

    expect(await screen.findByRole("button", { name: /continue with google/i })).toBeInTheDocument();
    expect(mockGoogle.initialize).toHaveBeenCalledWith(
      expect.objectContaining({
        client_id: "quoted-client-id.apps.googleusercontent.com"
      })
    );
  });

  test("allows retrying Google sign-in after a transient script load failure", async () => {
    vi.stubEnv("VITE_GOOGLE_CLIENT_ID", "google-client-id");

    renderAuthPage();

    const firstScript = await waitFor(() => {
      const node = document.querySelector('script[src="https://accounts.google.com/gsi/client"]');
      expect(node).not.toBeNull();
      return node;
    });
    fireEvent.error(firstScript);

    expect(await screen.findByRole("alert")).toHaveTextContent(/google sign-in failed to load/i);
    const retryButton = await screen.findByRole("button", { name: /retry google sign-in/i });

    const mockGoogle = createMockGoogleIdentity();
    fireEvent.click(retryButton);

    const retryScript = await waitFor(() => {
      const node = document.querySelector('script[src="https://accounts.google.com/gsi/client"]');
      expect(node).not.toBeNull();
      return node;
    });
    window.google = mockGoogle.api;
    fireEvent.load(retryScript);

    expect(await screen.findByRole("button", { name: /continue with google/i })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  test("uses the latest nextPath redirect when Google callback fires after route state changes", async () => {
    vi.stubEnv("VITE_GOOGLE_CLIENT_ID", "google-client-id");
    const mockGoogle = createMockGoogleIdentity({ credential: "google-id-token-2" });
    window.google = mockGoogle.api;
    fetch.mockResolvedValueOnce(
      jsonResponse({
        data: {
          csrf_token: "google-redirect-csrf",
          user: {
            id: 9,
            email: "invitee@example.com",
            display_name: "Invitee",
            has_password: false,
            google_linked: true,
            is_active: true
          },
          pending_project_invitations: []
        }
      })
    );

    const { useNavigate } = await import("react-router-dom");

    function RedirectUpdater() {
      const navigate = useNavigate();
      return (
        <button
          type="button"
          onClick={() => navigate("/login", { state: { from: "/invitations/42#token=secret-invite" } })}
        >
          Switch Redirect
        </button>
      );
    }

    function LocationEcho() {
      const location = useLocation();
      return <output data-testid="current-path">{location.pathname + location.search + location.hash}</output>;
    }

    render(
      <AuthProvider>
        <MemoryRouter initialEntries={["/login"]}>
          <Routes>
            <Route
              path="/login"
              element={
                <>
                  <RedirectUpdater />
                  <AuthPage />
                </>
              }
            />
            <Route path="*" element={<LocationEcho />} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    );

    expect(await screen.findByRole("button", { name: /continue with google/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /switch redirect/i }));

    mockGoogle.triggerCredential("google-id-token-2");

    expect(await screen.findByTestId("current-path")).toHaveTextContent("/invitations/42#token=secret-invite");
  });

  test("does not render unsupported SSO and forgot-password actions", () => {
    renderAuthPage();

    expect(screen.queryByRole("button", { name: /continue with sso/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /forgot password/i })).not.toBeInTheDocument();
  });

  test("hides the Google 'or' divider when VITE_GOOGLE_CLIENT_ID is not configured and shows it when configured", async () => {
    vi.stubEnv("VITE_GOOGLE_CLIENT_ID", "");
    renderAuthPage();
    expect(screen.queryByText(/^or$/i)).not.toBeInTheDocument();
    cleanup();

    vi.stubEnv("VITE_GOOGLE_CLIENT_ID", "google-client-id");
    const mockGoogle = createMockGoogleIdentity();
    window.google = mockGoogle.api;
    renderAuthPage();
    expect(await screen.findByText(/^or$/i)).toBeInTheDocument();
  });

  test("sets appropriate autoComplete attributes on login and register fields", () => {
    renderAuthPage();

    expect(screen.getByLabelText("Email address")).toHaveAttribute("autocomplete", "email");
    expect(screen.getByLabelText("Password")).toHaveAttribute("autocomplete", "current-password");

    switchToRegisterMode();

    expect(screen.getByLabelText("Email address")).toHaveAttribute("autocomplete", "email");
    expect(screen.getByLabelText("Display name")).toHaveAttribute("autocomplete", "name");
    expect(screen.getByLabelText("Password")).toHaveAttribute("autocomplete", "new-password");
  });

  test.each([
    "//evil.com",
    "//evil.com/phish",
    "https://evil.com",
    "http://evil.com/login",
    "/\\evil.com",
    "/\t/evil.com",
    "/login",
    "/login?next=1",
    "javascript:alert(1)"
  ])("sanitizes unsafe nextPath %s to /dashboard after sign-in", async (maliciousPath) => {
    fetch.mockResolvedValueOnce(
      jsonResponse({
        data: {
          csrf_token: "csrf-safe-1",
          user: {
            id: 11,
            email: "safe@example.com",
            display_name: "Safe User",
            has_password: true,
            google_linked: false,
            is_active: true
          },
          pending_project_invitations: []
        }
      })
    );

    function LocationEcho() {
      const location = useLocation();
      return <output data-testid="current-path">{location.pathname + location.search + location.hash}</output>;
    }

    render(
      <AuthProvider>
        <MemoryRouter initialEntries={[{ pathname: "/login", state: { from: maliciousPath } }]}>
          <Routes>
            <Route path="/login" element={<AuthPage />} />
            <Route path="*" element={<LocationEcho />} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    );

    fireEvent.change(screen.getByLabelText("Email address"), {
      target: { value: "safe@example.com" }
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "redline123" }
    });
    fireEvent.click(screen.getByRole("button", { name: /^sign in$/i }));

    expect(await screen.findByTestId("current-path")).toHaveTextContent("/dashboard");
  });

  test("preserves safe internal nextPath with query and hash after sign-in", async () => {
    fetch.mockResolvedValueOnce(
      jsonResponse({
        data: {
          csrf_token: "csrf-safe-2",
          user: {
            id: 12,
            email: "safe2@example.com",
            display_name: "Safe User 2",
            has_password: true,
            google_linked: false,
            is_active: true
          },
          pending_project_invitations: []
        }
      })
    );

    function LocationEcho() {
      const location = useLocation();
      return <output data-testid="current-path">{location.pathname + location.search + location.hash}</output>;
    }

    render(
      <AuthProvider>
        <MemoryRouter initialEntries={[{ pathname: "/login", state: { from: "/projects/abc?tab=team#top" } }]}>
          <Routes>
            <Route path="/login" element={<AuthPage />} />
            <Route path="*" element={<LocationEcho />} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    );

    fireEvent.change(screen.getByLabelText("Email address"), {
      target: { value: "safe2@example.com" }
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "redline123" }
    });
    fireEvent.click(screen.getByRole("button", { name: /^sign in$/i }));

    expect(await screen.findByTestId("current-path")).toHaveTextContent("/projects/abc?tab=team#top");
  });

  test("switches between Sign in and Create account using the top segmented tabs and keyboard arrows", () => {
    renderAuthPage();

    const signInTab = screen.getByRole("tab", { name: /^sign in$/i });
    const createAccountTab = screen.getByRole("tab", { name: /^create account$/i });

    expect(signInTab).toHaveAttribute("aria-selected", "true");
    expect(createAccountTab).toHaveAttribute("aria-selected", "false");
    expect(screen.queryByLabelText("Display name")).not.toBeInTheDocument();

    fireEvent.click(createAccountTab);
    expect(createAccountTab).toHaveAttribute("aria-selected", "true");
    expect(signInTab).toHaveAttribute("aria-selected", "false");
    expect(screen.getByLabelText("Display name")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /create your account/i })).toBeInTheDocument();

    fireEvent.keyDown(createAccountTab, { key: "ArrowLeft" });
    expect(signInTab).toHaveAttribute("aria-selected", "true");
    expect(screen.queryByLabelText("Display name")).not.toBeInTheDocument();
  });

  test("places Google sign-in above the email/password form when configured", async () => {
    vi.stubEnv("VITE_GOOGLE_CLIENT_ID", "google-client-id");
    const mockGoogle = createMockGoogleIdentity();
    window.google = mockGoogle.api;

    renderAuthPage();

    const googleButton = await screen.findByRole("button", { name: /continue with google/i });
    const emailInput = screen.getByLabelText("Email address");
    expect(Boolean(googleButton.compareDocumentPosition(emailInput) & Node.DOCUMENT_POSITION_FOLLOWING)).toBe(true);
  });

  test("updates the interactive blackline workspace showcase when switching clauses", () => {
    renderAuthPage();

    const showcase = screen.getByLabelText(/example: compare workspace/i);
    expect(showcase).toHaveTextContent(/twelve \(12\)/i);
    expect(showcase).toHaveTextContent(/six \(6\)/i);
    expect(showcase).toHaveTextContent(/risk: high/i);

    const paymentClauseBtn = screen.getByRole("button", { name: /4\.2.*payment terms/i });
    fireEvent.click(paymentClauseBtn);
    expect(paymentClauseBtn).toHaveAttribute("aria-pressed", "true");
    expect(showcase).toHaveTextContent(/thirty \(30\)/i);
    expect(showcase).toHaveTextContent(/sixty \(60\)/i);
    expect(showcase).toHaveTextContent(/risk: medium/i);

    const dataSecurityBtn = screen.getByRole("button", { name: /5\.4.*data security/i });
    fireEvent.click(dataSecurityBtn);
    expect(dataSecurityBtn).toHaveAttribute("aria-pressed", "true");
    expect(showcase).toHaveTextContent(/14 days/i);
  });

  test("shows live password length status only in register mode and sets email input ergonomics", () => {
    renderAuthPage();

    const emailInput = screen.getByLabelText("Email address");
    expect(emailInput).toHaveAttribute("spellcheck", "false");
    expect(emailInput).toHaveAttribute("autocapitalize", "none");
    expect(emailInput).toHaveAttribute("inputmode", "email");
    expect(screen.queryByText(/at least 8 characters/i)).not.toBeInTheDocument();

    switchToRegisterMode();
    const hint = screen.getByText(/at least 8 characters/i);
    expect(hint.closest("[data-satisfied]")).toHaveAttribute("data-satisfied", "false");

    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "redline123" } });
    expect(hint.closest("[data-satisfied]")).toHaveAttribute("data-satisfied", "true");
  });
});
