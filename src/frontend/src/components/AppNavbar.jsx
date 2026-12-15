import { useCallback, useEffect, useRef, useState } from "react";
import { Link, matchPath, useLocation, useNavigate } from "react-router-dom";
import {
  FolderOpen, FileText, ScanSearch, GitCompare, ClipboardCheck,
  MessageSquare, BarChart3, LogOut, Settings, X, ChevronDown, Bell, Check,
  History, ShieldCheck, UserCheck, Play, Pencil, ClipboardList, Trash2, Menu,
} from "lucide-react";
import { encodeId } from "../lib/idCodec";
import { useAuth } from "../auth/AuthContext";
import { useActiveProject } from "../context/ActiveProjectContext";
import { useProjectEvents } from "../hooks/useProjectEvents";
import { useVisibilityInterval } from "../hooks/useVisibilityInterval";
import BrandMark from "./BrandMark";

/* Route patterns mirroring App.jsx for exact active-tab highlighting */
const NAV_ROUTE_PATTERNS = {
  contracts: [
    "/contracts",
    "/contracts/:contractId",
    "/documents/:documentId",
    "/projects/:projectId",
  ],
  parser: [
    "/parser",
    "/contracts/:contractId/parser",
    "/documents/:documentId/parser",
  ],
  compare: [
    "/compare",
    "/compare-runs/:compareRunId",
    "/compare-runs/:compareRunId/impact",
    "/compare-runs/:compareRunId/summary",
  ],
  review: [
    "/review",
    "/compare-runs/:compareRunId/review",
  ],
  qa: [
    "/contract-q-a",
    "/contracts/:contractId/chat",
  ],
  analytics: [
    "/analytics",
    "/projects/:projectId/analytics",
  ],
};

/* Navigation tabs that require an active project */
const PROJECT_LINKS = [
  { key: "contracts", label: "Contracts", icon: FileText, path: (id) => `/projects/${encodeId(id)}` },
  { key: "parser", label: "Parser", icon: ScanSearch, path: () => `/parser` },
  { key: "compare", label: "Compare", icon: GitCompare, path: () => `/compare` },
  { key: "review", label: "Review", icon: ClipboardCheck, path: () => `/review` },
  { key: "qa", label: "Q&A", icon: MessageSquare, path: () => `/contract-q-a` },
  { key: "analytics", label: "Analytics", icon: BarChart3, path: (id) => `/projects/${encodeId(id)}/analytics` },
];

