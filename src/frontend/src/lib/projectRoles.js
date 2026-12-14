// Mirrors PROJECT_ROLE_RANKS in src/backend/app/services/project_access.py.
// The backend enforces these permissions; the UI only uses them to hide actions
// a member cannot perform.
const PROJECT_ROLE_RANKS = { viewer: 0, reviewer: 1, editor: 2, admin: 3, owner: 4 };

export function normalizeProjectRole(role) {
  return (role || "").trim().toLowerCase();
}

export function projectRoleRank(role) {
  return PROJECT_ROLE_RANKS[normalizeProjectRole(role)] ?? PROJECT_ROLE_RANKS.viewer;
}

export function canReviewProject(role) {
  return projectRoleRank(role) >= PROJECT_ROLE_RANKS.reviewer;
}

export function canEditProjectContent(role) {
  return projectRoleRank(role) >= PROJECT_ROLE_RANKS.editor;
}

export function canManageProjectMembers(role) {
  return projectRoleRank(role) >= PROJECT_ROLE_RANKS.admin;
}
