import { useEffect, useRef, useState } from "react";

import { useAuth } from "../auth/AuthContext";
import { useOptionalActiveProject } from "../context/ActiveProjectContext";
import { ApiError, getProject } from "../lib/api";
import { normalizeProjectRole } from "../lib/projectRoles";

function normalizePositiveIntId(rawId) {
  if (typeof rawId === "boolean" || rawId === null || rawId === undefined || rawId === "") {
    return null;
  }
  const parsed = Number(rawId);
  return Number.isInteger(parsed) && parsed > 0 ? parsed : null;
}

/**
 * Resolves the signed-in user's role for `projectId`.
 *
 * Uses `activeProject.current_user_role` when the matching project is already
 * active in memory, otherwise fetches `GET /projects/{id}`.
 * Returns `null` while the role is unknown so pages keep controls visible
 * (the backend still enforces role permissions).
 */
export function useProjectRole(projectId) {
  const { logout, token, user } = useAuth();
  const { activeProject, setActiveProject } = useOptionalActiveProject();
  const normalizedProjectId = normalizePositiveIntId(projectId);
  const currentUserId = user?.id ?? null;

  const activeProjectIdRef = useRef(activeProject?.id ?? null);
  activeProjectIdRef.current = activeProject?.id ?? null;

  const activeRole =
    token && normalizedProjectId && activeProject?.id === normalizedProjectId
      ? normalizeProjectRole(activeProject.current_user_role) || null
      : null;

  const [fetchedRoleState, setFetchedRoleState] = useState({
    token: null,
    userId: null,
    projectId: null,
    role: null
  });

  const fetchedRole =
    token &&
    normalizedProjectId &&
    fetchedRoleState.token === token &&
    fetchedRoleState.userId === currentUserId &&
    fetchedRoleState.projectId === normalizedProjectId
      ? fetchedRoleState.role
      : null;

  useEffect(() => {
    if (!token) {
      setFetchedRoleState((prev) =>
        prev.token === null && prev.userId === null && prev.projectId === null && prev.role === null
          ? prev
          : { token: null, userId: null, projectId: null, role: null }
      );
      return undefined;
    }

    if (!normalizedProjectId || activeRole) {
      return undefined;
    }

    let isCurrent = true;

    async function loadProjectRole() {
      try {
        const project = await getProject(token, normalizedProjectId);
        if (!isCurrent) {
          return;
        }
        const resolvedRole = normalizeProjectRole(project?.current_user_role) || null;
        setFetchedRoleState({
          token,
          userId: currentUserId,
          projectId: normalizedProjectId,
          role: resolvedRole
        });
        if (
          resolvedRole &&
          (activeProjectIdRef.current === null || activeProjectIdRef.current === normalizedProjectId)
        ) {
          setActiveProject({
            id: normalizedProjectId,
            name: project?.name,
            current_user_role: resolvedRole
          });
        }
      } catch (err) {
        if (!isCurrent) {
          return;
        }
        if (err instanceof ApiError && err.status === 401) {
          logout();
        }
      }
    }

    void loadProjectRole();

    return () => {
      isCurrent = false;
    };
  }, [activeRole, currentUserId, logout, normalizedProjectId, setActiveProject, token]);

  return activeRole ?? fetchedRole;
}
