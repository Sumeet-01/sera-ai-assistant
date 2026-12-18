import { useState, useEffect, useRef, useCallback } from 'react';

export interface Message {
  id: string;
  role: 'user' | 'assistant';
  content: string;
}

export function useDonnaSocket(url: string, sessionId: string) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [isConnected, setIsConnected] = useState(false);
  const [isTyping, setIsTyping] = useState(false);
  const wsRef = useRef<WebSocket | null>(null);
  const streamingIdRef = useRef<string | null>(null);

  useEffect(() => {
    let cancelled = false;

    const connect = () => {
      if (cancelled) return;
      try {
        const ws = new WebSocket(url);
        wsRef.current = ws;

        ws.onopen = () => setIsConnected(true);
        ws.onclose = () => {
          setIsConnected(false);
          if (!cancelled) setTimeout(connect, 3000); // Auto-reconnect
        };
        ws.onerror = (e) => {
          console.error("WebSocket error:", e);
          ws.close();
        };

        ws.onmessage = (event) => {
          const data = JSON.parse(event.data);

          if (data.event === 'thinking' || data.event === 'executing') {
            setIsTyping(true);
          } else if (data.event === 'token') {
            setIsTyping(true);
            const sid = streamingIdRef.current;
            setMessages(prev => {
              if (sid) {
                return prev.map(m => m.id === sid
                  ? { ...m, content: m.content + data.data }
                  : m);
              }
              const id = Date.now().toString();
              streamingIdRef.current = id;
              return [...prev, { id, role: 'assistant', content: data.data }];
            });
          } else if (data.event === 'response_done') {
            setIsTyping(false);
            const sid = streamingIdRef.current;
            streamingIdRef.current = null;
            setMessages(prev => {
              if (sid && prev.some(m => m.id === sid)) {
                // Finalize the streamed bubble with the authoritative text.
                return prev.map(m => m.id === sid
                  ? { ...m, content: data.data }
                  : m);
              }
              return [...prev, {
                id: Date.now().toString(),
                role: 'assistant',
                content: data.data,
              }];
            });
          }
          // emotion_update / gesture_hint / approval_* are web-avatar
          // concerns; mobile simply renders the text reply.
        };
      } catch (err) {
        if (!cancelled) setTimeout(connect, 3000);
      }
    };

    connect();

    return () => {
      cancelled = true;
      if (wsRef.current) wsRef.current.close();
    };
  }, [url]);

  const sendMessage = useCallback((text: string) => {
    if (!text.trim()) return;

    setMessages(prev => [...prev, {
      id: Date.now().toString(),
      role: 'user',
      content: text,
    }]);

    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({
        type: 'chat',
        text: text,
        session_id: sessionId,
      }));
    }
  }, [sessionId]);

  return { messages, isConnected, isTyping, sendMessage };
}
