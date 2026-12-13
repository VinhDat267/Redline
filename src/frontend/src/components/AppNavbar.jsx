import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import {
  FolderOpen, FileText, ScanSearch, GitCompare, ClipboardCheck,
  MessageSquare, BarChart3, LogOut, Settings, X, ChevronDown, Bell, Check,
  History, ShieldCheck, UserCheck, Play, Pencil, ClipboardList, Trash2,
} from "lucide-react";
import { encodeId } from "../lib/idCodec";
import { useAuth } from "../auth/AuthContext";
import { useActiveProject } from "../context/ActiveProjectContext";
import { useProjectEvents } from "../hooks/useProjectEvents";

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
        className="flex items-center gap-2 pl-1 pr-2.5 py-1 border cursor-pointer"
        style={{
          borderRadius: "999px",
          border: isOpen ? "1px solid #F0B90B" : "1px solid #E6E8EA",
          background: isOpen ? "#FFF8E6" : "#FFFFFF",
          transition: "all 200ms ease",
        }}
        onClick={() => setIsOpen((prev) => !prev)}
        onMouseEnter={(e) => {
          if (!isOpen) {
            e.currentTarget.style.borderColor = "#F0B90B";
            e.currentTarget.style.background = "#FFF8E6";
          }
        }}
        onMouseLeave={(e) => {
          if (!isOpen) {
            e.currentTarget.style.borderColor = "#E6E8EA";
            e.currentTarget.style.background = "#FFFFFF";
          }
        }}
      >
        {avatarUrl ? (
          <img
            src={avatarUrl}
            alt={displayName}
            className="w-7 h-7 min-w-[1.75rem] shrink-0 object-cover"
            style={{ borderRadius: "50%" }}
          />
        ) : (
          <div
            className="w-7 h-7 min-w-[1.75rem] shrink-0 bg-[#F0B90B] flex items-center justify-center text-[#1E2026] font-bold text-xs"
            style={{ borderRadius: "50%" }}
          >
            {initial}
          </div>
        )}
        <span className="text-[13px] font-semibold text-[#1E2026] hidden sm:block max-w-[100px] truncate">
          {displayName}
        </span>
        <ChevronDown
          size={14}
          className="text-[#848E9C] shrink-0 hidden sm:block"
          style={{
            transition: "transform 200ms ease",
            transform: isOpen ? "rotate(180deg)" : "rotate(0deg)",
          }}
        />
      </button>

      {/* Dropdown panel */}
      {isOpen && (
        <div
          className="absolute right-0 mt-2 w-[240px] bg-white border border-[#E6E8EA] overflow-hidden"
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
                <div
                  className="w-10 h-10 min-w-[2.5rem] shrink-0 bg-[#F0B90B] flex items-center justify-center text-[#1E2026] font-bold text-sm"
                  style={{ borderRadius: "50%" }}
                >
                  {initial}
                </div>
              )}
              <div className="min-w-0">
                <p className="text-[14px] font-semibold text-[#1E2026] truncate m-0 leading-snug">
                  {displayName}
                </p>
                {email && (
                  <p className="text-[12px] text-[#848E9C] truncate m-0 mt-0.5 leading-snug">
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
                e.currentTarget.style.background = "#F5F5F5";
              }}
              onMouseLeave={(e) => {
                e.currentTarget.style.background = "transparent";
              }}
              onClick={() => {
                close();
                navigate("/account");
              }}
            >
              <Settings size={16} className="text-[#848E9C] shrink-0" />
              <span className="text-[13px] font-medium text-[#1E2026]">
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
              <LogOut size={16} className="text-[#F6465D] shrink-0" />
              <span className="text-[13px] font-medium text-[#F6465D]">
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
        color: "#F6465D"
      };
    case "project_invite":
      return {
        icon: (notif.project_name || "P")[0]?.toUpperCase() || "I",
        bgColor: "rgba(240, 185, 11, 0.12)",
        color: "#B07D00"
      };
    case "document_uploaded":
      return {
        icon: <FolderOpen size={13} />,
        bgColor: "rgba(52, 152, 219, 0.12)",
        color: "#2980B9"
      };
    case "version_uploaded":
      return {
        icon: <History size={13} />,
        bgColor: "rgba(155, 89, 182, 0.12)",
        color: "#8E44AD"
      };
    case "compare_started":
      return {
        icon: <Play size={13} />,
        bgColor: "rgba(243, 156, 18, 0.12)",
        color: "#D35400"
      };
    case "compare_completed":
      return {
        icon: <GitCompare size={13} />,
        bgColor: "rgba(46, 204, 113, 0.12)",
        color: "#27AE60"
      };
    case "review_comment":
      return {
        icon: <MessageSquare size={13} />,
        bgColor: "rgba(26, 188, 156, 0.12)",
        color: "#16A085"
      };
    case "change_reviewed":
      return {
        icon: <ShieldCheck size={13} />,
        bgColor: "rgba(241, 196, 15, 0.12)",
        color: "#D68910"
      };
    case "change_assigned":
      return {
        icon: <UserCheck size={13} />,
        bgColor: "rgba(52, 152, 219, 0.12)",
        color: "#2980B9"
      };
    case "change_updated":
      return {
        icon: <Pencil size={13} />,
        bgColor: "rgba(127, 140, 141, 0.12)",
        color: "#7F8C8D"
      };
    case "requirement_created":
      return {
        icon: <ClipboardList size={13} />,
        bgColor: "rgba(46, 204, 113, 0.12)",
        color: "#27AE60"
      };
    case "requirement_updated":
      return {
        icon: <Pencil size={13} />,
        bgColor: "rgba(243, 156, 18, 0.12)",
        color: "#D35400"
      };
    case "requirement_deleted":
      return {
        icon: <Trash2 size={13} />,
        bgColor: "rgba(246, 70, 93, 0.10)",
        color: "#F6465D"
      };
    case "test_case_created":
      return {
        icon: <ClipboardCheck size={13} />,
        bgColor: "rgba(52, 152, 219, 0.12)",
        color: "#2980B9"
      };
    case "test_case_updated":
      return {
        icon: <Pencil size={13} />,
        bgColor: "rgba(127, 140, 141, 0.12)",
        color: "#7F8C8D"
      };
    case "test_case_deleted":
      return {
        icon: <Trash2 size={13} />,
        bgColor: "rgba(246, 70, 93, 0.10)",
        color: "#F6465D"
      };
    default:
      return {
        icon: <Bell size={13} />,
        bgColor: "#F5F5F5",
        color: "#848E9C"
      };
  }
}

