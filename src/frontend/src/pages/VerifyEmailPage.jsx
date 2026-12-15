import { useEffect, useState } from "react";
import { CheckCircle2, Loader2, MailWarning } from "lucide-react";
import { Link, useLocation } from "react-router-dom";

import { useAuth } from "../auth/AuthContext";
import { ApiError } from "../lib/api";

const inFlightVerifications = new Map();

function extractVerificationToken(location) {
  if (typeof location.hash === "string" && location.hash.startsWith("#")) {
    const hashToken = new URLSearchParams(location.hash.slice(1)).get("token");
    if (hashToken && hashToken.trim()) {
      return hashToken.trim();
    }
  }
  const queryToken = new URLSearchParams(location.search || "").get("token");
  if (queryToken && queryToken.trim()) {
    return queryToken.trim();
  }
  return null;
}

export function VerifyEmailPage() {
  const location = useLocation();
  const { isAuthenticated, verifyEmail } = useAuth();
  const [token] = useState(() => extractVerificationToken(location));
  const [status, setStatus] = useState(() => (token ? "verifying" : "error"));
  const [message, setMessage] = useState(() =>
    token ? "" : "This verification link is missing its token. Check your email or request a new link."
  );

  useEffect(() => {
    if (!token) {
      return undefined;
    }

    let cancelled = false;
    let verificationPromise = inFlightVerifications.get(token);
    if (!verificationPromise) {
      verificationPromise = verifyEmail(token).finally(() => {
        inFlightVerifications.delete(token);
      });
      inFlightVerifications.set(token, verificationPromise);
    }

    verificationPromise
      .then(() => {
        if (!cancelled) {
          setStatus("verified");
          setMessage("Your email address has been verified.");
        }
      })
      .catch((error) => {
        if (!cancelled) {
          setStatus("error");
          const baseMessage =
            error instanceof ApiError && error.message
              ? error.message
              : "This verification link is invalid or has expired.";
          setMessage(
            `${baseMessage} Sign in and open Account settings to request a fresh verification link.`
          );
        }
      });

    return () => {
      cancelled = true;
    };
  }, [token, verifyEmail]);

  return (
    <main className="min-h-screen flex items-center justify-center bg-[#F8F8F8] px-6 py-12">
      <section
        aria-labelledby="verify-email-heading"
        className="max-w-md w-full rounded-2xl border border-[#E6E6E6] bg-white p-8 text-center"
      >
        <div
          className="w-12 h-12 mx-auto mb-4 flex items-center justify-center rounded-xl bg-[#EEEEEE] text-[#0A0A0A]"
          aria-hidden="true"
        >
          {status === "verifying" && <Loader2 size={22} className="animate-spin" />}
          {status === "verified" && <CheckCircle2 size={22} className="text-[#2E7D32]" />}
          {status === "error" && <MailWarning size={22} className="text-[#C4242A]" />}
        </div>

        <h1 id="verify-email-heading" className="text-[22px] font-semibold text-[#0A0A0A] mb-2">
          {status === "verifying"
            ? "Verifying your email..."
            : status === "verified"
              ? "Email verified"
              : "Verification failed"}
        </h1>

        <p
          role={status === "error" ? "alert" : "status"}
          className="text-[14px] text-[#6B6B6B] leading-relaxed mb-6"
        >
          {status === "verifying"
            ? "Please wait while we confirm your email address."
            : message}
        </p>

        <Link
          to={isAuthenticated ? "/account" : "/login"}
          className="inline-flex items-center justify-center rounded-lg bg-[#0A0A0A] hover:bg-[#262626] text-white font-medium text-[14px] px-5 py-2.5 no-underline transition-colors"
        >
          {isAuthenticated ? "Back to account" : "Go to sign in"}
        </Link>
      </section>
    </main>
  );
}
