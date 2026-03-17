/**
 * S.E.R.A — useAudioCapture hook
 * Records microphone audio via MediaRecorder (WebM/Opus),
 * converts to base64 when recording stops.
 */

"use client";
import { useRef, useState, useCallback } from "react";

export function useAudioCapture() {
  const [recording, setRecording] = useState(false);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef   = useRef<Blob[]>([]);

  const start = useCallback(async (): Promise<void> => {
    if (recording) return;
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const recorder = new MediaRecorder(stream, { mimeType: "audio/webm;codecs=opus" });
    chunksRef.current = [];
    recorder.ondataavailable = (e) => {
      if (e.data.size > 0) chunksRef.current.push(e.data);
    };
    recorder.start(100);
    recorderRef.current = recorder;
    setRecording(true);
  }, [recording]);

  const stop = useCallback((): Promise<string> => {
    return new Promise((resolve) => {
      const recorder = recorderRef.current;
      if (!recorder) { resolve(""); return; }
      recorder.onstop = async () => {
        const blob = new Blob(chunksRef.current, { type: "audio/webm" });
        const buf  = await blob.arrayBuffer();
        const b64  = btoa(String.fromCharCode(...new Uint8Array(buf)));
        // Stop tracks
        recorder.stream.getTracks().forEach((t) => t.stop());
        setRecording(false);
        resolve(b64);
      };
      recorder.stop();
    });
  }, []);

  return { recording, start, stop };
}
