/**
 * S.E.R.A — WebSocket Client
 * Persistent, auto-reconnecting WebSocket connection to the Python backend.
 * Dispatches typed events to registered listeners.
 */

type EventType =
  | "token"
  | "response_done"
  | "audio"
  | "transcription"
  | "thinking"
  | "health_update"
  | "voice_changed"
  | "incoming_call"
  | "pong"
  | "error";

type Listener = (data: unknown) => void;

class SeraWSClient {
  private ws: WebSocket | null = null;
  private sessionId: string;
  private url: string;
  private listeners: Map<EventType, Set<Listener>> = new Map();
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private reconnectDelay = 2000;
  private maxDelay = 30_000;

  constructor(sessionId: string, baseUrl = "ws://localhost:8000") {
    this.sessionId = sessionId;
    this.url = `${baseUrl}/ws/${sessionId}`;
  }

  connect(): void {
    this.ws = new WebSocket(this.url);
    this.ws.binaryType = "arraybuffer";

    this.ws.onopen = () => {
      console.info("[S.E.R.A WS] Connected", this.sessionId);
      this.reconnectDelay = 2000;
    };

    this.ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data as string);
        const event = msg.event as EventType;
        const data  = msg.data;
        this.listeners.get(event)?.forEach((cb) => cb(data));
      } catch {
        /* ignore malformed */
      }
    };

    this.ws.onclose = () => {
      console.warn("[S.E.R.A WS] Disconnected — reconnecting in", this.reconnectDelay, "ms");
      this.scheduleReconnect();
    };

    this.ws.onerror = (e) => {
      console.error("[S.E.R.A WS] Error", e);
    };
  }

  private scheduleReconnect(): void {
    if (this.reconnectTimer) return;
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      this.reconnectDelay = Math.min(this.reconnectDelay * 2, this.maxDelay);
      this.connect();
    }, this.reconnectDelay);
  }

  send(type: string, payload: Record<string, unknown> = {}): void {
    if (this.ws?.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ type, ...payload }));
    }
  }

  on(event: EventType, cb: Listener): () => void {
    if (!this.listeners.has(event)) this.listeners.set(event, new Set());
    this.listeners.get(event)!.add(cb);
    return () => this.listeners.get(event)?.delete(cb);
  }

  sendChat(text: string, language: string, voice: string): void {
    this.send("chat", { text, language, voice });
  }

  sendVoiceInput(audioB64: string, language: string, voice: string): void {
    this.send("voice_input", { audio: audioB64, language, voice });
  }

  ping(): void {
    this.send("ping");
  }

  disconnect(): void {
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer);
    this.ws?.close();
  }
}

// Singleton — one connection per browser tab
let _client: SeraWSClient | null = null;

export function getWSClient(sessionId?: string): SeraWSClient {
  // Guard: WebSocket is browser-only — never run on the server
  if (typeof window === "undefined") {
    // Return a no-op stub during SSR so hooks can still call getWSClient safely
    return new SeraWSClient(sessionId || "ssr_session", "ws://localhost:8000");
  }
  if (!_client) {
    const id = sessionId || `session_${Math.random().toString(36).slice(2)}`;
    _client = new SeraWSClient(id);
    _client.connect();
  }
  return _client;
}

export type { EventType, Listener };
export { SeraWSClient };
