import { Suspense } from "react";
import { Link, Outlet } from "react-router-dom";
import { ShieldAlert, X } from "lucide-react";
import { useOptionalAuth } from "../auth/AuthContext";
import { AppNavbar } from "./AppNavbar";

/**
 * AppLayout — wraps authenticated pages with the shared Binance-spec navbar.
 * Used by App.jsx as a nested route layout.
 */
export function AppLayout({ suspenseFallback = null }) {
  const auth = useOptionalAuth();

  return (
    <div className="min-h-screen bg-white">
      <AppNavbar />
      {auth?.passwordRemovedNotice && (
        <div
          role="status"
          className="border-b border-[#F0B90B]/40 bg-[#FFF8E6] px-6 py-3"
        >
          <div className="max-w-[1200px] mx-auto flex items-start justify-between gap-4">
            <div className="flex items-start gap-2.5 text-[13px] font-medium text-[#1E2026]">
              <ShieldAlert size={16} className="text-[#B07D00] shrink-0 mt-0.5" aria-hidden="true" />
              <p className="m-0 leading-relaxed">
                For security, the password on this account was removed because its email had not been verified. You can set a new password on the{" "}
                <Link to="/account" className="font-semibold text-[#1E2026] underline hover:text-[#B07D00]">
                  Account page
                </Link>
                .
              </p>
            </div>
            <button
              type="button"
              aria-label="Dismiss security notice"
              onClick={auth.dismissPasswordRemovedNotice}
              className="text-[#848E9C] hover:text-[#1E2026] bg-transparent border-none cursor-pointer p-0.5 shrink-0"
            >
              <X size={16} />
            </button>
          </div>
        </div>
      )}
      {suspenseFallback ? (
        <Suspense fallback={suspenseFallback}>
          <Outlet />
        </Suspense>
      ) : (
        <Outlet />
      )}
    </div>
  );
}
