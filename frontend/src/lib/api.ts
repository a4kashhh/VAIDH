export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export const WS_BASE =
  process.env.NEXT_PUBLIC_WS_URL || "ws://localhost:8000";

export function getStoredToken(): string {
  if (typeof window === "undefined") return "";
  return localStorage.getItem("vaidh_token") || "";
}

export function setStoredToken(token: string): void {
  if (typeof window === "undefined") return;
  if (token) {
    localStorage.setItem("vaidh_token", token);
  } else {
    localStorage.removeItem("vaidh_token");
  }
}

export async function apiFetch<T = any>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const token = getStoredToken();
  const headers = new Headers(options.headers || {});
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (
    options.body &&
    !(options.body instanceof FormData) &&
    !headers.has("Content-Type")
  ) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });

  if (!res.ok) {
    let detail: any = res.statusText;
    try {
      const data = await res.json();
      detail = data.detail || data;
    } catch {
      // ignore
    }
    const err: any = new Error(
      typeof detail === "string"
        ? detail
        : detail?.message || JSON.stringify(detail)
    );
    err.status = res.status;
    err.detail = detail;
    throw err;
  }

  const ct = res.headers.get("content-type") || "";
  if (ct.includes("application/json")) {
    return res.json();
  }
  return res as unknown as T;
}