/* ─── Profile Dropdown Menu ─── */
function ProfileDropdown({ displayName, email, initial, avatarUrl, onLogout }) {
  const [isOpen, setIsOpen] = useState(false);
  const dropdownRef = useRef(null);
  const navigate = useNavigate();

  const close = useCallback(() => setIsOpen(false), []);

  useEffect(() => {
    if (!isOpen) return undefined;

    function handleClickOutside(event) {
      if (dropdownRef.current && !dropdownRef.current.contains(event.target)) {
        close();
      }
    }
    function handleEscape(event) {
      if (event.key === "Escape") close();
    }

    document.addEventListener("mousedown", handleClickOutside);
    document.addEventListener("keydown", handleEscape);
    return () => {
      document.removeEventListener("mousedown", handleClickOutside);
      document.removeEventListener("keydown", handleEscape);
    };
  }, [isOpen, close]);

  return (
    <div className="relative" ref={dropdownRef}>
      {/* Trigger button */}
      <button
        type="button"
        aria-label="Open profile menu"
        aria-expanded={isOpen}
        aria-haspopup="true"
        className="app-profile-trigger"
        onClick={() => setIsOpen((prev) => !prev)}
      >
        {avatarUrl ? (
          <img src={avatarUrl} alt={displayName} className="app-avatar" />
        ) : (
          <span className="app-avatar" aria-hidden="true">{initial}</span>
        )}
        <span className="app-profile-name">{displayName}</span>
        <ChevronDown size={14} className="app-profile-chevron" />
      </button>

      {/* Dropdown panel */}
      {isOpen && (
        <div
          className="absolute right-0 mt-2 w-[240px] bg-white border border-[#E6E6E6] overflow-hidden"
          style={{
            borderRadius: "12px",
            boxShadow:
              "0 8px 30px rgba(0,0,0,0.08), 0 2px 8px rgba(0,0,0,0.04)",
            animation: "profileDropdownIn 150ms ease-out",
          }}
        >
          {/* User info header */}
          <div className="px-4 pt-4 pb-3 border-b border-[#F0F0F0]">
            <div className="flex items-center gap-3">
              {avatarUrl ? (
                <img
                  src={avatarUrl}
                  alt={displayName}
                  className="w-10 h-10 min-w-[2.5rem] shrink-0 object-cover"
                  style={{ borderRadius: "50%" }}
                />
              ) : (
                <span className="app-avatar app-avatar-lg" aria-hidden="true">{initial}</span>
              )}
              <div className="min-w-0">
                <p className="text-[14px] font-semibold text-[#0A0A0A] truncate m-0 leading-snug">
                  {displayName}
                </p>
                {email && (
                  <p className="text-[12px] text-[#6B6B6B] truncate m-0 mt-0.5 leading-snug">
                    {email}
                  </p>
                )}
              </div>
            </div>
          </div>

          {/* Menu items */}
          <div className="py-1.5">
            <button
              type="button"
              className="flex items-center gap-3 w-full px-4 py-2.5 text-left bg-transparent border-none cursor-pointer"
              style={{ transition: "background 150ms ease" }}
              onMouseEnter={(e) => {
                e.currentTarget.style.background = "#F8F8F8";
              }}
              onMouseLeave={(e) => {
                e.currentTarget.style.background = "transparent";
              }}
              onClick={() => {
                close();
                navigate("/account");
              }}
            >
              <Settings size={16} className="text-[#6B6B6B] shrink-0" />
              <span className="text-[14px] font-medium text-[#0A0A0A]">
                Account
              </span>
            </button>
          </div>

          {/* Divider + Sign out */}
          <div className="border-t border-[#F0F0F0] py-1.5">
            <button
              type="button"
              className="flex items-center gap-3 w-full px-4 py-2.5 text-left bg-transparent border-none cursor-pointer"
              style={{ transition: "background 150ms ease" }}
              onMouseEnter={(e) => {
                e.currentTarget.style.background = "rgba(246, 70, 93, 0.04)";
              }}
              onMouseLeave={(e) => {
                e.currentTarget.style.background = "transparent";
              }}
              onClick={() => {
                close();
                onLogout();
              }}
            >
              <LogOut size={16} className="text-[#C4242A] shrink-0" />
              <span className="text-[14px] font-medium text-[#C4242A]">
                Sign Out
              </span>
            </button>
          </div>
        </div>
      )}

      {/* Dropdown animation keyframes */}
      <style>{`
        @keyframes profileDropdownIn {
          from { opacity: 0; transform: translateY(-4px) scale(0.97); }
          to   { opacity: 1; transform: translateY(0) scale(1); }
        }
      `}</style>
    </div>
  );
}

function getNotificationVisuals(notif) {
  const type = notif.notification_type;
  switch (type) {
    case "project_removed":
      return {
        icon: <LogOut size={13} />,
        bgColor: "rgba(246, 70, 93, 0.10)",
        color: "#C4242A"
      };
    case "project_invite":
      return {
        icon: (notif.project_name || "P")[0]?.toUpperCase() || "I",
        bgColor: "#EEEEEE",
        color: "#3D3D3D"
      };
    case "document_uploaded":
      return {
        icon: <FolderOpen size={13} />,
        bgColor: "rgba(52, 152, 219, 0.12)",
        color: "#3D3D3D"
      };
    case "version_uploaded":
      return {
        icon: <History size={13} />,
        bgColor: "rgba(155, 89, 182, 0.12)",
        color: "#3D3D3D"
      };
    case "compare_started":
      return {
        icon: <Play size={13} />,
        bgColor: "rgba(243, 156, 18, 0.12)",
        color: "#92400E"
      };
    case "compare_completed":
      return {
        icon: <GitCompare size={13} />,
        bgColor: "rgba(46, 204, 113, 0.12)",
        color: "#2E7D32"
      };
    case "review_comment":
      return {
        icon: <MessageSquare size={13} />,
        bgColor: "rgba(26, 188, 156, 0.12)",
        color: "#2E7D32"
      };
    case "change_reviewed":
      return {
        icon: <ShieldCheck size={13} />,
        bgColor: "rgba(241, 196, 15, 0.12)",
        color: "#3D3D3D"
      };
    case "change_assigned":
      return {
        icon: <UserCheck size={13} />,
        bgColor: "rgba(52, 152, 219, 0.12)",
        color: "#3D3D3D"
      };
    case "change_updated":
      return {
        icon: <Pencil size={13} />,
        bgColor: "rgba(127, 140, 141, 0.12)",
        color: "#6B6B6B"
      };
    case "requirement_created":
      return {
        icon: <ClipboardList size={13} />,
        bgColor: "rgba(46, 204, 113, 0.12)",
        color: "#2E7D32"
      };
    case "requirement_updated":
      return {
        icon: <Pencil size={13} />,
        bgColor: "rgba(243, 156, 18, 0.12)",
        color: "#92400E"
      };
    case "requirement_deleted":
      return {
        icon: <Trash2 size={13} />,
        bgColor: "rgba(246, 70, 93, 0.10)",
        color: "#C4242A"
      };
    case "test_case_created":
      return {
        icon: <ClipboardCheck size={13} />,
        bgColor: "rgba(52, 152, 219, 0.12)",
        color: "#3D3D3D"
      };
    case "test_case_updated":
      return {
        icon: <Pencil size={13} />,
        bgColor: "rgba(127, 140, 141, 0.12)",
        color: "#6B6B6B"
      };
    case "test_case_deleted":
      return {
        icon: <Trash2 size={13} />,
        bgColor: "rgba(246, 70, 93, 0.10)",
        color: "#C4242A"
      };
    default:
      return {
        icon: <Bell size={13} />,
        bgColor: "#6B6B6B",
        color: "#6B6B6B"
      };
  }
}

