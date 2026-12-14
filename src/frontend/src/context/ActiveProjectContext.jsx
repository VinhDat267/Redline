import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { normalizeProjectRole } from "../lib/projectRoles";

export const ACTIVE_PROJECT_STORAGE_KEY = "redline_active_project";
export const ACTIVE_PROJECT_CLEAR_EVENT = "redline:active-project-clear";

const ActiveProjectContext = createContext(null);

const NOOP_ACTIVE_PROJECT_CONTEXT = {
    activeProject: null,
    setActiveProject: () => {},
    clearActiveProject: () => {},
};

function normalizePositiveIntId(rawId) {
    if (typeof rawId === "boolean" || rawId === null || rawId === undefined || rawId === "") {
        return null;
    }
    const parsed = Number(rawId);
    return Number.isInteger(parsed) && parsed > 0 ? parsed : null;
}

function parseStoredActiveProject(raw) {
    if (!raw) return null;
    try {
        const parsed = JSON.parse(raw);
        const normalizedId = normalizePositiveIntId(parsed?.id);
        if (normalizedId && typeof parsed.name === "string" && parsed.name.trim().length > 0) {
            return { id: normalizedId, name: parsed.name };
        }
        return null;
    } catch {
        return null;
    }
}

/**
 * Stores { id: number, name: string } for the currently-active project.
 * Persisted to localStorage so it survives page refreshes.
 */
export function ActiveProjectProvider({ children }) {
    const [activeProject, setActiveProjectState] = useState(() => {
        try {
            return parseStoredActiveProject(localStorage.getItem(ACTIVE_PROJECT_STORAGE_KEY));
        } catch {
            return null;
        }
    });
    const activeProjectRef = useRef(activeProject);
    activeProjectRef.current = activeProject;

    useEffect(() => {
        function handleClearActiveProject() {
            localStorage.removeItem(ACTIVE_PROJECT_STORAGE_KEY);
            activeProjectRef.current = null;
            setActiveProjectState((prev) => (prev === null ? prev : null));
        }

        function handleStorageChange(event) {
            if (event.key !== ACTIVE_PROJECT_STORAGE_KEY && event.key !== null) {
                return;
            }
            const next = parseStoredActiveProject(event.newValue);
            const prev = activeProjectRef.current;
            if (prev === next || (prev && next && prev.id === next.id && prev.name === next.name)) {
                return;
            }
            activeProjectRef.current = next;
            setActiveProjectState(next);
        }

        window.addEventListener(ACTIVE_PROJECT_CLEAR_EVENT, handleClearActiveProject);
        window.addEventListener("storage", handleStorageChange);
        return () => {
            window.removeEventListener(ACTIVE_PROJECT_CLEAR_EVENT, handleClearActiveProject);
            window.removeEventListener("storage", handleStorageChange);
        };
    }, []);

    const setActiveProject = useCallback((project) => {
        if (!project) {
            localStorage.removeItem(ACTIVE_PROJECT_STORAGE_KEY);
            if (activeProjectRef.current !== null) {
                activeProjectRef.current = null;
                setActiveProjectState(null);
            }
            return;
        }
        const normalizedId = normalizePositiveIntId(project.id);
        if (!normalizedId) {
            return;
        }
        const prev = activeProjectRef.current;
        const rawName = typeof project.name === "string" ? project.name.trim() : "";
        const resolvedName = rawName || (prev?.id === normalizedId && prev?.name ? prev.name : `Project #${normalizedId}`);
        const incomingRole = normalizeProjectRole(project.current_user_role) || null;
        const resolvedRole = incomingRole ?? (prev?.id === normalizedId ? (prev?.current_user_role ?? null) : null);
        if (
            prev &&
            prev.id === normalizedId &&
            prev.name === resolvedName &&
            (prev.current_user_role ?? null) === resolvedRole
        ) {
            return;
        }
        const slim = resolvedRole
            ? { id: normalizedId, name: resolvedName, current_user_role: resolvedRole }
            : { id: normalizedId, name: resolvedName };
        if (!prev || prev.id !== normalizedId || prev.name !== resolvedName) {
            localStorage.setItem(ACTIVE_PROJECT_STORAGE_KEY, JSON.stringify({ id: normalizedId, name: resolvedName }));
        }
        activeProjectRef.current = slim;
        setActiveProjectState(slim);
    }, []);

    const clearActiveProject = useCallback(() => {
        localStorage.removeItem(ACTIVE_PROJECT_STORAGE_KEY);
        if (activeProjectRef.current !== null) {
            activeProjectRef.current = null;
            setActiveProjectState(null);
        }
    }, []);

    const value = useMemo(
        () => ({ activeProject, setActiveProject, clearActiveProject }),
        [activeProject, setActiveProject, clearActiveProject]
    );

    return (
        <ActiveProjectContext.Provider value={value}>
            {children}
        </ActiveProjectContext.Provider>
    );
}

export function useActiveProject() {
    const ctx = useContext(ActiveProjectContext);
    if (!ctx) throw new Error("useActiveProject must be used inside <ActiveProjectProvider>");
    return ctx;
}

export function useOptionalActiveProject() {
    return useContext(ActiveProjectContext) ?? NOOP_ACTIVE_PROJECT_CONTEXT;
}
