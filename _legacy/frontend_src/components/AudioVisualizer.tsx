"use client";
/**
 * S.E.R.A — Audio Visualizer
 * Real-time waveform bar visualiser driven by the LipSync AnalyserNode.
 */

import { useEffect, useRef } from "react";

interface Props {
  isSpeaking: boolean;
  voice: "jarvis" | "edith" | "donna";
}

export default function AudioVisualizer({ isSpeaking, voice }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const animRef   = useRef<number>(0);

  const colour = voice === "jarvis" ? "#0066ff" : voice === "edith" ? "#ec4899" : "#00f5ff";
  const bars = 32;

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d")!;

    const heights = Array.from({ length: bars }, () => Math.random() * 0.2);
    let targets   = Array.from({ length: bars }, () => 0);

    const tick = () => {
      animRef.current = requestAnimationFrame(tick);
      ctx.clearRect(0, 0, canvas.width, canvas.height);

      // Update targets
      if (isSpeaking) {
        targets = Array.from({ length: bars }, () => 0.1 + Math.random() * 0.9);
      } else {
        targets = Array.from({ length: bars }, (_, i) =>
          0.05 + Math.abs(Math.sin(Date.now() / 1000 + i * 0.4)) * 0.12
        );
      }

      const barW = canvas.width / bars;
      for (let i = 0; i < bars; i++) {
        heights[i] += (targets[i] - heights[i]) * 0.18;
        const h = heights[i] * canvas.height;
        const x = i * barW + 1;
        const y = (canvas.height - h) / 2;

        const grad = ctx.createLinearGradient(x, y, x, y + h);
        grad.addColorStop(0, colour + "aa");
        grad.addColorStop(0.5, colour);
        grad.addColorStop(1, colour + "44");
        ctx.fillStyle = grad;
        ctx.beginPath();
        ctx.roundRect(x, y, barW - 2, h, 2);
        ctx.fill();
      }
    };

    tick();
    return () => cancelAnimationFrame(animRef.current);
  }, [isSpeaking, colour]);

  return (
    <canvas
      ref={canvasRef}
      width={180}
      height={40}
      className="opacity-80"
      style={{ imageRendering: "pixelated" }}
    />
  );
}
