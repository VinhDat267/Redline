import { createContext, startTransition, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { useVisibilityInterval } from "../hooks/useVisibilityInterval";

import {
  acceptProjectInvitation,
  ApiError,
  changeCurrentUserPassword,
  clearPendingAiTaskJobs,
  declineMyProjectInvitation,
  deleteAvatar as deleteAvatarApi,
  fetchCurrentUser,
  listMyPendingInvitations,
  loginUser,
  loginWithGoogleCredential,
  logoutUser,
  registerUser,
  resendVerificationEmail as resendVerificationEmailApi,
  setCurrentUserPassword,
  updateCurrentUserProfile,
  uploadAvatar as uploadAvatarApi,
  verifyEmail as verifyEmailApi
} from "../lib/api";
import { ACTIVE_PROJECT_CLEAR_EVENT, ACTIVE_PROJECT_STORAGE_KEY } from "../context/ActiveProjectContext";

export const AUTH_STORAGE_KEY = "redline.week7.session";
export const AUTH_LOGOUT_EVENT_KEY = `${AUTH_STORAGE_KEY}.logout`;
const CONTRACT_CHAT_PARTIAL_PREFIX = "redline.contractChat.partial.";
const EMPTY_INVITATIONS = [];
const AuthContext = createContext(null);

function areValuesEqual(left, right) {
  if (Object.is(left, right)) {
    return true;
  }
  if (typeof left !== typeof right || left === null || right === null || typeof left !== "object") {
    return false;
  }
  if (Array.isArray(left) !== Array.isArray(right)) {
    return false;
  }
  if (Array.isArray(left)) {
    if (left.length !== right.length) {
      return false;
    }
    return left.every((item, index) => areValuesEqual(item, right[index]));
  }
  const leftKeys = Object.keys(left);
  const rightKeys = Object.keys(right);
  if (leftKeys.length !== rightKeys.length) {
    return false;
  }
  return leftKeys.every(
    (key) => Object.prototype.hasOwnProperty.call(right, key) && areValuesEqual(left[key], right[key])
  );
}

function normalizeInvitations(rawInvitations) {
  return Array.isArray(rawInvitations) && rawInvitations.length > 0
    ? rawInvitations
    : EMPTY_INVITATIONS;
}

function areInvitationsEqual(left, right) {
  return areValuesEqual(left ?? EMPTY_INVITATIONS, right ?? EMPTY_INVITATIONS);
}

function getSessionCsrfToken(value, { allowLegacyToken = false } = {}) {
  if (typeof value?.csrf_token === "string" && value.csrf_token.trim()) {
    return value.csrf_token;
  }

  if (allowLegacyToken && typeof value?.token === "string" && value.token.trim()) {
    return value.token;
  }

  return null;
}

function normalizeSession(value, { allowLegacyToken = false } = {}) {
  const csrfToken = getSessionCsrfToken(value, { allowLegacyToken });
  if (!csrfToken || !value?.user || typeof value.user !== "object") {
    return null;
  }

  const { token: _legacyToken, password_removed: _passwordRemoved, ...session } = value;
  const pendingInvitations = normalizeInvitations(value.pending_project_invitations);
  return {
    ...session,
    csrf_token: csrfToken,
    pending_project_invitations: pendingInvitations
  };
}

function parseStoredSessionValue(rawValue) {
  try {
    return rawValue ? normalizeSession(JSON.parse(rawValue)) : null;
  } catch {
    return null;
  }
}

function readStoredSession() {
  try {
    window.localStorage.removeItem(AUTH_STORAGE_KEY);
    const rawValue = window.sessionStorage.getItem(AUTH_STORAGE_KEY);
    if (!rawValue) {
      return null;
    }

    const session = parseStoredSessionValue(rawValue);
    if (!session) {
      window.sessionStorage.removeItem(AUTH_STORAGE_KEY);
    }

    return session;
  } catch {
    window.sessionStorage.removeItem(AUTH_STORAGE_KEY);
    window.localStorage.removeItem(AUTH_STORAGE_KEY);
    return null;
  }
}

function writeStoredSession(session) {
  window.localStorage.removeItem(AUTH_STORAGE_KEY);

  if (!session) {
    window.sessionStorage.removeItem(AUTH_STORAGE_KEY);
    clearStoredActiveProject();
    return;
  }

  window.sessionStorage.setItem(AUTH_STORAGE_KEY, JSON.stringify(session));
}

function broadcastLogout() {
  window.localStorage.setItem(AUTH_LOGOUT_EVENT_KEY, String(Date.now()));
}

function clearStoredActiveProject() {
  window.localStorage.removeItem(ACTIVE_PROJECT_STORAGE_KEY);
  window.dispatchEvent(new Event(ACTIVE_PROJECT_CLEAR_EVENT));
}

function clearCachedContractChatPartials() {
  for (const storage of [window.localStorage, window.sessionStorage]) {
    try {
      if (!storage) {
        continue;
      }
      const keysToRemove = [];
      for (let index = 0; index < storage.length; index += 1) {
        const key = storage.key(index);
        if (key && key.startsWith(CONTRACT_CHAT_PARTIAL_PREFIX)) {
          keysToRemove.push(key);
        }
      }
      for (const key of keysToRemove) {
        storage.removeItem(key);
      }
    } catch {
      // Ignore storage errors in restricted environments
    }
  }
}

export function AuthProvider({ children, initialSession = null }) {
  const [initialAuthState] = useState(() => {
    const normalizedInitialSession = initialSession
      ? normalizeSession(initialSession, { allowLegacyToken: true })
      : null;
    const storedSession = initialSession ? null : readStoredSession();

    return {
      session: normalizedInitialSession,
      storedSession,
      isAuthReady: Boolean(normalizedInitialSession) || !storedSession
    };
  });
  const [session, setSession] = useState(initialAuthState.session);
  const [isAuthReady, setIsAuthReady] = useState(initialAuthState.isAuthReady);
  const [liveInvitations, setLiveInvitations] = useState(null); // null = use session data
  const [passwordRemovedNotice, setPasswordRemovedNotice] = useState(Boolean(initialSession?.password_removed));
  const sessionCsrfRef = useRef(getSessionCsrfToken(session));
  const sessionUserIdRef = useRef(session?.user?.id ?? null);
  const sessionPendingInvitationsRef = useRef(session?.pending_project_invitations ?? EMPTY_INVITATIONS);
  const invitationsEpochRef = useRef(0);

  useEffect(() => {
    sessionCsrfRef.current = getSessionCsrfToken(session);
    sessionUserIdRef.current = session?.user?.id ?? null;
    sessionPendingInvitationsRef.current = session?.pending_project_invitations ?? EMPTY_INVITATIONS;
  }, [session]);

  useEffect(() => {
    const storedSession = initialAuthState.storedSession;
    const storedCsrfToken = getSessionCsrfToken(storedSession);
    if (!storedCsrfToken) {
      return undefined;
    }

    let didCancel = false;

    async function validateStoredSession() {
      try {
        const currentUser = await fetchCurrentUser(storedCsrfToken);

        if (didCancel) {
          return;
        }

        const nextSession = {
          ...storedSession,
          user: currentUser
        };

        if (!sessionCsrfRef.current || sessionCsrfRef.current === storedCsrfToken) {
          sessionCsrfRef.current = getSessionCsrfToken(nextSession);
          sessionUserIdRef.current = nextSession.user?.id ?? null;
          sessionPendingInvitationsRef.current = nextSession.pending_project_invitations ?? EMPTY_INVITATIONS;
          writeStoredSession(nextSession);
        }
        startTransition(() => {
          setSession((currentSession) => {
            const currentCsrfToken = getSessionCsrfToken(currentSession);
            if (currentCsrfToken && currentCsrfToken !== storedCsrfToken) {
              return currentSession;
            }

            sessionCsrfRef.current = getSessionCsrfToken(nextSession);
            sessionUserIdRef.current = nextSession.user?.id ?? null;
            sessionPendingInvitationsRef.current = nextSession.pending_project_invitations ?? EMPTY_INVITATIONS;
            return nextSession;
          });
          setIsAuthReady(true);
        });
      } catch (err) {
        if (didCancel) {
          return;
        }

        const isUnauthorized = err instanceof ApiError && (err.status === 401 || err.status === 403);

        if (isUnauthorized) {
          if (!sessionCsrfRef.current || sessionCsrfRef.current === storedCsrfToken) {
            sessionCsrfRef.current = null;
            sessionUserIdRef.current = null;
            sessionPendingInvitationsRef.current = EMPTY_INVITATIONS;
            invitationsEpochRef.current += 1;
            clearCachedContractChatPartials();
            clearPendingAiTaskJobs();
            writeStoredSession(null);
            startTransition(() => {
              setLiveInvitations(null);
              setPasswordRemovedNotice(false);
              setSession(null);
              setIsAuthReady(true);
            });
            return;
          }
        } else if (!sessionCsrfRef.current || sessionCsrfRef.current === storedCsrfToken) {
          // Preserve stored session on transient network/5xx failures
          sessionCsrfRef.current = storedCsrfToken;
          sessionUserIdRef.current = storedSession.user?.id ?? null;
          sessionPendingInvitationsRef.current = storedSession.pending_project_invitations ?? EMPTY_INVITATIONS;
          startTransition(() => {
            setSession((currentSession) => {
              const currentCsrfToken = getSessionCsrfToken(currentSession);
              if (currentCsrfToken && currentCsrfToken !== storedCsrfToken) {
                return currentSession;
              }

              return storedSession;
            });
            setIsAuthReady(true);
          });
          return;
        }

        startTransition(() => {
          setIsAuthReady(true);
        });
      }
    }

    validateStoredSession();

    return () => {
      didCancel = true;
    };
  }, [initialAuthState.storedSession]);

  useEffect(() => {
    function handleStorageEvent(event) {
      if (event.key !== AUTH_LOGOUT_EVENT_KEY && event.key !== AUTH_STORAGE_KEY) {
        return;
      }

      window.localStorage.removeItem(AUTH_STORAGE_KEY);
      if (event.key === AUTH_STORAGE_KEY && event.newValue !== null) {
        return;
      }

      sessionCsrfRef.current = null;
      sessionUserIdRef.current = null;
      sessionPendingInvitationsRef.current = EMPTY_INVITATIONS;
      invitationsEpochRef.current += 1;
      clearCachedContractChatPartials();
      clearPendingAiTaskJobs();
      writeStoredSession(null);
      startTransition(() => {
        setLiveInvitations(null);
        setPasswordRemovedNotice(false);
        setSession(null);
        setIsAuthReady(true);
      });
    }

    window.addEventListener("storage", handleStorageEvent);
    return () => {
      window.removeEventListener("storage", handleStorageEvent);
    };
  }, []);

  const commitSession = useCallback((nextSession) => {
    const normalizedSession = normalizeSession(nextSession);
    if (!normalizedSession) {
      throw new Error("Invalid authentication session");
    }

    sessionCsrfRef.current = getSessionCsrfToken(normalizedSession);
    sessionUserIdRef.current = normalizedSession.user?.id ?? null;
    sessionPendingInvitationsRef.current = normalizedSession.pending_project_invitations ?? EMPTY_INVITATIONS;
    invitationsEpochRef.current += 1;
    clearStoredActiveProject();
    clearCachedContractChatPartials();
    clearPendingAiTaskJobs();
    writeStoredSession(normalizedSession);
    startTransition(() => {
      setLiveInvitations(null);
      setPasswordRemovedNotice(Boolean(nextSession?.password_removed));
      setSession(normalizedSession);
      setIsAuthReady(true);
    });
  }, []);

  const login = useCallback(async (credentials) => {
    const nextSession = await loginUser(credentials);
    commitSession(nextSession);
    return nextSession;
  }, [commitSession]);

  const loginWithGoogle = useCallback(async (credential) => {
    const nextSession = await loginWithGoogleCredential(credential);
    commitSession(nextSession);
    return nextSession;
  }, [commitSession]);

  const register = useCallback(async (payload) => {
    const nextSession = await registerUser(payload);
    commitSession(nextSession);
    return nextSession;
  }, [commitSession]);

  const commitUser = useCallback((nextUser, csrfToken = null) => {
    if (sessionCsrfRef.current && csrfToken) {
      sessionCsrfRef.current = csrfToken;
    }
    if (sessionUserIdRef.current !== null && nextUser?.id != null) {
      sessionUserIdRef.current = nextUser.id;
    }
    startTransition(() => {
      setSession((currentSession) => {
        if (!currentSession) {
          return currentSession;
        }

        const nextSession = {
          ...currentSession,
          ...(csrfToken ? { csrf_token: csrfToken } : {}),
          user: nextUser
        };

        sessionCsrfRef.current = getSessionCsrfToken(nextSession);
        sessionUserIdRef.current = nextSession.user?.id ?? null;
        sessionPendingInvitationsRef.current = nextSession.pending_project_invitations ?? EMPTY_INVITATIONS;
        writeStoredSession(nextSession);
        return nextSession;
      });
    });
  }, []);

  const updateProfile = useCallback(async (payload) => {
    const csrfToken = sessionCsrfRef.current;
    if (!csrfToken) {
      throw new Error("Authentication required");
    }

    const nextUser = await updateCurrentUserProfile(csrfToken, payload);
    if (sessionCsrfRef.current === csrfToken) {
      commitUser(nextUser);
    }
    return nextUser;
  }, [commitUser]);

  const uploadAvatar = useCallback(async (file) => {
    const csrfToken = sessionCsrfRef.current;
    if (!csrfToken) {
      throw new Error("Authentication required");
    }

    const nextUser = await uploadAvatarApi(csrfToken, file);
    if (sessionCsrfRef.current === csrfToken) {
      commitUser(nextUser);
    }
    return nextUser;
  }, [commitUser]);

  const removeAvatar = useCallback(async () => {
    const csrfToken = sessionCsrfRef.current;
    if (!csrfToken) {
      throw new Error("Authentication required");
    }

    const nextUser = await deleteAvatarApi(csrfToken);
    if (sessionCsrfRef.current === csrfToken) {
      commitUser(nextUser);
    }
    return nextUser;
  }, [commitUser]);

  const changePassword = useCallback(async (payload) => {
    const csrfToken = sessionCsrfRef.current;
    if (!csrfToken) {
      throw new Error("Authentication required");
    }

    const result = await changeCurrentUserPassword(csrfToken, payload);
    if (result?.user && sessionCsrfRef.current === csrfToken) {
      commitUser(result.user, result.csrf_token);
    }
    return result;
  }, [commitUser]);

  const setPassword = useCallback(async (payload) => {
    const csrfToken = sessionCsrfRef.current;
    if (!csrfToken) {
      throw new Error("Authentication required");
    }

    const result = await setCurrentUserPassword(csrfToken, payload);
    if (result?.user && sessionCsrfRef.current === csrfToken) {
      commitUser(result.user, result.csrf_token);
      setPasswordRemovedNotice(false);
    }
    return result;
  }, [commitUser]);

  const dismissPasswordRemovedNotice = useCallback(() => {
    setPasswordRemovedNotice(false);
  }, []);

  const resendVerificationEmail = useCallback(async () => {
    const csrfToken = sessionCsrfRef.current;
    if (!csrfToken) {
      throw new Error("Authentication required");
    }
    return resendVerificationEmailApi(csrfToken);
  }, []);

  const pollInvitationsRef = useRef(null);

  const verifyEmail = useCallback(async (verificationToken) => {
    const csrfToken = sessionCsrfRef.current;
    if (!csrfToken) {
      throw new Error("Authentication required");
    }
    const result = await verifyEmailApi(csrfToken, verificationToken);
    if (result?.user && sessionUserIdRef.current === result.user.id) {
      commitUser(result.user);
      if (typeof pollInvitationsRef.current === "function") {
        void pollInvitationsRef.current();
      }
    }
    return result;
  }, [commitUser]);

  const mutatePendingInvitations = useCallback(async (apiRequestFn, invitationId, inviteToken) => {
    const csrfToken = sessionCsrfRef.current;
    if (!csrfToken) {
      return null;
    }

    const result = await apiRequestFn(csrfToken, invitationId, inviteToken);
    if (sessionCsrfRef.current !== csrfToken) {
      return result;
    }
    const updatedInvitations = normalizeInvitations(result?.pending_project_invitations);
    sessionPendingInvitationsRef.current = updatedInvitations;
    invitationsEpochRef.current += 1;
    startTransition(() => {
      setSession((currentSession) => {
        if (!currentSession) {
          return currentSession;
        }
        const nextSession = {
          ...currentSession,
          pending_project_invitations: updatedInvitations
        };
        writeStoredSession(nextSession);
        return nextSession;
      });
      setLiveInvitations((prev) =>
        areInvitationsEqual(prev, updatedInvitations) ? prev : updatedInvitations
      );
    });
    return result;
  }, []);

  const acceptPendingProjectInvitation = useCallback(
    (invitationId, inviteToken) => mutatePendingInvitations(acceptProjectInvitation, invitationId, inviteToken),
    [mutatePendingInvitations]
  );

  const declinePendingProjectInvitation = useCallback(
    (invitationId, inviteToken) => mutatePendingInvitations(declineMyProjectInvitation, invitationId, inviteToken),
    [mutatePendingInvitations]
  );

  const logout = useCallback(() => {
    const csrfToken = sessionCsrfRef.current;
    if (csrfToken) {
      logoutUser(csrfToken).catch(() => { });
    }
    sessionCsrfRef.current = null;
    sessionUserIdRef.current = null;
    sessionPendingInvitationsRef.current = EMPTY_INVITATIONS;
    invitationsEpochRef.current += 1;
    clearStoredActiveProject();
    clearCachedContractChatPartials();
    clearPendingAiTaskJobs();
    writeStoredSession(null);
    broadcastLogout();
    startTransition(() => {
      setLiveInvitations(null);
      setPasswordRemovedNotice(false);
      setSession(null);
      setIsAuthReady(true);
    });
  }, []);

  const csrfToken = getSessionCsrfToken(session);
  const currentUserId = session?.user?.id ?? null;

  // Poll backend every 30s for new invitations (handles invite received after login)
  const pollInvitations = useCallback(async () => {
    if (!csrfToken) return;
    const requestCsrfToken = csrfToken;
    const requestUserId = currentUserId;
    const requestEpoch = invitationsEpochRef.current;
    try {
      const invites = await listMyPendingInvitations(requestCsrfToken);
      if (
        sessionCsrfRef.current !== requestCsrfToken ||
        sessionUserIdRef.current !== requestUserId ||
        invitationsEpochRef.current !== requestEpoch
      ) {
        return;
      }
      const nextInvites = normalizeInvitations(invites);
      setLiveInvitations((prev) => {
        const baseline = prev ?? sessionPendingInvitationsRef.current;
        if (areInvitationsEqual(baseline, nextInvites)) {
          return prev;
        }
        return nextInvites;
      });
    } catch {
      // silent – keep showing last known state
    }
  }, [csrfToken, currentUserId]);

  pollInvitationsRef.current = pollInvitations;
  useVisibilityInterval(pollInvitations, 30_000, { enabled: Boolean(csrfToken) });

  // Merge: prefer liveInvitations (poll) over session snapshot
  const pendingProjectInvitations =
    liveInvitations ?? session?.pending_project_invitations ?? EMPTY_INVITATIONS;

  const value = useMemo(
    () => ({
      session,
      token: csrfToken,
      csrfToken,
      user: session?.user ?? null,
      isAuthReady,
      isAuthenticated: Boolean(csrfToken && session?.user),
      pendingProjectInvitations,
      passwordRemovedNotice,
      dismissPasswordRemovedNotice,
      login,
      loginWithGoogle,
      register,
      updateProfile,
      uploadAvatar,
      removeAvatar,
      changePassword,
      setPassword,
      resendVerificationEmail,
      verifyEmail,
      acceptPendingProjectInvitation,
      declinePendingProjectInvitation,
      logout
    }),
    [
      acceptPendingProjectInvitation,
      changePassword,
      csrfToken,
      declinePendingProjectInvitation,
      dismissPasswordRemovedNotice,
      isAuthReady,
      login,
      loginWithGoogle,
      logout,
      passwordRemovedNotice,
      pendingProjectInvitations,
      register,
      removeAvatar,
      resendVerificationEmail,
      session,
      setPassword,
      updateProfile,
      uploadAvatar,
      verifyEmail
    ]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);

  if (!context) {
    throw new Error("useAuth must be used within an AuthProvider");
  }

  return context;
}

export function useOptionalAuth() {
  return useContext(AuthContext);
}
