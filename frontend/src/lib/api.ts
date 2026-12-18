const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export const TOKEN_STORAGE_KEY = "donna_api_token";
export const MODE_STORAGE_KEY = "donna_execution_mode";

/**
 * Optional shared API token. Resolution order:
 * 1. token saved on the Access (/login) page — localStorage
 * 2. NEXT_PUBLIC_DONNA_API_TOKEN env (build-time)
 * Empty in default local dev mode, where the backend runs with no
 * authentication on loopback (see DONNA_API_TOKEN in backend config).
 */
export function getApiToken(): string {
  try {
    const saved = window.localStorage.getItem(TOKEN_STORAGE_KEY);
    if (saved) return saved;
  } catch {
    /* localStorage unavailable (SSR/private mode) */
  }
  return process.env.NEXT_PUBLIC_DONNA_API_TOKEN || "";
}

export function authHeaders(): Record<string, string> {
  const token = getApiToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

interface ApiOptions {
  method?: string;
  body?: Record<string, unknown>;
  token?: string;
}

export async function api<T = Record<string, unknown>>(
  path: string,
  options: ApiOptions = {}
): Promise<T> {
  const { method = "GET", body, token } = options;

  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(token ? { Authorization: `Bearer ${token}` } : authHeaders()),
  };

  const res = await fetch(`${API_URL}${path}`, {
    method,
    headers,
    body: body ? JSON.stringify(body) : undefined,
  });

  if (!res.ok) {
    const error = await res.json().catch(() => ({ message: "Request failed" }));
    throw new Error(error.detail || error.message || `HTTP ${res.status}`);
  }

  return res.json();
}

export interface MemoryFactRow {
  id: string;
  category: string;
  content: string;
  confidence?: number;
  created_at?: string;
}

export interface AutomationTaskRow {
  id: string;
  title: string;
  status: string;
  plan?: Record<string, unknown> | null;
  result?: Record<string, unknown> | null;
  error?: string | null;
  requires_approval?: boolean;
  created_at?: string;
}

export const donnaApi = {
  health: () => api("/health"),

  chat: (message: string, sessionId: string) =>
    api("/api/v1/chat", {
      method: "POST",
      body: { message, session_id: sessionId },
    }),

  getSessions: (token?: string) =>
    api<{ sessions: { id: string; title?: string; updated_at?: string }[] }>(
      "/api/v1/sessions", { token },
    ),

  createSession: (token?: string) =>
    api("/api/v1/sessions", { method: "POST", token }),

  getMessages: (sessionId: string, token?: string) =>
    api<{ messages: { role: string; content: string; metadata?: Record<string, unknown>; created_at?: string }[] }>(
      `/api/v1/sessions/${sessionId}/messages`, { token },
    ),

  getMemoryFacts: (token?: string) =>
    api<{ facts: MemoryFactRow[]; count: number }>("/api/v1/memory/facts", { token }),

  createMemoryFact: (category: string, content: string, token?: string) =>
    api<{ fact: MemoryFactRow }>("/api/v1/memory/facts", {
      method: "POST",
      body: { category, content },
      token,
    }),

  deleteMemoryFact: (factId: string, token?: string) =>
    api<{ deleted: boolean }>(`/api/v1/memory/facts/${factId}`, {
      method: "DELETE",
      token,
    }),

  searchMemory: (query: string, token?: string) =>
    api<{ results: MemoryFactRow[] }>("/api/v1/memory/search", {
      method: "POST",
      body: { query, top_k: 10 },
      token,
    }),

  getTasks: (token?: string) =>
    api<{ tasks: AutomationTaskRow[] }>("/api/v1/automation/tasks", { token }),

  createTask: (title: string, plan: Record<string, unknown>, token?: string) =>
    api<{ task: AutomationTaskRow }>("/api/v1/automation/tasks", {
      method: "POST",
      body: { title, plan, requires_approval: false },
      token,
    }),

  approveTask: (taskId: string, token?: string) =>
    api(`/api/v1/automation/tasks/${taskId}/approve`, { method: "POST", token }),

  cancelTask: (taskId: string, token?: string) =>
    api(`/api/v1/automation/tasks/${taskId}/cancel`, { method: "POST", token }),
};
