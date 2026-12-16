import { startTransition, useDeferredValue, useEffect, useState } from "react";
import { KpiStrip } from "../components/KpiStrip";
import { Link, useNavigate } from "react-router-dom";
import {
  Database, FolderHeart, FolderOpen, Pencil, Plus, Trash2,
  Search, SearchX, Clock, FileText, ArrowRight, Sparkles, MoreVertical, X, FolderPlus, UserPlus, Mail
} from "lucide-react";
import { encodeId } from "../lib/idCodec";

import { useAuth } from "../auth/AuthContext";
import { useActiveProject } from "../context/ActiveProjectContext";
import { useModalA11y } from "../hooks/useModalA11y";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { Toast } from "../components/Toast";
// Modal is now inline — no WorkspaceDrawer needed
import { ApiError, createProject, createProjectMember, deleteProject, listProjects, seedDemoWorkspace, updateProject } from "../lib/api";
import { formatDateTime } from "../lib/formatters";

const EMPTY_PROJECT_FORM = {
  name: "",
  description: ""
};

function getTimeAgo(dateStr) {
  if (!dateStr) return "";
  const now = new Date();
  const date = new Date(dateStr);
  const diffMs = now - date;
  const diffMins = Math.floor(diffMs / 60000);
  const diffHrs = Math.floor(diffMs / 3600000);
  const diffDays = Math.floor(diffMs / 86400000);
  if (diffMins < 1) return "Just now";
  if (diffMins < 60) return `${diffMins}m ago`;
  if (diffHrs < 24) return `${diffHrs}h ago`;
  if (diffDays < 7) return `${diffDays}d ago`;
  return formatDateTime(dateStr);
}

function getInitials(name) {
  return name
    .split(/[\s_-]+/)
    .slice(0, 2)
    .map(w => w[0]?.toUpperCase() || "")
    .join("");
}

