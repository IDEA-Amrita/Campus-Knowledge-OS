"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, ApiError, readTokens, saveTokens } from "@/lib/api";
import type { TokenResponse, User } from "@/types/api";

type State = { status: "loading" | "offline" | "ready"; user: User | null };
interface Auth extends State {
  signIn: (email: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
  retry: () => void;
  /** Takes over a change the reader made to their own account. */
  update: (user: User) => void;
}

const Context = createContext<Auth | null>(null);

async function restore(): Promise<State> {
  if (!readTokens()) return { status: "ready", user: null };
  try {
    return { status: "ready", user: (await api<{ user: User }>("/auth/me")).user };
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) {
      saveTokens(null);
      return { status: "ready", user: null };
    }
    // The server is down. Keep the session so that a retry can succeed.
    return { status: "offline", user: null };
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<State>({ status: "loading", user: null });

  useEffect(() => {
    let current = true;
    void restore().then((next) => current && setState(next));
    const signedOut = () => setState({ status: "ready", user: null });
    window.addEventListener("campus-os.signed-out", signedOut);
    return () => {
      current = false;
      window.removeEventListener("campus-os.signed-out", signedOut);
    };
  }, []);

  const signIn = useCallback(async (email: string, password: string) => {
    saveTokens(null);
    const session = await api<TokenResponse>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
    saveTokens(session);
    setState({ status: "ready", user: session.user });
  }, []);

  const signOut = useCallback(async () => {
    const refresh_token = readTokens()?.refresh_token;
    try {
      await api("/auth/logout", { method: "POST", body: JSON.stringify({ refresh_token }) });
    } catch {
      // Signing out on this device must work even when the server does not answer.
    }
    saveTokens(null);
    setState({ status: "ready", user: null });
  }, []);

  const retry = useCallback(() => {
    setState({ status: "loading", user: null });
    void restore().then(setState);
  }, []);

  const update = useCallback((user: User) => setState({ status: "ready", user }), []);

  const value = useMemo(
    () => ({ ...state, signIn, signOut, retry, update }),
    [state, signIn, signOut, retry, update],
  );
  return <Context value={value}>{children}</Context>;
}

export function useAuth(): Auth {
  const value = useContext(Context);
  if (!value) throw new Error("useAuth needs AuthProvider");
  return value;
}
