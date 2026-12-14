/**
 * S.E.R.A — useWebSocket hook
 * Manages the singleton WS connection and vends typed event subscriptions.
 */

"use client";
import { useEffect, useRef, useState, useCallback } from "react";
import { getWSClient, type EventType } from "@/lib/wsClient";

export interface SeraMessage {
  role: "user" | "assistant";
  content: string;
}

export function useWebSocket(sessionId: string) {
  const [connected, setConnected] = useState(false);
  const [messages, setMessages] = useState<SeraMessage[]>([]);
  const [streamBuffer, setStreamBuffer] = useState("");
  const [isThinking, setIsThinking] = useState(false);
  const [audioB64, setAudioB64] = useState<string | null>(null);
  const [transcription, setTranscription] = useState("");
  const clientRef = useRef(getWSClient(sessionId));

  useEffect(() => {
    const client = clientRef.current;

    const removers = [
      client.on("token", (d) => {
        setIsThinking(false);
        setStreamBuffer((prev) => prev + (d as string));
      }),
      client.on("response_done", (d) => {
        const text = d as string;
        setStreamBuffer("");
        setMessages((prev) => [...prev, { role: "assistant", content: text }]);
      }),
      client.on("audio", (d) => {
        setAudioB64(d as string);
      }),
      client.on("transcription", (d) => {
        const t = d as string;
        setTranscription(t);
        setMessages((prev) => [...prev, { role: "user", content: t }]);
      }),
      client.on("thinking", () => setIsThinking(true)),
      client.on("pong",    () => setConnected(true)),
    ];

    // Ping to confirm connection
    const pingInterval = setInterval(() => client.ping(), 15_000);
    client.ping();

    return () => {
      removers.forEach((r) => r());
      clearInterval(pingInterval);
    };
  }, []);

  const sendText = useCallback(
    (text: string, language: string, voice: string) => {
      setMessages((prev) => [...prev, { role: "user", content: text }]);
      setIsThinking(true);
      clientRef.current.sendChat(text, language, voice);
    },
    []
  );

  const sendAudio = useCallback(
    (audioB64: string, language: string, voice: string) => {
      setIsThinking(true);
      clientRef.current.sendVoiceInput(audioB64, language, voice);
    },
    []
  );

  return {
    connected,
    messages,
    streamBuffer,
    isThinking,
    audioB64,
    setAudioB64,
    transcription,
    sendText,
    sendAudio,
    client: clientRef.current,
  };
}