/* ─── Notification Bell ─── */
function NotificationBell({ invitations: pendingInvitations, onAccept, onDecline, token, activeProjectId }) {
  const [isOpen, setIsOpen] = useState(false);
  const [processing, setProcessing] = useState(null); // { id, action }
  const [notifications, setNotifications] = useState([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [activeToast, setActiveToast] = useState(null); // { id, message, type }

  const isFirstFetchRef = useRef(true);
  const notifiedIdsRef = useRef(new Set());
  const ref = useRef(null);
  const sseRefreshTimerRef = useRef(null);

  // totalBadge is computed below after unreadNotifs is filtered (see line ~486)

  const close = useCallback(() => setIsOpen(false), []);

  const fetchNotifs = useCallback(async () => {
    if (!token) return;
    try {
      const { listNotifications: listNotifs } = await import("../lib/api");
      const result = await listNotifs(token, { unreadOnly: false });
      // Backend returns {items: [...], unread_count: N} after apiRequest unwrap
      const items = Array.isArray(result?.items) ? result.items : (Array.isArray(result) ? result : []);
      setNotifications(items);
      setUnreadCount(result?.unread_count ?? 0);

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

  // Fetch on token load + setup 10s polling fallback
  useEffect(() => {
    fetchNotifs();
    const timer = setInterval(fetchNotifs, 10000);
    return () => clearInterval(timer);
  }, [fetchNotifs]);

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
      setNotifications(prev => prev.map(n => n.id === notif.id ? { ...n, is_read: true } : n));
      setUnreadCount(prev => Math.max(0, prev - 1));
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
      setNotifications(prev => prev.map(n => n.id === notif.id ? { ...n, is_read: true } : n));
      setUnreadCount(prev => Math.max(0, prev - 1));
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
      setNotifications(prev => prev.map(n => ({ ...n, is_read: true })));
      setUnreadCount(0);
    } catch {
      // silent
    }
  }

  // Only show unread system notifications in bell
  // Filter out invite notifications that already have a matching pending invitation
  // (those are shown via the pendingInvitations list above — avoid duplicates)
  const pendingProjectIds = new Set(pendingInvitations.map(inv => inv.project_id));
  const unreadNotifs = notifications.filter(n => {
    if (n.is_read) return false;
    // Skip invite notifs that duplicated pending invitations
    if (n.notification_type === "project_invite" && pendingProjectIds.has(n.project_id)) return false;
    return true;
  });
  // Total badge = pending invitations + unread system notifications (after dedup-filtering)
  // Using unreadNotifs.length (not raw unreadCount) to avoid counting invite notifications
  // that are already shown in the pending invitations section above.
  const totalBadge = pendingInvitations.length + unreadNotifs.length;
  const hasAny = pendingInvitations.length > 0 || unreadNotifs.length > 0;

  return (
    <div className="relative" ref={ref}>
      <button
        type="button"
        aria-label={`Notifications — ${totalBadge} unread`}
        className="relative flex items-center justify-center w-9 h-9 cursor-pointer"
        style={{
          borderRadius: "50%",
          transition: "all 200ms ease",
          border: isOpen ? "1px solid #F0B90B" : "1px solid #E6E8EA",
          background: isOpen ? "#FFF8E6" : "#FFFFFF",
        }}
        onClick={() => setIsOpen(prev => !prev)}
        onMouseEnter={e => { if (!isOpen) { e.currentTarget.style.borderColor = "#F0B90B"; e.currentTarget.style.background = "#FFF8E6"; } }}
        onMouseLeave={e => { if (!isOpen) { e.currentTarget.style.borderColor = "#E6E8EA"; e.currentTarget.style.background = "#FFFFFF"; } }}
      >
        <Bell size={16} className="text-[#474D57]" />
        {totalBadge > 0 && (
          <span
            className="absolute -top-1 -right-1 flex items-center justify-center text-white text-[9px] font-bold bg-[#F6465D] min-w-[16px] h-4 px-0.5"
            style={{ borderRadius: "50px", lineHeight: 1 }}
          >
            {totalBadge > 9 ? "9+" : totalBadge}
          </span>
        )}
      </button>

      {/* Dropdown */}
      {isOpen && (
        <div
          className="absolute right-0 mt-2 w-[340px] bg-white border border-[#E6E8EA] overflow-hidden"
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
              <Bell size={14} className="text-[#F0B90B]" />
              <span className="text-[13px] font-semibold text-[#1E2026]">Notifications</span>
            </div>
            {unreadNotifs.length > 0 && (
              <button
                type="button"
                onClick={handleMarkAllRead}
                className="text-[11px] font-semibold text-[#848E9C] bg-transparent border-none cursor-pointer hover:text-[#1E2026]"
                style={{ transition: "color 150ms ease" }}
              >
                Mark all read
              </button>
            )}
          </div>

          {/* Content */}
          {!hasAny ? (
            <div className="flex flex-col items-center justify-center py-8 text-center">
              <Bell size={24} className="text-[#C0C6CF] mb-2" />
              <p className="text-[13px] font-medium text-[#848E9C]">You're all caught up!</p>
            </div>
          ) : (
            <ul style={{ listStyle: "none", margin: 0, padding: 0 }} className="max-h-[380px] overflow-y-auto">

              {/* ── Pending Invitations ── */}
              {pendingInvitations.map(inv => (
                <li key={`inv-${inv.id}`} className="px-4 py-3 border-b border-[#F5F5F5] bg-[#FFFDF5]">
                  <div className="flex items-start gap-2.5">
                    <div
                      className="w-8 h-8 flex items-center justify-center text-[12px] font-bold text-[#B07D00] flex-shrink-0 mt-0.5"
                      style={{ borderRadius: "50%", background: "rgba(240,185,11,0.12)" }}
                    >
                      {(inv.project_name || "P")[0]?.toUpperCase()}
                    </div>
                    <div className="flex-1 min-w-0">
                      <p className="text-[12px] font-semibold text-[#1E2026] truncate">
                        You were invited to <span className="text-[#B07D00]">{inv.project_name || `Project #${inv.project_id}`}</span>
                      </p>
                      <p className="text-[11px] text-[#848E9C] mt-0.5">
                        By <span className="font-semibold">{inv.invited_by_display_name || "Someone"}</span>
                        {inv.role ? ` · ${inv.role}` : ""}
                      </p>
                      <div className="flex gap-2 mt-2">
                        <button
                          type="button"
                          disabled={processing?.id === inv.id}
                          onClick={() => handleAccept(inv)}
                          className="flex items-center gap-1 px-2.5 py-1 bg-[#F0B90B] border-none text-[#1E2026] text-[11px] font-bold cursor-pointer disabled:opacity-50"
                          style={{ borderRadius: "6px", transition: "background 150ms ease" }}
                          onMouseEnter={e => { if (processing?.id !== inv.id) e.currentTarget.style.background = "#E0AB0A"; }}
                          onMouseLeave={e => { e.currentTarget.style.background = "#F0B90B"; }}
                        >
                          {processing?.id === inv.id && processing?.action === "accept" ? "…" : <><Check size={11} /> Accept</>}
                        </button>
                        <button
                          type="button"
                          disabled={processing?.id === inv.id}
                          onClick={() => handleDecline(inv)}
                          className="flex items-center gap-1 px-2.5 py-1 bg-white border border-[#E6E8EA] text-[#848E9C] text-[11px] font-semibold cursor-pointer disabled:opacity-50 hover:text-[#F6465D] hover:border-[#F6465D]"
                          style={{ borderRadius: "6px", transition: "all 150ms ease" }}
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
                  <li key={`notif-${notif.id}`} className={`px-4 py-3 border-b border-[#F5F5F5] ${isRemoved ? "bg-[#FFF5F5]" : isInvite ? "bg-[#FFFDF5]" : "bg-white"}`}>
                    <div className="flex items-start gap-2.5">
                      <div
                        className="w-8 h-8 flex items-center justify-center text-[12px] font-bold flex-shrink-0 mt-0.5"
                        style={{
                          borderRadius: "50%",
                          background: visuals.bgColor,
                          color: visuals.color,
                        }}
                      >
                        {visuals.icon}
                      </div>
                      <div className="flex-1 min-w-0">
                        <p className="text-[12px] font-semibold text-[#1E2026]">{notif.title}</p>
                        {notif.body && <p className="text-[11px] text-[#848E9C] mt-0.5">{notif.body}</p>}

                        {/* Invite: show Accept/Decline if pending invitation still exists */}
                        {isInvite && matchedInvitation ? (
                          <div className="flex gap-2 mt-2">
                            <button
                              type="button"
                              disabled={processing?.id === matchedInvitation.id}
                              onClick={() => handleAccept(matchedInvitation)}
                              className="flex items-center gap-1 px-2.5 py-1 bg-[#F0B90B] border-none text-[#1E2026] text-[11px] font-bold cursor-pointer disabled:opacity-50"
                              style={{ borderRadius: "6px", transition: "background 150ms ease" }}
                              onMouseEnter={e => { if (processing?.id !== matchedInvitation.id) e.currentTarget.style.background = "#E0AB0A"; }}
                              onMouseLeave={e => { e.currentTarget.style.background = "#F0B90B"; }}
                            >
                              {processing?.id === matchedInvitation.id && processing?.action === "accept" ? "…" : <><Check size={11} /> Accept</>}
                            </button>
                            <button
                              type="button"
                              disabled={processing?.id === matchedInvitation.id}
                              onClick={() => handleDecline(matchedInvitation)}
                              className="flex items-center gap-1 px-2.5 py-1 bg-white border border-[#E6E8EA] text-[#848E9C] text-[11px] font-semibold cursor-pointer disabled:opacity-50 hover:text-[#F6465D] hover:border-[#F6465D]"
                              style={{ borderRadius: "6px", transition: "all 150ms ease" }}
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
                            className="mt-1.5 text-[11px] font-semibold text-[#848E9C] bg-transparent border-none cursor-pointer hover:text-[#1E2026] disabled:opacity-50"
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
                className="w-7 h-7 flex items-center justify-center text-[12px] font-bold flex-shrink-0 mt-0.5"
                style={{
                  borderRadius: "50%",
                  background: visuals.bgColor,
                  color: visuals.color,
                }}
              >
                {visuals.icon}
              </div>
              <div className="flex-1 min-w-0">
                <p className="text-[12px] font-bold text-[#1E2026] leading-tight">
                  {activeToast.title}
                </p>
                {activeToast.body && (
                  <p className="text-[11px] text-[#848E9C] mt-1.5 leading-normal line-clamp-2">
                    {activeToast.body}
                  </p>
                )}
              </div>
              <button
                type="button"
                onClick={() => setActiveToast(null)}
                className="text-[#848E9C] hover:text-[#1E2026] bg-transparent border-none cursor-pointer p-0 flex-shrink-0 mt-0.5"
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

  /*
   * ── Active-tab resolution ──
   * We check isActiveLink(key) against the current pathname.
   * The "contracts" tab navigates to /projects/:id (ProjectDetailPage),
   * so it must match both /contracts/* and /projects/:id (but NOT /projects/:id/analytics).
   * The "Projects" link in the header highlights only on /dashboard and bare /projects/:id.
   */
  function isAnyProjectScopedTab(p) {
    // Returns true if the path belongs to one of the project-scoped tabs
    // (contracts, parser, compare, review, qa, analytics).
    // Used to prevent the "Projects" header link from highlighting on those routes.
    if (p.includes("/chat")) return true;            // qa
    if (p.includes("/parser")) return true;           // parser
    if (p.includes("/documents")) return true;        // parser (document route)
    if (p.includes("/analytics")) return true;        // analytics
    if (p.startsWith("/contracts")) return true;      // contracts detail/list
    if (p.startsWith("/contract-q-a")) return true;   // qa gateway
    if (p.startsWith("/compare")) return true;        // compare / compare-runs
    if (p.startsWith("/review")) return true;         // review
    return false;
  }

  function isActiveLink(key) {
    const p = location.pathname;

    if (key === "qa")
      return p.startsWith("/contract-q-a") || p.includes("/chat");

    if (key === "review")
      return p.startsWith("/review") || p.includes("/review");

    if (key === "compare")
      return (
        (p.startsWith("/compare") || p.startsWith("/compare-runs")) &&
        !p.includes("/review") &&
        !p.includes("/summary") &&
        !p.includes("/impact")
      ) || p.includes("/impact") || p.includes("/summary");

    if (key === "contracts")
      return (
        // Matches /contracts, /contracts/:id (detail) but NOT /chat or /parser sub-paths.
        // Also matches /projects/:id (ProjectDetailPage) — the Contracts tab navigates there.
        (
          (p.startsWith("/contracts") && !p.includes("/chat") && !p.includes("/parser")) ||
          (p.startsWith("/projects/") && !p.includes("/analytics"))
        )
      );

    if (key === "parser")
      return p.startsWith("/parser") || p.includes("/documents") || p.includes("/parser");

    if (key === "analytics")
      return p.includes("/analytics");

    return false;
  }

  /* If a tab is clicked without an active project, go to Projects dashboard */
  function handleProjectLink(e) {
    if (!activeProject) {
      e.preventDefault();
      navigate("/dashboard");
    }
  }

  const displayName =
    user?.display_name || user?.email?.split("@")[0] || "User";
  const email = user?.email || "";
  const initial = displayName[0]?.toUpperCase() || "U";
  const avatarUrl = user?.avatar_url
    ? `${import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000"}${user.avatar_url}`
    : null;

  /* Projects link is active only on /dashboard (not on any project-scoped tab) */
  // isAnyProjectScopedTab("/dashboard") is always false, so the second condition is redundant.
  const isProjectsLinkActive = location.pathname === "/dashboard";

  return (
    <header
      className="sticky top-0 z-50 bg-white border-b border-[#E6E8EA]"
      style={{ height: "64px" }}
    >
      <div className="max-w-[1200px] mx-auto px-8 h-full flex items-center justify-between">
        {/* Brand + Nav */}
        <div className="flex items-center gap-4">
          <Link
            to="/dashboard"
            className="flex items-center gap-2.5 no-underline shrink-0"
          >
            <div
              className="w-8 h-8 bg-[#F0B90B] flex items-center justify-center text-[#1E2026] font-bold text-sm"
              style={{ borderRadius: "6px" }}
            >
              R
            </div>
            <span className="text-[16px] font-bold text-[#1E2026]">
              Redline
            </span>
          </Link>

          {/* Projects link */}
          <nav className="hidden md:flex items-center gap-0.5 ml-1">
            <Link
              to="/dashboard"
              className="flex items-center gap-1.5 px-3 py-1.5 no-underline text-[13px] font-semibold"
              style={{
                borderRadius: "6px",
                color: isProjectsLinkActive ? "#1E2026" : "#848E9C",
                background: isProjectsLinkActive ? "#F5F5F5" : "transparent",
                transition: "all 200ms ease",
              }}
              onMouseEnter={(e) => {
                if (!isProjectsLinkActive) {
                  e.currentTarget.style.color = "#1E2026";
                  e.currentTarget.style.background = "#F5F5F5";
                }
              }}
              onMouseLeave={(e) => {
                if (!isProjectsLinkActive) {
                  e.currentTarget.style.color = "#848E9C";
                  e.currentTarget.style.background = "transparent";
                }
              }}
            >
              <FolderOpen size={14} />
              Projects
            </Link>

            {/* Separator */}
            <div className="w-px h-4 bg-[#E6E8EA] mx-1" />

            {/* Project-scoped tabs */}
            {PROJECT_LINKS.map((link) => {
              const active = isActiveLink(link.key);
              const enabled = Boolean(activeProject);
              const href = enabled
                ? link.path(activeProject.id)
                : "/dashboard";
              return (
                <Link
                  key={link.key}
                  to={href}
                  onClick={(e) => handleProjectLink(e, link)}
                  title={!enabled ? "Select a project first" : link.label}
                  className="flex items-center gap-1.5 px-3 py-1.5 no-underline text-[13px] font-semibold"
                  style={{
                    borderRadius: "6px",
                    color: active
                      ? "#1E2026"
                      : enabled
                        ? "#848E9C"
                        : "#C0C6CF",
                    background: active ? "#F5F5F5" : "transparent",
                    transition: "all 200ms ease",
                    cursor: enabled ? "pointer" : "default",
                    opacity: enabled ? 1 : 0.6,
                  }}
                  onMouseEnter={(e) => {
                    if (!active && enabled) {
                      e.currentTarget.style.color = "#1E2026";
                      e.currentTarget.style.background = "#F5F5F5";
                    }
                  }}
                  onMouseLeave={(e) => {
                    if (!active && enabled) {
                      e.currentTarget.style.color = "#848E9C";
                      e.currentTarget.style.background = "transparent";
                    }
                  }}
                >
                  <link.icon size={14} />
                  {link.label}
                </Link>
              );
            })}
          </nav>
        </div>

        {/* Right side */}
        <div className="flex items-center gap-3">
          <NotificationBell
            key={user?.id ?? "anon"}
            invitations={pendingProjectInvitations}
            onAccept={acceptPendingProjectInvitation}
            onDecline={declinePendingProjectInvitation}
            token={token}
            activeProjectId={activeProject?.id}
          />

          {/* Active project badge */}
          {activeProject && (
            <div
              className="hidden sm:flex items-center gap-1.5 px-2.5 py-1 border border-[#F0B90B44] bg-[#FFF8E6]"
              style={{ borderRadius: "6px" }}
            >
              <span className="text-[11px] font-bold text-[#848E9C] uppercase tracking-wider">
                Project
              </span>
              <span
                className="text-[12px] font-semibold text-[#1E2026] max-w-[120px] truncate"
                title={activeProject.name}
              >
                {activeProject.name}
              </span>
              <button
                type="button"
                title="Clear active project"
                className="flex items-center justify-center w-4 h-4 bg-transparent border-none text-[#848E9C] cursor-pointer hover:text-[#F6465D] ml-0.5"
                style={{ padding: 0 }}
                onClick={() => {
                  clearActiveProject();
                  navigate("/dashboard");
                }}
              >
                <X size={11} />
              </button>
            </div>
          )}

          {/* Profile dropdown */}
          <ProfileDropdown
            displayName={displayName}
            email={email}
            initial={initial}
            avatarUrl={avatarUrl}
            onLogout={logout}
          />
        </div>
      </div>
    </header>
  );
}
