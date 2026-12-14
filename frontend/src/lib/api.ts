const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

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
  };

  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }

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

export const seraApi = {
  health: () => api("/health"),

  chat: (message: string, sessionId: string) =>
    api("/api/v1/chat", {
      method: "POST",
      body: { message, session_id: sessionId },
    }),

  getSessions: (token?: string) =>
    api("/api/v1/sessions", { token }),

  createSession: (token?: string) =>
    api("/api/v1/sessions", { method: "POST", token }),

  getMessages: (sessionId: string, token?: string) =>
    api(`/api/v1/sessions/${sessionId}/messages`, { token }),

  getMemoryFacts: (token?: string) =>
    api("/api/v1/memory/facts", { token }),

  searchMemory: (query: string, token?: string) =>
    api("/api/v1/memory/search", {
      method: "POST",
      body: { query, top_k: 10 },
      token,
    }),
};
