import { startTransition, useCallback, useEffect, useRef, useState } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { Eye, EyeOff } from "lucide-react";

import { useAuth } from "../auth/AuthContext";
import BrandMark from "../components/BrandMark";

const LOGIN_MODE = "login";
const REGISTER_MODE = "register";
const MIN_PASSWORD_LENGTH = 8;
const GOOGLE_IDENTITY_SCRIPT_SRC = "https://accounts.google.com/gsi/client";

let googleIdentityScriptPromise = null;

function validateAuthForm(mode, form) {
  const email = form.email.trim();
  const displayName = form.displayName.trim();

  if (!email) {
    return "Email is required.";
  }

  if (mode === REGISTER_MODE && !displayName) {
    return "Display name is required.";
  }

  if (!form.password) {
    return "Password is required.";
  }

  if (form.password.length < MIN_PASSWORD_LENGTH) {
    return `Password must be at least ${MIN_PASSWORD_LENGTH} characters.`;
  }

  return "";
}

/* Fields: 48px, 16px text, a hairline that turns to ink on focus. */
const FIELD_CLASS =
  "h-12 w-full rounded-md border border-[#D4D4D4] bg-white px-3.5 text-[16px] text-[#0A0A0A] placeholder-[#8A8A8A] outline-none transition-colors focus:border-[#0A0A0A] focus:ring-2 focus:ring-[#0A0A0A]/10";
const LABEL_CLASS = "text-[14px] font-medium text-[#0A0A0A]";

function getGoogleClientId() {
  return import.meta.env.VITE_GOOGLE_CLIENT_ID?.trim() ?? "";
}

