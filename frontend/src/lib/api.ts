/**
 * S.E.R.A — Backend API client
 */

const BASE = process.env.NEXT_PUBLIC_BACKEND_URL || "http://localhost:8000";

export async function switchVoice(voice: "jarvis" | "edith" | "donna") {
  const res = await fetch(`${BASE}/api/voice/switch`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ voice }),
  });
  return res.json();
}

export async function switchLanguage(language: "english" | "hindi" | "hinglish") {
  const res = await fetch(`${BASE}/api/language/switch`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ language }),
  });
  return res.json();
}

export async function fetchHealthLatest() {
  const res = await fetch(`${BASE}/api/health/latest`);
  return res.json();
}

export async function fetchSystemMetrics() {
  const res = await fetch(`${BASE}/api/system/metrics`);
  return res.json();
}

export async function transcribeAudio(blob: Blob): Promise<{ text: string; language: string }> {
  const fd = new FormData();
  fd.append("file", blob, "audio.webm");
  const res = await fetch(`${BASE}/api/audio/transcribe`, { method: "POST", body: fd });
  return res.json();
}

export async function speakText(text: string, voice: string): Promise<ArrayBuffer> {
  const res = await fetch(`${BASE}/api/audio/speak/wav`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message: text, voice }),
  });
  return res.arrayBuffer();
}
