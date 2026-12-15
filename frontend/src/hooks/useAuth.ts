import { useCallback, useEffect, useState } from "react";
import { ApiError, api, onUnauthorized } from "../api/client";

export type AuthState = { status: "loading" } | { status: "anonymous" } | { status: "authed" } | { status: "error" };

/** Phiên đăng nhập: hỏi /api/auth/me; 401 ở bất kỳ API nào → về màn hình đăng nhập. */
export function useAuth() {
  const [state, setState] = useState<AuthState>({ status: "loading" });

  const reload = useCallback(async () => {
    setState({ status: "loading" });
    try {
      await api.me();
      setState({ status: "authed" });
    } catch (e) {
      setState(e instanceof ApiError && e.kind === "unauthorized" ? { status: "anonymous" } : { status: "error" });
    }
  }, []);

  useEffect(() => {
    void reload();
    return onUnauthorized(() => setState({ status: "anonymous" }));
  }, [reload]);

  const logout = useCallback(async () => {
    try {
      await api.logout();
    } finally {
      setState({ status: "anonymous" });
    }
  }, []);

  return { state, reload, logout, onLoggedIn: () => setState({ status: "authed" }) };
}
