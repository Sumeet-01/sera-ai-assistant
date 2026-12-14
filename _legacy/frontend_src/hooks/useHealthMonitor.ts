/**
 * S.E.R.A — useHealthMonitor hook
 * Subscribes to health_update WebSocket events and exposes the latest snapshot.
 */

"use client";
import { useEffect, useState } from "react";
import { getWSClient } from "@/lib/wsClient";

export interface HealthData {
  emotion: string;
  emotion_confidence: number;
  heart_rate: number;
  eye_fatigue: number;
  stress_level: number;
  speech_energy: string;
  face_detected: boolean;
  raw_emotions: Record<string, number>;
  timestamp: number;
}

const DEFAULT_HEALTH: HealthData = {
  emotion: "neutral",
  emotion_confidence: 0.5,
  heart_rate: 72,
  eye_fatigue: 3,
  stress_level: 2,
  speech_energy: "moderate",
  face_detected: false,
  raw_emotions: {},
  timestamp: Date.now(),
};

export function useHealthMonitor() {
  const [health, setHealth] = useState<HealthData>(DEFAULT_HEALTH);

  useEffect(() => {
    const client = getWSClient();
    const remove = client.on("health_update", (d) => {
      setHealth(d as HealthData);
    });
    return remove;
  }, []);

  return health;
}
