import { API_BASE_URL } from "@/lib/config";

export interface AuthUser {
  user_id: string;
  username: string;
  name: string;
  role: "OWNER" | "OPERATOR";
  store_id: string;
}

const TOKEN_STORAGE_KEY = "khata_voice_token";

export function getAuthToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(TOKEN_STORAGE_KEY);
}

export function setAuthToken(token: string): void {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(TOKEN_STORAGE_KEY, token);
}

export function clearAuthToken(): void {
  if (typeof window === "undefined") return;
  window.localStorage.removeItem(TOKEN_STORAGE_KEY);
}

export const authApi = {
  async login(
    username: string,
    password: string
  ): Promise<{ access_token: string; user: AuthUser }> {
    const res = await fetch(`${API_BASE_URL}/api/v1/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    });
    if (!res.ok) {
      let detail = "Invalid username or password";
      try {
        const body = (await res.json()) as { detail?: string };
        if (body.detail) detail = body.detail;
      } catch {
        // Ignore parse error
      }
      throw new Error(detail);
    }
    return (await res.json()) as { access_token: string; user: AuthUser };
  },

  async me(): Promise<AuthUser> {
    const token = getAuthToken();
    if (!token) {
      throw new Error("Not authenticated");
    }
    const res = await fetch(`${API_BASE_URL}/api/v1/auth/me`, {
      headers: { Authorization: `Bearer ${token}` },
      cache: "no-store",
    });
    if (!res.ok) {
      throw new Error("Session expired");
    }
    return (await res.json()) as AuthUser;
  },
};
