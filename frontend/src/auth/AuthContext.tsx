import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";

import { apiGet, ApiError, apiPostForm, loadStoredToken, setToken, setUnauthorizedHandler } from "../api/client";
import type { TokenResponse, User } from "../types/api";
import { can } from "./permissions";
import type { Permission } from "./permissions";

export type AuthStatus =
  | { kind: "starting" }
  | { kind: "unreachable"; error: unknown }
  | { kind: "signed_out"; notice: string | null }
  /** `expired`: the page stays mounted, so a half-written form survives logging in again. */
  | { kind: "signed_in"; user: User; expired: boolean };

interface AuthValue {
  status: AuthStatus;
  /** Changes with every login, so data that failed to load is requested again. */
  sessionKey: number;
  login: (email: string, password: string) => Promise<void>;
  logout: () => void;
  retry: () => void;
}

const AuthContext = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>({ kind: "starting" });
  const [sessionKey, setSessionKey] = useState(0);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    setUnauthorizedHandler(() =>
      setStatus((current) => (current.kind === "signed_in" ? { ...current, expired: true } : current)),
    );
    return () => setUnauthorizedHandler(null);
  }, []);

  // On page load, a stored token is checked before anything is shown.
  useEffect(() => {
    if (loadStoredToken() === null) {
      setStatus({ kind: "signed_out", notice: null });
      return;
    }
    const controller = new AbortController();
    apiGet<User>("/auth/me", controller.signal).then(
      (user) => setStatus({ kind: "signed_in", user, expired: false }),
      (error: unknown) => {
        if (controller.signal.aborted) return;
        if (error instanceof ApiError && error.status === 401) {
          setToken(null);
          setStatus({ kind: "signed_out", notice: "Your session expired. Log in again." });
        } else setStatus({ kind: "unreachable", error });
      },
    );
    return () => controller.abort();
  }, [attempt]);

  const login = useCallback(async (email: string, password: string) => {
    const response = await apiPostForm<TokenResponse>("/auth/login", { username: email, password });
    setToken(response.access_token);
    setSessionKey((key) => key + 1);
    setStatus({ kind: "signed_in", user: response.user, expired: false });
  }, []);

  const logout = useCallback(() => {
    setToken(null);
    setStatus({ kind: "signed_out", notice: null });
  }, []);

  const retry = useCallback(() => {
    setStatus({ kind: "starting" });
    setAttempt((current) => current + 1);
  }, []);

  const value = useMemo(
    () => ({ status, sessionKey, login, logout, retry }),
    [status, sessionKey, login, logout, retry],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside AuthProvider");
  return value;
}

/** The logged-in user, for pages that are only rendered after login. */
export function useUser(): User {
  const { status } = useAuth();
  if (status.kind !== "signed_in") throw new Error("useUser needs a logged-in user");
  return status.user;
}

export function useCan(permission: Permission): boolean {
  return can(useUser().role, permission);
}