/* ─── Notification Bell ─── */
function NotificationBell({ invitations: pendingInvitations, onAccept, onDecline, token, activeProjectId }) {
  const [isOpen, setIsOpen] = useState(false);
  const [processing, setProcessing] = useState(null); // { id, action }
  const [notifications, setNotifications] = useState([]);
  const [serverUnreadCount, setServerUnreadCount] = useState(0);
  const [hasMoreNotifications, setHasMoreNotifications] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [activeToast, setActiveToast] = useState(null); // { id, message, type }

  const isFirstFetchRef = useRef(true);
  const notifiedIdsRef = useRef(new Set());
  const extraPageIdsRef = useRef(new Set());
  const ref = useRef(null);
  const sseRefreshTimerRef = useRef(null);

  // totalBadge is computed below after unreadNotifs is filtered (see line ~520)

  const close = useCallback(() => setIsOpen(false), []);

  const fetchNotifs = useCallback(async () => {
    if (!token) return;
    try {
      const { listNotifications: listNotifs } = await import("../lib/api");
      const result = await listNotifs(token, { unreadOnly: true, limit: 50, offset: 0 });
      // Backend returns {items: [...], unread_count: N} after apiRequest unwrap
      const items = Array.isArray(result?.items) ? result.items : (Array.isArray(result) ? result : []);
      if (items.length === 0) {
        extraPageIdsRef.current.clear();
        setNotifications([]);
        setHasMoreNotifications(false);
      } else {
        const page1Ids = new Set(items.map((n) => n.id));
        page1Ids.forEach((id) => extraPageIdsRef.current.delete(id));
        setNotifications((prev) => {
          if (extraPageIdsRef.current.size === 0) {
            return items;
          }
          const preservedOlder = prev.filter(
            (n) => !n.is_read && !page1Ids.has(n.id) && extraPageIdsRef.current.has(n.id)
          );
          return [...items, ...preservedOlder];
        });
        if (extraPageIdsRef.current.size === 0) {
          setHasMoreNotifications(Boolean(result?.meta?.has_more ?? result?.has_more));
        } else if (typeof result?.meta?.total === "number") {
          setHasMoreNotifications(items.length + extraPageIdsRef.current.size < result.meta.total);
        }
      }
      setServerUnreadCount(result?.unread_count ?? 0);

      // System unread notifications (ignoring invites that are already handled in pendingInvitations)
      const systemUnread = items.filter(n => !n.is_read && n.notification_type !== "project_invite");

      if (isFirstFetchRef.current) {
        // Initialize notified IDs on first fetch so we don't spam Toast notifications
        const initialIds = systemUnread.map(n => n.id);
        notifiedIdsRef.current = new Set(initialIds);
        isFirstFetchRef.current = false;
      } else {
        // Look for any incoming unread notifications we haven't popped yet
        const newUnread = systemUnread.filter(n => !notifiedIdsRef.current.has(n.id));
        if (newUnread.length > 0) {
          // Track that we are alerting them now
          newUnread.forEach(n => notifiedIdsRef.current.add(n.id));

          // Alert the latest one
          const latestNotif = newUnread[0];
          setActiveToast({
            id: latestNotif.id,
            title: latestNotif.title,
            body: latestNotif.body,
            notification_type: latestNotif.notification_type
          });
        }
      }
    } catch {
      // silent
    }
  }, [token]);

  const handleLoadMoreNotifications = useCallback(async () => {
    if (!token || loadingMore || !hasMoreNotifications) return;
    setLoadingMore(true);
    try {
      const { listNotifications: listNotifs } = await import("../lib/api");
      const result = await listNotifs(token, {
        unreadOnly: true,
        limit: 50,
        offset: notifications.length,
      });
      const moreItems = Array.isArray(result?.items) ? result.items : [];
      setNotifications((prev) => {
        const seen = new Set(prev.map((n) => n.id));
        const appended = moreItems.filter((n) => !seen.has(n.id));
        appended.forEach((n) => extraPageIdsRef.current.add(n.id));
        return [...prev, ...appended];
      });
      if (typeof result?.unread_count === "number") {
        setServerUnreadCount(result.unread_count);
      }
      setHasMoreNotifications(Boolean(result?.meta?.has_more ?? result?.has_more));
    } catch {
      // silent
    } finally {
      setLoadingMore(false);
    }
  }, [token, loadingMore, hasMoreNotifications, notifications.length]);

  // Fetch on token load + setup 10s polling fallback (pauses while tab is hidden)
  useVisibilityInterval(fetchNotifs, 10000);

  // Clear pending SSE refresh debounce timer on unmount or project/fetch change
  useEffect(() => {
    return () => {
      if (sseRefreshTimerRef.current !== null) {
        clearTimeout(sseRefreshTimerRef.current);
        sseRefreshTimerRef.current = null;
      }
    };
  }, [activeProjectId, fetchNotifs]);

  // Subscribe to real-time events via SSE on the active project to update notifications instantly
  useProjectEvents(activeProjectId ? Number(activeProjectId) : null, () => {
    // Small delay so the DB commit from the backend is visible when we query
    if (sseRefreshTimerRef.current !== null) {
      clearTimeout(sseRefreshTimerRef.current);
    }
    sseRefreshTimerRef.current = setTimeout(() => {
      sseRefreshTimerRef.current = null;
      fetchNotifs();
    }, 500);
  });

  // Auto-dismiss transient toast after 4s
  useEffect(() => {
    if (!activeToast) return undefined;
    const timer = setTimeout(() => {
      setActiveToast(null);
    }, 4000);
    return () => clearTimeout(timer);
  }, [activeToast]);


  useEffect(() => {
    if (!isOpen) return undefined;
    function handleClickOutside(e) {
      if (ref.current && !ref.current.contains(e.target)) close();
    }
    function handleEscape(e) {
      if (e.key === "Escape") close();
    }
    document.addEventListener("mousedown", handleClickOutside);
    document.addEventListener("keydown", handleEscape);
    return () => {
      document.removeEventListener("mousedown", handleClickOutside);
      document.removeEventListener("keydown", handleEscape);
    };
  }, [isOpen, close]);

  // Helper: mark the UserNotification for a given project as read (auto-dismiss after accept/decline)
  async function autoDismissInviteNotif(projectId) {
    const notif = notifications.find(n => n.notification_type === "project_invite" && n.project_id === projectId && !n.is_read);
    if (!notif) return;
    try {
      const { markNotificationRead } = await import("../lib/api");
      await markNotificationRead(token, notif.id);
      extraPageIdsRef.current.delete(notif.id);
      setNotifications(prev => prev.filter(n => n.id !== notif.id));
      setServerUnreadCount(prev => Math.max(0, prev - 1));
    } catch {
      // silent
    }
  }

  async function handleAccept(inv) {
    setProcessing({ id: inv.id, action: "accept" });
    try {
      await onAccept(inv.id);
      await autoDismissInviteNotif(inv.project_id);
    } catch {
      // silent – errors handled upstream (e.g. token expiry triggers logout elsewhere)
    } finally {
      setProcessing(null);
    }
  }

  async function handleDecline(inv) {
    setProcessing({ id: inv.id, action: "decline" });
    try {
      await onDecline(inv.id);
      await autoDismissInviteNotif(inv.project_id);
    } catch {
      // silent
    } finally {
      setProcessing(null);
    }
  }

  async function handleDismissNotif(notif) {
    setProcessing({ id: notif.id, action: "dismiss" });
    try {
      const { markNotificationRead } = await import("../lib/api");
      await markNotificationRead(token, notif.id);
      extraPageIdsRef.current.delete(notif.id);
      setNotifications(prev => prev.filter(n => n.id !== notif.id));
      setServerUnreadCount(prev => Math.max(0, prev - 1));
    } catch {
      // silent
    } finally {
      setProcessing(null);
    }
  }

  async function handleMarkAllRead() {
    try {
      const { markAllNotificationsRead } = await import("../lib/api");
      await markAllNotificationsRead(token);
      extraPageIdsRef.current.clear();
      setNotifications([]);
      setServerUnreadCount(0);
      setHasMoreNotifications(false);
    } catch {
      // silent
    }
  }

  // Only show unread system notifications in bell
  // Filter out invite notifications that already have a matching pending invitation
  // (those are shown via the pendingInvitations list above — avoid duplicates)
  const pendingProjectIds = new Set(pendingInvitations.map(inv => inv.project_id));
  const dedupedInviteNotifCount = notifications.filter(
    n => !n.is_read && n.notification_type === "project_invite" && pendingProjectIds.has(n.project_id)
  ).length;
  const unreadNotifs = notifications.filter(n => {
    if (n.is_read) return false;
    // Skip invite notifs that duplicated pending invitations
    if (n.notification_type === "project_invite" && pendingProjectIds.has(n.project_id)) return false;
    return true;
  });
  // Total badge = pending invitations + unread system notifications (preserving server total when >1 page)
  const totalUnreadSystem = Math.max(
    unreadNotifs.length,
    Math.max(0, serverUnreadCount - dedupedInviteNotifCount)
  );
  const totalBadge = pendingInvitations.length + totalUnreadSystem;
  const hasAny = pendingInvitations.length > 0 || unreadNotifs.length > 0 || hasMoreNotifications;

  return (
    <div className="relative" ref={ref}>
      <button
        type="button"
        aria-label={`Notifications — ${totalBadge} unread`}
        aria-expanded={isOpen}
        className="app-icon-btn relative"
        onClick={() => setIsOpen(prev => !prev)}
      >
        <Bell size={16} />
        {totalBadge > 0 && (
          <span className="app-count-badge">
            {totalBadge > 9 ? "9+" : totalBadge}
          </span>
        )}
      </button>

      {/* Dropdown */}
      {isOpen && (
        <div
          className="absolute right-0 mt-2 w-[340px] bg-white border border-[#E6E6E6] overflow-hidden"
          style={{
            borderRadius: "12px",
            boxShadow: "0 8px 30px rgba(0,0,0,0.10), 0 2px 8px rgba(0,0,0,0.05)",
            animation: "profileDropdownIn 150ms ease-out",
            zIndex: 200,
          }}
        >
          {/* Header */}
          <div className="px-4 py-3 border-b border-[#F0F0F0] flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Bell size={14} className="text-[#0A0A0A]" />
              <span className="text-[14px] font-semibold text-[#0A0A0A]">Notifications</span>
            </div>
            {unreadNotifs.length > 0 && (
              <button
                type="button"
                onClick={handleMarkAllRead}
                className="text-[12px] font-semibold text-[#6B6B6B] bg-transparent border-none cursor-pointer hover:text-[#0A0A0A]"
                style={{ transition: "color 150ms ease" }}
              >
                Mark all read
              </button>
            )}
          </div>

          {/* Content */}
          {!hasAny ? (
            <div className="flex flex-col items-center justify-center py-8 text-center">
              <Bell size={24} className="text-[#6B6B6B] mb-2" />
              <p className="text-[14px] font-medium text-[#6B6B6B]">You're all caught up!</p>
            </div>
          ) : (
            <ul style={{ listStyle: "none", margin: 0, padding: 0 }} className="max-h-[380px] overflow-y-auto">

              {/* ── Pending Invitations ── */}
              {pendingInvitations.map(inv => (
                <li key={`inv-${inv.id}`} className="px-4 py-3 border-b border-[#F0F0F0] bg-[#F8F8F8]">
                  <div className="flex items-start gap-2.5">
                    <div
                      className="w-8 h-8 flex items-center justify-center text-[12px] font-semibold text-[#3D3D3D] flex-shrink-0 mt-0.5"
                      style={{ borderRadius: "50%", background: "#EEEEEE" }}
                    >
                      {(inv.project_name || "P")[0]?.toUpperCase()}
                    </div>
                    <div className="flex-1 min-w-0">
                      <p className="text-[12px] font-semibold text-[#0A0A0A] truncate">
                        You were invited to <span className="text-[#3D3D3D]">{inv.project_name || `Project #${inv.project_id}`}</span>
                      </p>
                      <p className="text-[12px] text-[#6B6B6B] mt-0.5">
                        By <span className="font-semibold">{inv.invited_by_display_name || "Someone"}</span>
                        {inv.role ? ` · ${inv.role}` : ""}
                      </p>
                      <div className="flex gap-2 mt-2">
                        <button
                          type="button"
                          disabled={processing?.id === inv.id}
                          onClick={() => handleAccept(inv)}
                          className="flex items-center gap-1 px-2.5 py-1 bg-[#141414] border-none text-white text-[12px] font-semibold cursor-pointer disabled:opacity-50"
                          style={{ borderRadius: "6px", transition: "background 150ms ease" }}
                          onMouseEnter={e => { if (processing?.id !== inv.id) e.currentTarget.style.background = "#2E2E2E"; }}
                          onMouseLeave={e => { e.currentTarget.style.background = "#141414"; }}
                        >
                          {processing?.id === inv.id && processing?.action === "accept" ? "…" : <><Check size={11} /> Accept</>}
                        </button>
                        <button
                          type="button"
                          disabled={processing?.id === inv.id}
                          onClick={() => handleDecline(inv)}
                          className="flex items-center gap-1 px-2.5 py-1 bg-white border border-[#E6E6E6] text-[#6B6B6B] text-[12px] font-semibold cursor-pointer disabled:opacity-50 hover:text-[#C4242A] hover:border-[#C4242A]"
                          style={{ borderRadius: "6px", transition: "background-color 150ms ease, border-color 150ms ease, color 150ms ease" }}
                        >
                          {processing?.id === inv.id && processing?.action === "decline" ? "…" : <><X size={11} /> Decline</>}
                        </button>
                      </div>
                    </div>
                  </div>
                </li>
              ))}

              {/* ── System Notifications (invite alerts, removed, etc.) ── */}
              {unreadNotifs.map(notif => {
                const isRemoved = notif.notification_type === "project_removed";
                const isInvite = notif.notification_type === "project_invite";

                // For invite notifications: find matching pending invitation by project_id
                const matchedInvitation = isInvite
                  ? pendingInvitations.find(inv => inv.project_id === notif.project_id)
                  : null;

                const visuals = getNotificationVisuals(notif);

                return (
                  <li key={`notif-${notif.id}`} className={`px-4 py-3 border-b border-[#F0F0F0] ${isRemoved ? "bg-[#FFEDEA]" : isInvite ? "bg-[#F8F8F8]" : "bg-white"}`}>
                    <div className="flex items-start gap-2.5">
                      <div
                        className="w-8 h-8 flex items-center justify-center text-[12px] font-semibold flex-shrink-0 mt-0.5"
                        style={{
                          borderRadius: "50%",
                          background: visuals.bgColor,
                          color: visuals.color,
                        }}
                      >
                        {visuals.icon}
                      </div>
                      <div className="flex-1 min-w-0">
                        <p className="text-[12px] font-semibold text-[#0A0A0A]">{notif.title}</p>
                        {notif.body && <p className="text-[12px] text-[#6B6B6B] mt-0.5">{notif.body}</p>}

                        {/* Invite: show Accept/Decline if pending invitation still exists */}
                        {isInvite && matchedInvitation ? (
                          <div className="flex gap-2 mt-2">
                            <button
                              type="button"
                              disabled={processing?.id === matchedInvitation.id}
                              onClick={() => handleAccept(matchedInvitation)}
                              className="flex items-center gap-1 px-2.5 py-1 bg-[#141414] border-none text-white text-[12px] font-semibold cursor-pointer disabled:opacity-50"
                              style={{ borderRadius: "6px", transition: "background 150ms ease" }}
                              onMouseEnter={e => { if (processing?.id !== matchedInvitation.id) e.currentTarget.style.background = "#2E2E2E"; }}
                              onMouseLeave={e => { e.currentTarget.style.background = "#141414"; }}
                            >
                              {processing?.id === matchedInvitation.id && processing?.action === "accept" ? "…" : <><Check size={11} /> Accept</>}
                            </button>
                            <button
                              type="button"
                              disabled={processing?.id === matchedInvitation.id}
                              onClick={() => handleDecline(matchedInvitation)}
                              className="flex items-center gap-1 px-2.5 py-1 bg-white border border-[#E6E6E6] text-[#6B6B6B] text-[12px] font-semibold cursor-pointer disabled:opacity-50 hover:text-[#C4242A] hover:border-[#C4242A]"
                              style={{ borderRadius: "6px", transition: "background-color 150ms ease, border-color 150ms ease, color 150ms ease" }}
                            >
                              {processing?.id === matchedInvitation.id && processing?.action === "decline" ? "…" : <><X size={11} /> Decline</>}
                            </button>
                          </div>
                        ) : (
                          /* All other notifications: Dismiss */
                          <button
                            type="button"
                            disabled={processing?.id === notif.id}
                            onClick={() => handleDismissNotif(notif)}
                            className="mt-1.5 text-[12px] font-semibold text-[#6B6B6B] bg-transparent border-none cursor-pointer hover:text-[#0A0A0A] disabled:opacity-50"
                            style={{ transition: "color 150ms ease" }}
                          >
                            {processing?.id === notif.id ? "…" : "Dismiss"}
                          </button>
                        )}
                      </div>
                    </div>
                  </li>
                );
              })}
              {hasMoreNotifications && (
                <li className="px-4 py-2.5 text-center border-t border-[#F0F0F0]">
                  <button
                    type="button"
                    disabled={loadingMore}
                    onClick={handleLoadMoreNotifications}
                    className="text-[12px] font-semibold text-[#3D3D3D] bg-transparent border-none cursor-pointer hover:text-[#0A0A0A] disabled:opacity-50"
                  >
                    {loadingMore ? "Loading…" : "Load more"}
                  </button>
                </li>
              )}
            </ul>
          )}
        </div>
      )}
      {/* Real-time drop-down Toast under the bell icon */}
      {activeToast && !isOpen && (() => {
        const visuals = getNotificationVisuals(activeToast);
        return (
          <div
            style={{
              position: "absolute",
              right: 0,
              top: "100%",
              marginTop: "8px",
              width: "320px",
              zIndex: 250,
              animation: "profileDropdownIn 200ms ease-out",
            }}
          >
            <div
              className="flex items-start gap-3 bg-white border px-4 py-3.5"
              style={{
                borderRadius: "12px",
                borderColor: visuals.bgColor.replace("0.12", "0.2").replace("0.10", "0.2"),
                boxShadow: "0 8px 30px rgba(0,0,0,0.12), 0 2px 8px rgba(0,0,0,0.06)",
                borderLeft: `4px solid ${visuals.color}`,
              }}
            >
              <div
                className="w-7 h-7 flex items-center justify-center text-[12px] font-semibold flex-shrink-0 mt-0.5"
                style={{
                  borderRadius: "50%",
                  background: visuals.bgColor,
                  color: visuals.color,
                }}
              >
                {visuals.icon}
              </div>
              <div className="flex-1 min-w-0">
                <p className="text-[12px] font-semibold text-[#0A0A0A] leading-tight">
                  {activeToast.title}
                </p>
                {activeToast.body && (
                  <p className="text-[12px] text-[#6B6B6B] mt-1.5 leading-normal line-clamp-2">
                    {activeToast.body}
                  </p>
                )}
              </div>
              <button
                type="button"
                onClick={() => setActiveToast(null)}
                className="text-[#6B6B6B] hover:text-[#0A0A0A] bg-transparent border-none cursor-pointer p-0 flex-shrink-0 mt-0.5"
                style={{ transition: "color 150ms ease" }}
                aria-label="Close alert"
              >
                <X size={14} />
              </button>
            </div>
          </div>
        );
      })()}
    </div>
  );
}

export function AppNavbar() {
  const { user, token, logout, pendingProjectInvitations, acceptPendingProjectInvitation, declinePendingProjectInvitation } = useAuth();
  const { activeProject, clearActiveProject } = useActiveProject();
  const location = useLocation();
  const navigate = useNavigate();
  const [isMenuOpen, setIsMenuOpen] = useState(false);

  /* The menu sheet closes whenever the route changes or Escape is pressed */
  useEffect(() => {
    setIsMenuOpen(false);
  }, [location.pathname]);

  useEffect(() => {
    if (!isMenuOpen) return undefined;
    function handleEscape(event) {
      if (event.key === "Escape") setIsMenuOpen(false);
    }
    document.addEventListener("keydown", handleEscape);
    return () => document.removeEventListener("keydown", handleEscape);
  }, [isMenuOpen]);

  /*
   * ── Active-tab resolution ──
   * Match location.pathname against exact route patterns from App.jsx so
   * Sqids IDs or legacy aliases like /documents/:documentId cannot trigger false positives.
   */
  function isActiveLink(key) {
    const patterns = NAV_ROUTE_PATTERNS[key];
    if (!patterns) return false;
    return patterns.some((pattern) =>
      Boolean(matchPath({ path: pattern, end: true }, location.pathname))
    );
  }

  const displayName =
    user?.display_name || user?.email?.split("@")[0] || "User";
  const email = user?.email || "";
  const initial = displayName[0]?.toUpperCase() || "U";
  const avatarUrl = user?.avatar_url
    ? `${import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000"}${user.avatar_url}`
    : null;

  /* Projects link is active only on /dashboard */
  const isProjectsLinkActive = Boolean(matchPath({ path: "/dashboard", end: true }, location.pathname));

  /* Project-scoped links appear only once a project is chosen */
  const navLinks = [
    { key: "projects", label: "Projects", to: "/dashboard", active: isProjectsLinkActive },
    ...(activeProject
      ? PROJECT_LINKS.map((link) => ({
        key: link.key,
        label: link.label,
        to: link.path(activeProject.id),
        active: isActiveLink(link.key),
      }))
      : []),
  ];

  function renderLinks(className) {
    return navLinks.map((link) => (
      <Link
        key={link.key}
        to={link.to}
        aria-current={link.active ? "page" : undefined}
        className={className}
      >
        {link.label}
      </Link>
    ));
  }

  return (
    <header className="app-topbar">
      <div className="app-topbar-inner">
        <Link to="/dashboard" className="app-brand" aria-label="Redline home">
          <BrandMark size={24} className="app-brand-mark" />
          <span className="app-brand-name">Redline</span>
        </Link>

        {activeProject && (
          <div className="app-scope">
            <span className="app-scope-slash" aria-hidden="true">/</span>
            <Link
              to={`/projects/${encodeId(activeProject.id)}`}
              className="app-scope-name"
              title={activeProject.name}
            >
              {activeProject.name}
            </Link>
            <button
              type="button"
              title="Clear active project"
              aria-label="Clear active project"
              className="app-scope-clear"
              onClick={() => {
                clearActiveProject();
                navigate("/dashboard");
              }}
            >
              <X size={12} />
            </button>
          </div>
        )}

        <nav className="app-nav" aria-label="Main">
          {renderLinks("app-nav-link")}
        </nav>

        <div className="app-topbar-actions">
          <NotificationBell
            key={user?.id ?? "anon"}
            invitations={pendingProjectInvitations}
            onAccept={acceptPendingProjectInvitation}
            onDecline={declinePendingProjectInvitation}
            token={token}
            activeProjectId={activeProject?.id}
          />

          <ProfileDropdown
            displayName={displayName}
            email={email}
            initial={initial}
            avatarUrl={avatarUrl}
            onLogout={logout}
          />

          <button
            type="button"
            className="app-icon-btn app-menu-toggle"
            aria-label={isMenuOpen ? "Close menu" : "Open menu"}
            aria-expanded={isMenuOpen}
            aria-controls="app-menu-sheet"
            onClick={() => setIsMenuOpen((open) => !open)}
          >
            {isMenuOpen ? <X size={18} /> : <Menu size={18} />}
          </button>
        </div>
      </div>

      {isMenuOpen && (
        <div id="app-menu-sheet" className="app-menu-sheet">
          <div className="app-menu-sheet-inner">
            {renderLinks("app-menu-link")}
          </div>
        </div>
      )}
    </header>
  );
}
