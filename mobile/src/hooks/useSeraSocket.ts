import { useState, useEffect, useRef, useCallback } from 'react';

export interface Message {
  id: string;
  role: 'user' | 'assistant';
  content: string;
}

export function useSeraSocket(url: string) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [isConnected, setIsConnected] = useState(false);
  const [isTyping, setIsTyping] = useState(false);
  const wsRef = useRef<WebSocket | null>(null);

  useEffect(() => {
    const connect = () => {
      try {
        const ws = new WebSocket(url);
        wsRef.current = ws;

        ws.onopen = () => setIsConnected(true);
        ws.onclose = () => {
          setIsConnected(false);
          setTimeout(connect, 3000); // Auto-reconnect
        };
        ws.onerror = (e) => {
          console.error("WebSocket error:", e);
          ws.close();
        };

        ws.onmessage = (event) => {
          const data = JSON.parse(event.data);
          
          if (data.event === 'thinking') {
            setIsTyping(true);
          } else if (data.event === 'response_done') {
            setIsTyping(false);
            setMessages(prev => [...prev, {
              id: Date.now().toString(),
              role: 'assistant',
              content: data.data
            }]);
          }
        };
      } catch (err) {
        setTimeout(connect, 3000);
      }
    };

    connect();

    return () => {
      if (wsRef.current) wsRef.current.close();
    };
  }, [url]);

  const sendMessage = useCallback((text: string) => {
    if (!text.trim() || !wsRef.current) return;
    
    setMessages(prev => [...prev, {
      id: Date.now().toString(),
      role: 'user',
      content: text
    }]);

    wsRef.current.send(JSON.stringify({
      type: 'chat',
      text: text,
      session_id: "mobile-user-session"
    }));
  }, []);

  return { messages, isConnected, isTyping, sendMessage };
}
