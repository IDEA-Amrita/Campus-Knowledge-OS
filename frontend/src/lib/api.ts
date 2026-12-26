import type { TokenResponse } from "@/types/api";

const BASE = `${process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"}/api/v1`;
const KEY = "campus-os.session";

type Tokens = Pick<TokenResponse, "access_token" | "refresh_token">;

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

export function readTokens(): Tokens | null {
  try {
    return JSON.parse(localStorage.getItem(KEY) ?? "null");
  } catch {
    return null;
  }
}

export function saveTokens(tokens: Tokens | null) {
  if (tokens) {
    const { access_token, refresh_token } = tokens;
    localStorage.setItem(KEY, JSON.stringify({ access_token, refresh_token }));
  } else {
    localStorage.removeItem(KEY);
  }
}

async function send(path: string, init: RequestInit, token?: string): Promise<Response> {
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (typeof init.body === "string") headers.set("Content-Type", "application/json");
  try {
    return await fetch(BASE + path, { ...init, headers });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(0, "The server can't be reached. Check your connection and try again.");
  }
}

/** Refresh tokens work once, so only one tab at a time may use one. */
async function renew(used: string): Promise<string | null> {
  return navigator.locks.request("campus-os.refresh", async () => {
    const tokens = readTokens();
    if (!tokens) return null;
    if (tokens.access_token !== used) return tokens.access_token;
    const body = JSON.stringify({ refresh_token: tokens.refresh_token });
    const response = await send("/auth/refresh", { method: "POST", body });
    if (response.ok) {
      const fresh: TokenResponse = await response.json();
      saveTokens(fresh);
      return fresh.access_token;
    }
    if (response.status === 401) saveTokens(null);
    return null;
  });
}

/** A signed-in request. Fails with a message that can be shown to the reader. */
export async function request(path: string, init: RequestInit = {}): Promise<Response> {
  const token = readTokens()?.access_token;
  let response = await send(path, init, token);
  if (response.status === 401 && token) {
    const fresh = await renew(token);
    if (fresh) response = await send(path, init, fresh);
    else if (!readTokens()) window.dispatchEvent(new Event("campus-os.signed-out"));
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(response.status, body?.message ?? "Something went wrong. Try again.");
  }
  return response;
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await request(path, init);
  return response.status === 204 ? (undefined as T) : response.json();
}
