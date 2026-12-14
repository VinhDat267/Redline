import { useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { MailCheck } from "lucide-react";

import { useAuth } from "../auth/AuthContext";
import { ApiError } from "../lib/api";
import { decodeId, encodeId } from "../lib/idCodec";
import { readInviteTokenFromHash } from "../lib/inviteLinks";

const NOT_FOUND_MESSAGE =
  "This invitation is no longer valid. It may have been accepted, declined or revoked, the link may have been " +
  "replaced by a newer one, or it was sent to a different email address than the one you are signed in with. " +
  "Ask a project admin for a new invite link.";
const EXPIRED_MESSAGE =
  "This invitation has expired. Ask a project admin to send a new invite link.";

const primaryBtnCls =
  "inline-flex items-center justify-center rounded-md bg-[#F0B90B] hover:bg-[#FFD000] text-[#1E2026] font-medium " +
  "text-[14px] px-5 py-2.5 transition-colors disabled:opacity-60 disabled:cursor-not-allowed border-none cursor-pointer";
const secondaryBtnCls =
  "inline-flex items-center justify-center rounded-md border border-[#E6E8EA] bg-white hover:bg-[#F5F5F5] " +
  "text-[#1E2026] font-medium text-[14px] px-5 py-2.5 transition-colors disabled:opacity-60 disabled:cursor-not-allowed cursor-pointer";

export function InvitationAcceptPage() {
  const { invitationId: encodedInvitationId } = useParams();
  const location = useLocation();
  const navigate = useNavigate();
  const { user, logout, acceptPendingProjectInvitation, declinePendingProjectInvitation } = useAuth();
  const invitationId = decodeId(encodedInvitationId);
  // Read once: the token must survive later hash changes while the user decides.
  const [inviteToken] = useState(() => readInviteTokenFromHash(location.hash));
  const [pendingAction, setPendingAction] = useState(null);
  const [isDeclined, setIsDeclined] = useState(false);
  const [error, setError] = useState("");

  function describeError(requestError) {
    if (requestError instanceof ApiError && requestError.status === 404) {
      return NOT_FOUND_MESSAGE;
    }
    if (requestError instanceof ApiError && requestError.status === 410) {
      return requestError.message || EXPIRED_MESSAGE;
    }
    return requestError instanceof Error && requestError.message
      ? requestError.message
      : "Something went wrong. Please try again.";
  }

  async function handleAccept() {
    setPendingAction("accept");
    setError("");
    try {
      const result = await acceptPendingProjectInvitation(invitationId, inviteToken);
      const projectId = result?.member?.project_id;
      if (!projectId) {
        setError("The invitation was processed but the project could not be opened. Check your dashboard.");
        return;
      }
      navigate(`/projects/${encodeId(projectId)}`, { replace: true });
    } catch (requestError) {
      if (requestError instanceof ApiError && requestError.status === 401) {
        logout();
        return;
      }
      setError(describeError(requestError));
    } finally {
      setPendingAction(null);
    }
  }

  async function handleDecline() {
    setPendingAction("decline");
    setError("");
    try {
      await declinePendingProjectInvitation(invitationId, inviteToken);
      setIsDeclined(true);
    } catch (requestError) {
      if (requestError instanceof ApiError && requestError.status === 401) {
        logout();
        return;
      }
      setError(describeError(requestError));
    } finally {
      setPendingAction(null);
    }
  }

  const isBusy = pendingAction !== null;

  return (
    <main className="flex justify-center px-6 py-16">
      <section
        aria-labelledby="invitation-heading"
        className="max-w-lg w-full rounded-lg border border-[#E6E8EA] bg-white p-8 shadow-sm"
      >
        <div
          className="w-11 h-11 mb-4 flex items-center justify-center bg-[#FFF8E6] text-[#B07D00]"
          style={{ borderRadius: "10px" }}
          aria-hidden="true"
        >
          <MailCheck size={22} />
        </div>
        <h1 id="invitation-heading" className="text-[22px] font-semibold text-[#1E2026] mb-2">
          Project invitation
        </h1>

        {invitationId === null ? (
          <>
            <p role="alert" className="text-[14px] text-[#474D57] leading-relaxed mb-6">
              This invite link is not valid. Check that you copied the whole link, or ask a project admin for a new one.
            </p>
            <Link to="/dashboard" className={secondaryBtnCls}>
              Go to dashboard
            </Link>
          </>
        ) : isDeclined ? (
          <>
            <p role="status" className="text-[14px] text-[#474D57] leading-relaxed mb-6">
              You declined this invitation.
            </p>
            <Link to="/dashboard" className={secondaryBtnCls}>
              Go to dashboard
            </Link>
          </>
        ) : (
          <>
            <p className="text-[14px] text-[#474D57] leading-relaxed mb-2">
              You have been invited to join a Redline project.
            </p>
            <p className="text-[13px] text-[#848E9C] leading-relaxed mb-6">
              Signed in as <span className="font-semibold text-[#1E2026]">{user?.email}</span>. The invitation only
              works for the email address it was sent to.
            </p>
            {!inviteToken && (
              <p className="text-[13px] text-[#848E9C] leading-relaxed mb-4">
                This link has no invite code. It only works if your email address is already verified, for example
                because you signed in with Google.
              </p>
            )}
            {error && (
              <p
                role="alert"
                className="text-[13px] text-[#C62828] bg-[#FDECEC] border border-[#F6465D33] px-3 py-2 mb-4 leading-relaxed"
                style={{ borderRadius: "8px" }}
              >
                {error}
              </p>
            )}
            <div className="flex gap-3">
              <button type="button" className={primaryBtnCls} disabled={isBusy} onClick={handleAccept}>
                {pendingAction === "accept" ? "Joining…" : "Accept invitation"}
              </button>
              <button type="button" className={secondaryBtnCls} disabled={isBusy} onClick={handleDecline}>
                {pendingAction === "decline" ? "Declining…" : "Decline"}
              </button>
            </div>
          </>
        )}
      </section>
    </main>
  );
}
