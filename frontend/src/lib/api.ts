export const API_BASE = process.env.NEXT_PUBLIC_API_BASE || "/api/v1";
const SESSION_EXPIRED_EVENT = "agrodairy:session-expired";

let refreshInFlight: Promise<boolean> | null = null;

export function onSessionExpired(handler: () => void): () => void {
  if (typeof window === "undefined") return () => {};
  const listener = () => handler();
  window.addEventListener(SESSION_EXPIRED_EVENT, listener);
  return () => window.removeEventListener(SESSION_EXPIRED_EVENT, listener);
}

function emitSessionExpired(): void {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent(SESSION_EXPIRED_EVENT));
  }
}

function readCookie(name: string): string | null {
  if (typeof document === "undefined") return null;
  const match = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : null;
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function rawFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  const method = (init.method || "GET").toUpperCase();
  if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
    const csrf = readCookie("csrf_token");
    if (csrf) {
      headers.set("X-CSRF-Token", csrf);
    }
  }
  return fetch(`${API_BASE}${path}`, {
    ...init,
    headers,
    credentials: "include",
  });
}

async function refreshSessionLocked(): Promise<boolean> {
  if (!refreshInFlight) {
    refreshInFlight = rawFetch("/auth/refresh", { method: "POST" })
      .then((res) => res.ok)
      .catch(() => false)
      .finally(() => {
        refreshInFlight = null;
      });
  }
  return refreshInFlight;
}

export async function apiRequest<T>(path: string, init: RequestInit = {}, retryRefresh = true): Promise<T> {
  let res = await rawFetch(path, init);

  if (res.status === 401 && retryRefresh && !path.startsWith("/auth/login") && !path.startsWith("/auth/refresh")) {
    const refreshed = await refreshSessionLocked();
    if (refreshed) {
      res = await rawFetch(path, init);
    }
  }

  if (!res.ok) {
    if (
      res.status === 401 &&
      !path.startsWith("/auth/login") &&
      !path.startsWith("/auth/refresh") &&
      !path.startsWith("/auth/me") &&
      !path.startsWith("/transfers/share/")
    ) {
      emitSessionExpired();
    }
    let detail = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      if (data?.detail) detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    } catch {
      // ignore non-json errors
    }
    throw new ApiError(res.status, detail);
  }

  if (res.status === 204) {
    return undefined as T;
  }
  return (await res.json()) as T;
}

export function documentDownloadUrl(documentId: string): string {
  return `${API_BASE}/documents/${encodeURIComponent(documentId)}/download`;
}

export function documentPreviewImageUrl(documentId: string, page: number): string {
  return `${API_BASE}/documents/${encodeURIComponent(documentId)}/preview-image?page=${page}`;
}

export function editorPageImageUrl(sessionId: string, page: number, scale = 1.4): string {
  return `${API_BASE}/tools/editor/session/${encodeURIComponent(sessionId)}/page/${page}?scale=${scale}`;
}

export function auditLogDownloadUrl(day: string): string {
  return `${API_BASE}/admin/logs/${encodeURIComponent(day)}/download`;
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

export function uploadWithProgress<T>(
  path: string,
  formData: FormData,
  onProgress: (pct: number) => void
): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_BASE}${path}`, true);
    xhr.withCredentials = true;
    const csrf = readCookie("csrf_token");
    if (csrf) {
      xhr.setRequestHeader("X-CSRF-Token", csrf);
    }
    xhr.upload.onprogress = (evt) => {
      if (evt.lengthComputable && evt.total > 0) {
        onProgress(Math.min(100, Math.round((evt.loaded / evt.total) * 100)));
      }
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(JSON.parse(xhr.responseText) as T);
        } catch {
          reject(new ApiError(xhr.status, "Invalid response"));
        }
      } else {
        let detail = `HTTP ${xhr.status}`;
        try {
          const parsed = JSON.parse(xhr.responseText);
          if (parsed?.detail) detail = String(parsed.detail);
        } catch {
          // ignore
        }
        reject(new ApiError(xhr.status, detail));
      }
    };
    xhr.onerror = () => reject(new ApiError(0, "Network error during upload"));
    xhr.send(formData);
  });
}

export function transferDownloadUrl(shareToken: string): string {
  return `${API_BASE}/transfers/share/${encodeURIComponent(shareToken)}/download`;
}

export function directTransferDownloadUrl(transferId: string): string {
  return `${API_BASE}/transfers/direct/${encodeURIComponent(transferId)}/download`;
}