/* ─── Project Card: filled card, 8px radius, no resting shadow ─── */
function ProjectCard({ project, onEdit, onDelete }) {
  const [showMenu, setShowMenu] = useState(false);

  return (
    <div
      className="group relative bg-white border border-[#E6E6E6] hover:border-[#D4D4D4] hover:bg-[#FCFCFC] overflow-hidden cursor-pointer"
      style={{
        borderRadius: "8px",
        transition: "background-color 150ms ease, border-color 150ms ease",
      }}
    >

      {/* Content */}
      <Link aria-label={project.name} to={`/projects/${encodeId(project.id)}`} className="block p-5 no-underline" style={{ minHeight: "200px" }}>
        {/* Header row */}
        <div className="flex items-start justify-between pr-10 mb-4">
          {/* Project icon — gold only */}
          <div
            className="w-11 h-11 flex items-center justify-center text-[14px] font-semibold flex-shrink-0"
            style={{ borderRadius: "8px", background: "#EEEEEE", color: "#0A0A0A" }}
          >
            {getInitials(project.name)}
          </div>
        </div>

        {/* Project name — 16px/600 per spec Body SemiBold */}
        <h3
          className="text-[16px] font-semibold text-[#0A0A0A] mb-1.5 leading-snug"
          style={{ transition: "color 200ms ease" }}
        >
          {project.name}
        </h3>

        {/* Description — 14px/500 Caption per spec */}
        <p
          className="text-[14px] font-medium text-[#6B6B6B] mb-4"
          style={{ lineHeight: "1.43", display: "-webkit-box", WebkitLineClamp: 2, WebkitBoxOrient: "vertical", overflow: "hidden" }}
        >
          {project.description || "No description provided"}
        </p>

        {/* Bottom metadata */}
        <div className="flex items-center justify-between mt-auto pt-3 border-t border-[#E6E6E6]">
          <div className="flex items-center gap-1.5 text-[12px] font-semibold text-[#6B6B6B]">
            <Clock size={12} />
            <span>{getTimeAgo(project.updated_at)}</span>
          </div>
          <div
            className="flex items-center gap-1 text-[12px] font-semibold text-[#0A0A0A] opacity-0 group-hover:opacity-100"
            style={{ transition: "opacity 200ms ease" }}
          >
            Open <ArrowRight size={12} />
          </div>
        </div>
      </Link>

      {/* Action menu (sibling after Link for valid HTML and natural Tab order) */}
      <div className={`absolute top-6 right-5 ${showMenu ? "z-50" : "z-10"}`}>
        <div className="relative">
          <button
            aria-label={`Project actions for ${project.name}`}
            className="w-8 h-8 flex items-center justify-center bg-transparent border-none text-[#6B6B6B] hover:text-[#0A0A0A] cursor-pointer opacity-30 group-hover:opacity-100 focus:opacity-100"
            style={{ borderRadius: "6px", transition: "background-color 150ms ease, border-color 150ms ease, color 150ms ease" }}
            onClick={() => setShowMenu(!showMenu)}
            type="button"
          >
            <MoreVertical size={16} />
          </button>
          {showMenu && (
            <>
              <div className="fixed inset-0 z-40" onClick={() => setShowMenu(false)} />
              <div
                className="absolute right-0 top-full mt-1 w-36 bg-white border border-[#E6E6E6] z-50 overflow-hidden py-1"
                style={{ borderRadius: "8px", boxShadow: "rgba(32, 32, 37, 0.05) 0px 3px 5px 0px" }}
              >
                <button
                  aria-label={`Edit project ${project.name}`}
                  className="w-full flex items-center gap-2.5 px-3.5 py-2.5 text-[12px] text-[#0A0A0A] font-medium hover:bg-[#F8F8F8] bg-transparent border-none cursor-pointer text-left"
                  style={{ transition: "background 200ms ease" }}
                  onClick={() => { setShowMenu(false); onEdit(project); }}
                  type="button"
                >
                  <Pencil size={13} /> Edit Project
                </button>
                <button
                  aria-label={`Delete project ${project.name}`}
                  className="w-full flex items-center gap-2.5 px-3.5 py-2.5 text-[12px] text-[#C4242A] font-medium hover:bg-[#FFEDEA] bg-transparent border-none cursor-pointer text-left"
                  style={{ transition: "background 200ms ease" }}
                  onClick={() => { setShowMenu(false); onDelete(project); }}
                  type="button"
                >
                  <Trash2 size={13} /> Delete
                </button>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

/* ─── Dashboard Header ─── */
function DashboardHeader({ user, projectCount }) {
  const hours = new Date().getHours();
  const greeting = hours < 12 ? "Good morning" : hours < 18 ? "Good afternoon" : "Good evening";

  return (
    <div className="mb-8">
      <h1 className="text-[22px] sm:text-[24px] font-semibold text-[#0A0A0A] mb-1" style={{ lineHeight: "1.25" }}>
        Projects
      </h1>
      <p className="text-[14px] font-medium text-[#6B6B6B] mt-2" style={{ lineHeight: "1.43" }}>
        {greeting}, {user?.display_name ?? "User"}. You have <span className="font-semibold text-[#0A0A0A]">{projectCount}</span> {projectCount === 1 ? "project" : "projects"} in your workspace.
      </p>
    </div>
  );
}

/* ─── Quick Stats (Binance spec: 12px radius, subtle shadow, #0A0A0A icon only) ─── */
function QuickStats({ projects }) {
  const recent = projects.length > 0
    ? [...projects].sort((a, b) => new Date(b.updated_at) - new Date(a.updated_at))[0]
    : null;

  const totalContracts = projects.reduce((sum, p) => sum + (p.document_count ?? 0), 0);

  return (
    <KpiStrip
      items={[
        { label: "Total projects", value: projects.length },
        { label: "Total contracts", value: totalContracts },
        { label: "Last active", value: recent?.name ?? "No activity", kind: "text" },
      ]}
    />
  );
}

/* ─── Empty State ─── */
function EmptyState({ onCreateProject, onSeedDemo, isSeeding }) {
  return (
    <div
      className="flex flex-col justify-center border-2 border-dashed border-[#E6E6E6] bg-[#F8F8F8] p-16 text-center"
      style={{ borderRadius: "12px", minHeight: "360px", alignItems: "center" }}
    >
      <div
        className="w-20 h-20 flex items-center justify-center mb-6"
        style={{ borderRadius: "12px", background: "#EEEEEE" }}
      >
        <Sparkles size={36} className="text-[#0A0A0A]" />
      </div>
      <h2 className="text-[24px] font-semibold text-[#0A0A0A] mb-2" style={{ lineHeight: "1.00" }}>No projects yet</h2>
      <p className="text-[16px] font-medium text-[#6B6B6B] mb-8" style={{ lineHeight: "1.50", maxWidth: "28rem", width: "100%" }}>
        Start your first project to organize contracts, run comparisons, and generate intelligent reviews.
      </p>
      <div className="flex items-center gap-4">
        {/* Primary Pill CTA — 50px radius per spec */}
        <button
          className="flex items-center gap-2 bg-[#141414] text-white px-8 py-3 font-semibold text-[16px] border-none cursor-pointer hover:bg-[#141414] hover:text-white"
          style={{ borderRadius: "6px", boxShadow: "none", transition: "background-color 150ms ease, border-color 150ms ease, color 150ms ease", }}
          onClick={onCreateProject}
          type="button"
        >
          <Plus size={18} /> Create Project
        </button>
        {/* Secondary Pill CTA — outlined */}
        <button
          className="flex items-center gap-2 bg-white text-[#0A0A0A] px-8 py-3 font-semibold text-[16px] border border-[#0A0A0A] cursor-pointer hover:bg-[#141414] hover:text-white hover:border-[#E6E6E6] disabled:opacity-50 disabled:cursor-not-allowed"
          style={{ borderRadius: "6px", boxShadow: "none", transition: "background-color 150ms ease, border-color 150ms ease, color 150ms ease", }}
          disabled={isSeeding}
          onClick={onSeedDemo}
          type="button"
        >
          <Database size={18} /> {isSeeding ? "Seeding..." : "Seed Demo Data"}
        </button>
      </div>
    </div>
  );
}

export function ProjectListPage() {
  const { logout, token, user, pendingProjectInvitations, acceptPendingProjectInvitation } = useAuth();
  const { activeProject, clearActiveProject } = useActiveProject();
  const navigate = useNavigate();
  const [projects, setProjects] = useState([]);
  const [isLoading, setIsLoading] = useState(true);
  const [isSeeding, setIsSeeding] = useState(false);
  const [showCreateForm, setShowCreateForm] = useState(false);
  const [editingProjectId, setEditingProjectId] = useState(null);
  const [isSavingProject, setIsSavingProject] = useState(false);
  const [isDeletingProject, setIsDeletingProject] = useState(false);
  const [acceptingInvitationId, setAcceptingInvitationId] = useState(null);
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [error, setError] = useState("");
  const [feedback, setFeedback] = useState("");
  const [createForm, setCreateForm] = useState(EMPTY_PROJECT_FORM);
  const [inviteRows, setInviteRows] = useState([]);
  const [searchQuery, setSearchQuery] = useState("");
  const projectModalA11y = useModalA11y({
    open: showCreateForm,
    onClose: resetProjectForm,
    disabled: isSavingProject
  });

  useEffect(() => {
    let isCurrent = true;

    async function loadProjectInventory() {
      setIsLoading(true);
      setError("");

      try {
        const data = await listProjects(token);
        if (isCurrent) {
          setProjects(data);
        }
      } catch (loadError) {
        if (loadError instanceof ApiError && loadError.status === 401) {
          logout();
          return;
        }

        if (isCurrent) {
          setError(loadError.message);
        }
      } finally {
        if (isCurrent) {
          setIsLoading(false);
        }
      }
    }

    void loadProjectInventory();

    return () => {
      isCurrent = false;
    };
  }, [logout, token]);

  async function refreshProjects() {
    setFeedback("");

    try {
      const data = await listProjects(token);
      setProjects(data);
      setError("");
    } catch (refreshError) {
      if (refreshError instanceof ApiError && refreshError.status === 401) {
        logout();
        return;
      }

      setError(refreshError.message);
    }
  }

  function openCreateProjectForm() {
    setShowCreateForm(true);
    setEditingProjectId(null);
    setDeleteTarget(null);
    setCreateForm(EMPTY_PROJECT_FORM);
    setInviteRows([]);
    setError("");
    setFeedback("");
  }

  function beginProjectEdit(project) {
    setShowCreateForm(true);
    setEditingProjectId(project.id);
    setDeleteTarget(null);
    setCreateForm({
      name: project.name,
      description: project.description || ""
    });
    setError("");
    setFeedback("");
  }

  function resetProjectForm() {
    setShowCreateForm(false);
    setEditingProjectId(null);
    setCreateForm(EMPTY_PROJECT_FORM);
    setInviteRows([]);
  }

  async function handleImportDemoData() {
    setIsSeeding(true);
    setError("");
    setFeedback("");

    try {
      await seedDemoWorkspace(token);
      setFeedback("Starter workspace seeded.");
      await refreshProjects();
    } catch (seedError) {
      if (seedError instanceof ApiError && seedError.status === 401) {
        logout();
        return;
      }

      setError(seedError.message);
    } finally {
      setIsSeeding(false);
    }
  }

  async function handleCreateProject(event) {
    event.preventDefault();
    const normalizedName = createForm.name.trim();
    if (!normalizedName) {
      setError("Project name is required.");
      return;
    }

    setIsSavingProject(true);
    setError("");
    setFeedback("");

    try {
      const savedProject = editingProjectId
        ? await updateProject(token, editingProjectId, {
          name: normalizedName,
          description: createForm.description.trim() || null
        })
        : await createProject(token, {
          name: normalizedName,
          description: createForm.description.trim() || null
        });

      resetProjectForm();
      await refreshProjects();

      if (editingProjectId) {
        setFeedback("Project updated.");
      } else {
        // Send invitations for the newly created project
        const validInvites = inviteRows.filter(r => r.email.trim());
        let feedbackMsg = "Project created successfully.";

        if (validInvites.length > 0) {
          const inviteResults = await Promise.allSettled(
            validInvites.map(row =>
              createProjectMember(token, savedProject.id, {
                user_email: row.email.trim(),
                role: row.role,
              })
            )
          );
          const failedCount = inviteResults.filter(r => r.status === "rejected").length;
          const succeeded = inviteResults.filter(r => r.status === "fulfilled");
          const emailedCount = succeeded.filter(r => r.value?.email_sent === true).length;
          if (failedCount > 0) {
            feedbackMsg = `Project created. ${succeeded.length} invite(s) created, ${failedCount} failed.`;
          } else if (emailedCount === succeeded.length) {
            feedbackMsg = `Project created. ${succeeded.length} invite(s) emailed successfully.`;
          } else {
            feedbackMsg = `Project created. ${succeeded.length} invite(s) created — open Team to share invite links.`;
          }
        }
        startTransition(() => {
          navigate(`/projects/${encodeId(savedProject.id)}`, { state: { feedback: feedbackMsg } });
        });
      }
    } catch (createError) {
      if (createError instanceof ApiError && createError.status === 401) {
        logout();
        return;
      }

      setError(createError.message);
    } finally {
      setIsSavingProject(false);
    }
  }

  async function handleDeleteProject() {
    if (!deleteTarget) {
      return;
    }

    setIsDeletingProject(true);
    setError("");
    setFeedback("");

    try {
      await deleteProject(token, deleteTarget.id);
      if (editingProjectId === deleteTarget.id) {
        resetProjectForm();
      }
      // Clear active project from navbar if it was the deleted one
      if (activeProject && activeProject.id === deleteTarget.id) {
        clearActiveProject();
      }
      setDeleteTarget(null);
      await refreshProjects();
      setFeedback("Project deleted.");
    } catch (deleteError) {
      if (deleteError instanceof ApiError && deleteError.status === 401) {
        logout();
        return;
      }

      setError(deleteError.message);
    } finally {
      setIsDeletingProject(false);
    }
  }

  async function handleAcceptInvitation(invitation) {
    setAcceptingInvitationId(invitation.id);
    setError("");
    setFeedback("");

    try {
      await acceptPendingProjectInvitation(invitation.id);
      await refreshProjects();
      setFeedback(`Invitation accepted for ${invitation.project_name || invitation.email}.`);
    } catch (acceptError) {
      if (acceptError instanceof ApiError && acceptError.status === 401) {
        logout();
        return;
      }

      setError(acceptError.message);
    } finally {
      setAcceptingInvitationId(null);
    }
  }

  const deferredSearchQuery = useDeferredValue(searchQuery);
  const normalizedSearchQuery = deferredSearchQuery.trim().toLowerCase();
  const filteredProjects = normalizedSearchQuery
    ? projects.filter((project) => {
      const haystack = `${project.name} ${project.description || ""}`.toLowerCase();
      return haystack.includes(normalizedSearchQuery);
    })
    : projects;

  const drawerTitle = editingProjectId ? "Edit Project" : "New Project";
  const drawerSubtitle = editingProjectId
    ? "Update project details."
    : "Create a new project to organize contracts.";

  return (
    <>
      {/* Main content — max 1200px per spec */}
      <main className="max-w-[1200px] mx-auto px-8 py-8">


        {/* Header */}
        <DashboardHeader user={user} projectCount={projects.length} />

        {/* Quick Stats */}
        <QuickStats projects={projects} />

        {/* Pending Invitations */}
        {pendingProjectInvitations.length > 0 && (
          <div className="mb-8 bg-white border border-[#E6E6E6] overflow-hidden" style={{ borderRadius: "12px", boxShadow: "none" }}>
            <div className="px-5 py-3.5 border-b border-[#E6E6E6] flex items-center justify-between bg-[#F8F8F8]">
              <div className="flex items-center gap-2.5">
                <FolderHeart size={16} className="text-[#0A0A0A]" />
                <h2 className="text-[14px] font-semibold text-[#0A0A0A]">Pending Invitations</h2>
              </div>
              <span className="text-[12px] font-semibold text-[#0A0A0A]">{pendingProjectInvitations.length} pending</span>
            </div>
            <div className="p-5">
              <div className="space-y-3">
                {pendingProjectInvitations.map((invitation) => (
                  <div key={invitation.id} className="flex items-center justify-between p-3.5 bg-[#F8F8F8] border border-[#E6E6E6]" style={{ borderRadius: "8px" }}>
                    <div>
                      <p className="text-[14px] font-semibold text-[#0A0A0A]">{invitation.project_name || `Project ${invitation.project_id}`}</p>
                      <p className="text-[12px] font-medium text-[#6B6B6B] mt-0.5">
                        Invited by {invitation.invited_by_display_name || "Unknown"} · Role: {invitation.role || "Member"}
                      </p>
                    </div>
                    <button
                      aria-label={`Accept invitation for ${invitation.project_name || `Project ${invitation.project_id}`}`}
                      className="flex items-center gap-1.5 bg-[#141414] text-white px-4 py-2 font-semibold text-[14px] border-none cursor-pointer hover:bg-[#2E2E2E] disabled:opacity-50"
                      style={{ borderRadius: "6px", transition: "background 200ms ease" }}
                      disabled={acceptingInvitationId === invitation.id}
                      onClick={() => handleAcceptInvitation(invitation)}
                      type="button"
                    >
                      {acceptingInvitationId === invitation.id ? "Accepting..." : "Accept"}
                    </button>
                  </div>
                ))}
              </div>
            </div>
          </div>
        )}

        {/* Project Section Header */}
        <div className="flex items-center justify-between mb-5">
          <h2 className="text-[20px] font-semibold text-[#0A0A0A]" style={{ lineHeight: "1.25" }}>Project List</h2>
          <div className="flex items-center gap-3">
            {/* Search — Binance spec: 8px radius, focus border black */}
            <label className="flex items-center relative">
              <Search className="absolute left-3 text-[#6B6B6B]" size={15} />
              <input
                aria-label="Search projects"
                className="w-64 bg-[#F8F8F8] border border-[#E6E6E6] text-[#0A0A0A] text-[14px] font-medium pl-9 pr-4 py-2 placeholder:text-[#6B6B6B]"
                style={{ borderRadius: "8px", outline: "none", transition: "border-color 200ms ease" }}
                onFocus={(e) => { e.target.style.borderColor = "#0A0A0A"; }}
                onBlur={(e) => { e.target.style.borderColor = "#E6E6E6"; }}
                onChange={(event) => setSearchQuery(event.target.value)}
                placeholder="Search projects..."
                type="search"
                value={searchQuery}
              />
            </label>
            {/* New Project — Primary Pill CTA per spec */}
            <button
              className="flex items-center gap-2 bg-[#141414] text-white px-6 py-2.5 font-semibold text-[16px] border-none cursor-pointer hover:bg-[#141414] hover:text-white"
              style={{ borderRadius: "6px", boxShadow: "none", transition: "background-color 150ms ease, border-color 150ms ease, color 150ms ease", }}
              onClick={openCreateProjectForm}
              type="button"
            >
              <Plus size={18} /> New Project
            </button>
          </div>
        </div>

        {/* Projects Grid / Empty / Loading */}
        {isLoading ? (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-6">
            {[1, 2, 3].map((i) => (
              <div key={i} className="bg-white border border-[#E6E6E6] p-5 animate-pulse" style={{ borderRadius: "12px", minHeight: "200px" }}>
                <div className="h-[4px] w-full bg-[#F8F8F8] mb-5" style={{ borderRadius: "2px" }} />
                <div className="w-11 h-11 bg-[#F8F8F8] mb-4" style={{ borderRadius: "8px" }} />
                <div className="h-4 w-2/3 bg-[#F8F8F8] mb-2" style={{ borderRadius: "4px" }} />
                <div className="h-3 w-full bg-[#F8F8F8] mb-1" style={{ borderRadius: "4px" }} />
                <div className="h-3 w-4/5 bg-[#F8F8F8]" style={{ borderRadius: "4px" }} />
              </div>
            ))}
          </div>
        ) : filteredProjects.length > 0 ? (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-6">
            {filteredProjects.map((project, idx) => (
              <ProjectCard
                key={project.id}
                project={project}
                index={idx}
                onEdit={beginProjectEdit}
                onDelete={setDeleteTarget}
              />
            ))}
          </div>
        ) : projects.length > 0 ? (
          <div className="flex flex-col items-center justify-center border-2 border-dashed border-[#E6E6E6] bg-[#F8F8F8] p-16 text-center" style={{ borderRadius: "12px", minHeight: "280px" }}>
            <div className="w-16 h-16 bg-[#F3F3F3] flex items-center justify-center mb-5 text-[#6B6B6B]" style={{ borderRadius: "12px" }}>
              <SearchX size={28} />
            </div>
            <p className="text-[16px] font-semibold text-[#0A0A0A] mb-1">No matching projects</p>
            <p className="text-[14px] font-medium text-[#6B6B6B] mb-5">
              No projects match "<span className="font-semibold">{deferredSearchQuery.trim()}</span>"
            </p>
            <button
              className="text-[14px] text-[#0A0A0A] font-semibold hover:text-[#0A0A0A] bg-transparent border-none cursor-pointer"
              style={{ transition: "color 200ms ease" }}
              onClick={() => setSearchQuery("")}
              type="button"
            >
              Clear search
            </button>
          </div>
        ) : (
          <EmptyState onCreateProject={openCreateProjectForm} onSeedDemo={handleImportDemoData} isSeeding={isSeeding} />
        )}
      </main>

      {/* Toast notifications — bottom-right, auto-dismiss */}
      {error && (
        <Toast message={error} type="error" onClose={() => setError("")} />
      )}
      {feedback && (
        <Toast message={feedback} type="success" onClose={() => setFeedback("")} />
      )}

      {/* ─── Project Modal (Binance spec: 12px card radius, 5% shadow, black focus inputs, 6px form buttons) ─── */}
      {showCreateForm && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
          style={{ backgroundColor: "rgba(30, 32, 38, 0.4)", backdropFilter: "blur(4px)" }}
          onClick={() => { if (!isSavingProject) resetProjectForm(); }}
        >
          <div
            {...projectModalA11y.dialogProps}
            className="w-full max-w-[480px] bg-white border border-[#E6E6E6] overflow-hidden"
            onClick={(e) => e.stopPropagation()}
            style={{
              borderRadius: "12px",
              boxShadow: "rgba(0, 0, 0, 0.15) 0px 8px 30px",
              animation: "modalFadeIn 0.2s ease-out",
            }}
          >
            {/* Modal header — white bg, clean */}
            <div className="relative px-6 pt-6 pb-4 border-b border-[#E6E6E6] bg-[#F8F8F8]">
              <button
                aria-label="Close"
                className="absolute top-4 right-4 w-8 h-8 flex items-center justify-center bg-transparent border-none text-[#6B6B6B] hover:text-[#0A0A0A] cursor-pointer"
                style={{ borderRadius: "6px", transition: "color 200ms ease" }}
                disabled={isSavingProject}
                onClick={resetProjectForm}
                type="button"
              >
                <X size={18} />
              </button>

              <div className="flex items-center gap-3.5">
                <div
                  className="w-10 h-10 flex items-center justify-center"
                  style={{ borderRadius: "8px", background: "#EEEEEE" }}
                >
                  <FolderPlus size={20} className="text-[#0A0A0A]" />
                </div>
                <div>
                  <h2 id={projectModalA11y.titleId} className="text-[20px] font-semibold text-[#0A0A0A]" style={{ lineHeight: "1.25" }}>{drawerTitle}</h2>
                  <p className="text-[14px] font-medium text-[#6B6B6B] mt-0.5">{drawerSubtitle}</p>
                </div>
              </div>
            </div>

            {/* Form body */}
            <form className="px-6 pb-6 pt-5" onSubmit={handleCreateProject}>
              <div className="space-y-5">
                {/* Project name — Binance input spec: 8px radius, border black on focus */}
                <div className="flex flex-col gap-2">
                  <label className="text-[12px] font-semibold text-[#6B6B6B] " htmlFor="modal-project-name">Project name *</label>
                  <input
                    className="h-11 px-3 bg-[#F8F8F8] border border-[#E6E6E6] text-[14px] font-medium text-[#0A0A0A] placeholder:text-[#6B6B6B]"
                    style={{ borderRadius: "8px", outline: "none", transition: "border-color 200ms ease" }}
                    onFocus={(e) => { e.target.style.borderColor = "#0A0A0A"; }}
                    onBlur={(e) => { e.target.style.borderColor = "#E6E6E6"; }}
                    id="modal-project-name"
                    onChange={(event) =>
                      setCreateForm((v) => ({ ...v, name: event.target.value }))
                    }
                    placeholder="e.g. NDA Review Q2 2026"
                    required
                    type="text"
                    value={createForm.name}
                    autoFocus
                  />
                </div>

                {/* Description */}
                <div className="flex flex-col gap-2">
                  <label className="text-[12px] font-semibold text-[#6B6B6B] " htmlFor="modal-project-desc">Description</label>
                  <textarea
                    className="px-3 py-3 bg-[#F8F8F8] border border-[#E6E6E6] text-[14px] font-medium text-[#0A0A0A] placeholder:text-[#6B6B6B] min-h-[100px] resize-y"
                    style={{ borderRadius: "8px", outline: "none", transition: "border-color 200ms ease", lineHeight: "1.50" }}
                    onFocus={(e) => { e.target.style.borderColor = "#0A0A0A"; }}
                    onBlur={(e) => { e.target.style.borderColor = "#E6E6E6"; }}
                    id="modal-project-desc"
                    onChange={(event) =>
                      setCreateForm((v) => ({ ...v, description: event.target.value }))
                    }
                    placeholder="Describe the project scope, contract type, or working context..."
                    rows={4}
                    value={createForm.description}
                  />
                  <p className="text-[12px] font-medium text-[#6B6B6B]">Optional — helps your team understand the project's purpose.</p>
                </div>

                {/* Invite Members — only shown for new project, not edit */}
                {!editingProjectId && (
                  <div className="flex flex-col gap-2">
                    <label className="text-[12px] font-semibold text-[#6B6B6B] flex items-center gap-1.5">
                      <UserPlus size={13} /> Invite Members
                    </label>
                    <div className="space-y-2">
                      {inviteRows.map((row, idx) => (
                        <div key={idx} className="flex items-center gap-2">
                          <div className="relative flex-1">
                            <Mail className="absolute left-3 top-1/2 -translate-y-1/2 text-[#6B6B6B]" size={14} />
                            <input
                              className="w-full h-9 pl-9 pr-3 bg-[#F8F8F8] border border-[#E6E6E6] text-[14px] font-medium text-[#0A0A0A] placeholder:text-[#6B6B6B]"
                              style={{ borderRadius: "6px", outline: "none", transition: "border-color 200ms ease" }}
                              onFocus={(e) => { e.target.style.borderColor = "#0A0A0A"; }}
                              onBlur={(e) => { e.target.style.borderColor = "#E6E6E6"; }}
                              type="email"
                              placeholder="colleague@company.com"
                              value={row.email}
                              onChange={(e) => {
                                const updated = [...inviteRows];
                                updated[idx] = { ...updated[idx], email: e.target.value };
                                setInviteRows(updated);
                              }}
                            />
                          </div>
                          <select
                            className="h-9 px-2 bg-[#F8F8F8] border border-[#E6E6E6] text-[12px] font-semibold text-[#0A0A0A] cursor-pointer"
                            style={{ borderRadius: "6px", outline: "none" }}
                            value={row.role}
                            onChange={(e) => {
                              const updated = [...inviteRows];
                              updated[idx] = { ...updated[idx], role: e.target.value };
                              setInviteRows(updated);
                            }}
                          >
                            <option value="viewer">Viewer</option>
                            <option value="editor">Editor</option>
                            <option value="admin">Admin</option>
                          </select>
                          <button
                            type="button"
                            className="w-8 h-8 flex items-center justify-center bg-transparent border-none text-[#6B6B6B] hover:text-[#C4242A] cursor-pointer"
                            style={{ borderRadius: "6px", transition: "color 200ms ease" }}
                            onClick={() => setInviteRows(inviteRows.filter((_, i) => i !== idx))}
                          >
                            <X size={14} />
                          </button>
                        </div>
                      ))}
                    </div>
                    <button
                      type="button"
                      className="flex items-center gap-1.5 text-[14px] font-semibold text-[#0A0A0A] hover:text-[#0A0A0A] bg-transparent border-none cursor-pointer mt-1 self-start"
                      style={{ transition: "color 200ms ease" }}
                      onClick={() => setInviteRows([...inviteRows, { email: "", role: "viewer" }])}
                    >
                      <Plus size={14} /> Add Member
                    </button>
                    <p className="text-[12px] font-medium text-[#6B6B6B]">Optional — invite team members by email. They'll receive an invitation to join.</p>
                  </div>
                )}
              </div>

              {/* Actions — form buttons use 6px radius per spec */}
              <div className="flex items-center justify-end gap-3 mt-6 pt-5 border-t border-[#E6E6E6]">
                <button
                  className="px-6 py-2 bg-white border border-[#E6E6E6] text-[#0A0A0A] text-[16px] font-semibold hover:text-[#0A0A0A] hover:border-[#0A0A0A] cursor-pointer"
                  style={{ borderRadius: "6px", transition: "background-color 150ms ease, border-color 150ms ease, color 150ms ease" }}
                  disabled={isSavingProject}
                  onClick={resetProjectForm}
                  type="button"
                >
                  Cancel
                </button>
                <button
                  className="px-6 py-2 bg-[#141414] border-none text-white text-[16px] font-semibold flex items-center gap-2 cursor-pointer hover:bg-[#2E2E2E] disabled:bg-[#F3F3F3] disabled:text-[#6B6B6B] disabled:cursor-not-allowed"
                  style={{ borderRadius: "6px", transition: "background 200ms ease" }}
                  disabled={isSavingProject}
                  type="submit"
                >
                  {isSavingProject ? (
                    "Saving..."
                  ) : editingProjectId ? (
                    <><Pencil size={14} /> Save Project</>
                  ) : (
                    <><Plus size={14} /> Create Project</>
                  )}
                </button>
              </div>
            </form>
          </div>
          <style>{`@keyframes modalFadeIn { from { opacity: 0; transform: translateY(8px); } to { opacity: 1; transform: translateY(0); } }`}</style>
        </div>
      )}

      <ConfirmDialog
        cancelLabel="Cancel"
        confirmLabel={isDeletingProject ? "Deleting..." : "Delete Project"}
        description={
          deleteTarget
            ? `Are you sure you want to delete "${deleteTarget.name}"? This action cannot be undone.`
            : ""
        }
        isProcessing={isDeletingProject}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={handleDeleteProject}
        open={Boolean(deleteTarget)}
        title="Delete Project"
      />
    </>
  );
}