export function sanitizeNextPath(rawPath) {
  if (typeof rawPath !== "string") {
    return "/dashboard";
  }
  const trimmed = rawPath.trim();
  if (
    // eslint-disable-next-line no-control-regex
    /[\u0000-\u001f\u007f]/.test(trimmed) ||
    !trimmed.startsWith("/") ||
    trimmed.startsWith("//") ||
    trimmed.startsWith("/\\") ||
    /^\/login(?:[/?#]|$)/i.test(trimmed)
  ) {
    return "/dashboard";
  }
  return trimmed;
}

function loadGoogleIdentityScript() {
  if (window.google?.accounts?.id) {
    return Promise.resolve();
  }

  if (googleIdentityScriptPromise) {
    return googleIdentityScriptPromise;
  }

  googleIdentityScriptPromise = new Promise((resolve, reject) => {
    const existingScript = document.querySelector(`script[src="${GOOGLE_IDENTITY_SCRIPT_SRC}"]`);
    if (existingScript) {
      existingScript.addEventListener("load", () => resolve(), { once: true });
      existingScript.addEventListener("error", () => reject(new Error("Google sign-in failed to load.")), { once: true });
      return;
    }

    const script = document.createElement("script");
    script.src = GOOGLE_IDENTITY_SCRIPT_SRC;
    script.async = true;
    script.defer = true;
    script.onload = () => resolve();
    script.onerror = () => reject(new Error("Google sign-in failed to load."));
    document.head.appendChild(script);
  });

  return googleIdentityScriptPromise;
}

function GoogleSignInButton({ disabled = false, onCredential, onError }) {
  const clientId = getGoogleClientId();
  const initializedRef = useRef(false);
  const [isReady, setIsReady] = useState(false);

  useEffect(() => {
    if (!clientId) return undefined;

    let isCancelled = false;

    async function initGoogle() {
      try {
        await loadGoogleIdentityScript();
        if (isCancelled) return;

        const googleIdentity = window.google?.accounts?.id;
        if (!googleIdentity) {
          throw new Error("Google sign-in is not available.");
        }

        if (!initializedRef.current) {
          googleIdentity.initialize({
            client_id: clientId,
            callback: (response) => {
              if (response?.credential) {
                onCredential(response.credential);
                return;
              }
              onError("Google did not return a credential.");
            },
          });
          initializedRef.current = true;
        }

        if (!isCancelled) setIsReady(true);
      } catch (error) {
        if (!isCancelled) {
          onError(error.message || "Google sign-in failed to load.");
        }
      }
    }

    initGoogle();
    return () => { isCancelled = true; };
  }, [clientId, onCredential, onError]);

  if (!clientId) return null;

  function handleClick() {
    if (!isReady || disabled) return;
    const googleIdentity = window.google?.accounts?.id;
    if (googleIdentity) {
      googleIdentity.prompt((notification) => {
        if (notification.isNotDisplayed() || notification.isSkippedMoment()) {
          onError("Google sign-in popup was blocked. Please allow popups or try again.");
        }
      });
    }
  }

  return (
    <button
      type="button"
      disabled={disabled || !isReady}
      onClick={handleClick}
      className="h-12 w-full flex items-center justify-center gap-2.5 rounded-md border border-[#D4D4D4] bg-white text-[15px] font-medium text-[#0A0A0A] cursor-pointer transition-colors hover:bg-[#F6F6F6] hover:border-[#BDBDBD] disabled:opacity-50 disabled:cursor-not-allowed"
    >
      <svg height="18" viewBox="0 0 18 18" width="18" xmlns="http://www.w3.org/2000/svg">
        <path d="M17.64 9.2c0-.637-.057-1.251-.164-1.84H9v3.481h4.844c-.209 1.125-.843 2.078-1.796 2.717v2.258h2.908c1.702-1.567 2.684-3.874 2.684-6.615z" fill="#4285F4" />
        <path d="M9 18c2.43 0 4.467-.806 5.956-2.18l-2.908-2.259c-.806.54-1.837.86-3.048.86-2.344 0-4.328-1.584-5.036-3.711H.957v2.332A8.997 8.997 0 009 18z" fill="#34A853" />
        <path d="M3.964 10.71A5.41 5.41 0 013.682 9c0-.593.102-1.17.282-1.71V4.958H.957A8.996 8.996 0 000 9c0 1.452.348 2.827.957 4.042l3.007-2.332z" fill="#FBBC05" />
        <path d="M9 3.58c1.321 0 2.508.454 3.44 1.345l2.582-2.58C13.463.891 11.426 0 9 0A8.997 8.997 0 00.957 4.958L3.964 7.29C4.672 5.163 6.656 3.58 9 3.58z" fill="#EA4335" />
      </svg>
      Continue with Google
    </button>
  );
}

/* The side panel: the product's own subject, the clause the landing page follows, marked. */
function ExamplePanel() {
  return (
    <aside
      aria-label="Example: clause 7.2 marked between two drafts"
      className="hidden lg:flex items-center justify-center border-l border-[#E6E6E6] bg-[#F6F6F6] px-12 py-16"
    >
      <figure className="m-0 w-full max-w-[520px]">
        <p className="mb-3 flex items-center justify-between text-[13px] text-[#6B6B6B]">
          <span>Master Services Agreement · v1.0 → v2.0</span>
          <span className="rounded-full px-2 py-0.5 shadow-[inset_0_0_0_1px_rgba(10,10,10,0.12)]">Example</span>
        </p>
        <div className="rounded-lg border border-[#E6E6E6] bg-white p-7">
          <p className="mb-3 text-[16px] font-medium">7.2 Limitation of liability</p>
          <p className="text-[18px] leading-[1.7] text-[#0A0A0A]">
            Each party’s total liability under this Agreement is limited to the fees paid in the{" "}
            <del className="rounded-sm bg-[#FFEDEA] px-px text-[#C4242A] line-through decoration-[1.5px]">twelve (12)</del>{" "}
            <ins className="rounded-sm bg-[#EAF1FB] px-px text-[#1D5FBF] underline decoration-[1.5px] underline-offset-4">six (6)</ins>{" "}
            months before the claim.
          </p>
        </div>
        <figcaption className="mt-8 text-[22px] font-medium leading-snug tracking-[-0.01em] text-[#0A0A0A]">
          Every clause change between two drafts, with each decision left to a reviewer.
        </figcaption>
      </figure>
    </aside>
  );
}

/* Auth Page */
export function AuthPage() {
  const { isAuthenticated, isAuthReady, login, loginWithGoogle, register } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [mode, setMode] = useState(() =>
    new URLSearchParams(location.search).get("mode") === REGISTER_MODE ? REGISTER_MODE : LOGIN_MODE
  );
  const [form, setForm] = useState({
    email: "",
    displayName: "",
    password: ""
  });
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState("");
  const nextPath = sanitizeNextPath(location.state?.from);
  const isVerifyEmailRedirect = /^\/verify-email(?:[#]|$)/i.test(nextPath);
  const hasGoogleAuth = Boolean(getGoogleClientId());

  const handleGoogleCredential = useCallback(async (credential) => {
    setError("");
    setIsSubmitting(true);

    try {
      await loginWithGoogle(credential);
      startTransition(() => {
        navigate(nextPath, { replace: true });
      });
    } catch (submissionError) {
      setError(submissionError.message);
    } finally {
      setIsSubmitting(false);
    }
  }, [loginWithGoogle, navigate, nextPath]);

  const handleGoogleError = useCallback((message) => {
    setError(message);
  }, []);

  if (!isAuthReady) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-white" role="status">
        <div className="flex flex-col items-center gap-3">
          <BrandMark size={40} />
          <p className="text-[14px] text-[#6B6B6B]">Checking your session…</p>
        </div>
      </div>
    );
  }

  if (isAuthenticated) {
    return <Navigate replace to={nextPath} />;
  }

  const isRegisterMode = mode === REGISTER_MODE;

  function updateField(fieldName, value) {
    setForm((currentForm) => ({
      ...currentForm,
      [fieldName]: value
    }));
  }

  function switchMode(newMode) {
    setError("");
    setMode(newMode);
  }

  async function handleSubmit(event) {
    event.preventDefault();
    const validationError = validateAuthForm(mode, form);
    if (validationError) {
      setError(validationError);
      return;
    }

    setError("");
    setIsSubmitting(true);

    try {
      if (isRegisterMode) {
        await register({
          email: form.email.trim(),
          display_name: form.displayName.trim(),
          password: form.password
        });
      } else {
        await login({
          email: form.email.trim(),
          password: form.password
        });
      }

      startTransition(() => {
        navigate(nextPath, { replace: true });
      });
    } catch (submissionError) {
      setError(submissionError.message);
    } finally {
      setIsSubmitting(false);
    }
  }

  const titles = {
    [LOGIN_MODE]: { heading: "Sign in to Redline", sub: "Open your projects, compare runs and reviews." },
    [REGISTER_MODE]: { heading: "Create your account", sub: "An account holds your projects, drafts and reviews." },
  };

  return (
    <div className="min-h-screen grid bg-white text-[#0A0A0A] lg:grid-cols-2" style={{ fontFamily: "var(--font-app)" }}>
      <div className="flex min-h-screen flex-col px-6 py-6 sm:px-10">
        <a className="inline-flex w-fit items-center gap-2.5 text-[17px] font-medium text-[#0A0A0A] no-underline" href="/">
          <BrandMark size={28} />
          Redline
        </a>

        <main className="flex flex-1 items-center justify-center py-12">
          <div className="w-full max-w-[380px]">
            <h1 className="text-[28px] font-semibold leading-tight tracking-[-0.01em]">{titles[mode].heading}</h1>
            <p className="mt-2 text-[15px] leading-relaxed text-[#4A4A4A]">{titles[mode].sub}</p>

            {isVerifyEmailRedirect && (
              <p
                role="status"
                className="mt-4 rounded-md border border-[#E6E6E6] bg-[#F8F8F8] px-3.5 py-2.5 text-[14px] leading-relaxed text-[#0A0A0A]"
              >
                Sign in to the account you registered to confirm this email address.
              </p>
            )}

            <form onSubmit={handleSubmit} className="mt-8 flex flex-col gap-5" noValidate>
              <div className="flex flex-col gap-2">
                <label className={LABEL_CLASS} htmlFor="auth-email">Email address</label>
                <input
                  autoComplete="email"
                  className={FIELD_CLASS}
                  id="auth-email"
                  name="email"
                  onChange={(event) => updateField("email", event.target.value)}
                  placeholder="name@company.com"
                  required
                  type="email"
                  value={form.email}
                />
              </div>

              {isRegisterMode && (
                <div className="flex flex-col gap-2">
                  <label className={LABEL_CLASS} htmlFor="auth-display-name">Display name</label>
                  <input
                    autoComplete="name"
                    className={FIELD_CLASS}
                    id="auth-display-name"
                    name="displayName"
                    onChange={(event) => updateField("displayName", event.target.value)}
                    required
                    type="text"
                    value={form.displayName}
                  />
                </div>
              )}

              <div className="flex flex-col gap-2">
                <label className={LABEL_CLASS} htmlFor="auth-password">Password</label>
                <div className="relative">
                  <input
                    aria-describedby="auth-password-hint"
                    autoComplete={isRegisterMode ? "new-password" : "current-password"}
                    className={`${FIELD_CLASS} pr-12`}
                    id="auth-password"
                    minLength={MIN_PASSWORD_LENGTH}
                    name="password"
                    onChange={(event) => updateField("password", event.target.value)}
                    required
                    type={showPassword ? "text" : "password"}
                    value={form.password}
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword(!showPassword)}
                    className="absolute right-1 top-1/2 grid h-10 w-10 -translate-y-1/2 place-items-center rounded-md border-none bg-transparent p-0 text-[#6B6B6B] cursor-pointer transition-colors hover:text-[#0A0A0A]"
                    aria-label={showPassword ? "Hide password" : "Show password"}
                  >
                    {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
                  </button>
                </div>
                <p className="text-[13px] text-[#6B6B6B]" id="auth-password-hint">At least {MIN_PASSWORD_LENGTH} characters.</p>
              </div>

              {error && (
                <p className="flex items-start gap-2 text-[14px] leading-snug text-[#C4242A]" role="alert">
                  <span className="mt-[7px] h-1.5 w-1.5 shrink-0 rounded-full bg-[#C4242A]" aria-hidden="true" />
                  <span>{error}</span>
                </p>
              )}

              <button
                className="h-12 w-full rounded-md border-none bg-[#141414] text-[15px] font-medium text-white cursor-pointer transition-colors hover:bg-[#2E2E2E] disabled:cursor-not-allowed disabled:bg-[#D4D4D4] disabled:text-[#6B6B6B]"
                disabled={isSubmitting}
                type="submit"
              >
                {isSubmitting
                  ? (isRegisterMode ? "Creating account…" : "Signing in…")
                  : (isRegisterMode ? "Create account" : "Sign in")}
              </button>
            </form>

            {hasGoogleAuth && (
              <>
                <div className="my-6 flex items-center gap-3">
                  <div className="h-px flex-1 bg-[#E6E6E6]" />
                  <span className="text-[13px] text-[#6B6B6B]">or</span>
                  <div className="h-px flex-1 bg-[#E6E6E6]" />
                </div>
                <GoogleSignInButton
                  disabled={isSubmitting}
                  onCredential={handleGoogleCredential}
                  onError={handleGoogleError}
                />
              </>
            )}

            <p className="mt-8 text-[14px] text-[#4A4A4A]">
              {isRegisterMode ? (
                <button
                  className="border-none bg-transparent p-0 text-[14px] text-[#4A4A4A] cursor-pointer"
                  onClick={() => switchMode(LOGIN_MODE)}
                  type="button"
                >
                  Already have an account? <span className="font-medium text-[#0A0A0A] underline underline-offset-4">Sign in</span>
                </button>
              ) : (
                <button
                  className="border-none bg-transparent p-0 text-[14px] text-[#4A4A4A] cursor-pointer"
                  onClick={() => switchMode(REGISTER_MODE)}
                  type="button"
                >
                  No account? <span className="font-medium text-[#0A0A0A] underline underline-offset-4">Create one</span>
                </button>
              )}
            </p>
          </div>
        </main>

        <p className="text-[13px] text-[#6B6B6B]">© 2026 Redline</p>
      </div>

      <ExamplePanel />
    </div>
  );
}
