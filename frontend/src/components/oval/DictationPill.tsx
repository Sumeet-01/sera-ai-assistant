'use client';

/**
 * Hex-style top-centre pill: appears while listening/dictating with a
 * live dot-matrix waveform driven by the real mic level.
 * `levelRef` is fed by the voice hook (AnalyserNode RMS 0..1) — this
 * component only reads it in rAF and paints canvas dots, no re-renders.
 */
import { useEffect, useRef } from 'react';
import { motion, AnimatePresence } from 'framer-motion';

interface Props {
  visible: boolean;
  levelRef: React.RefObject<number>;
  tint?: string;
}

export default function DictationPill({ visible, levelRef, tint = '255,255,255' }: Props) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    let raf = 0;
    const draw = () => {
      raf = requestAnimationFrame(draw);
      const canvas = canvasRef.current;
      if (!canvas) return;
      const ctx = canvas.getContext('2d');
      if (!ctx) return;
      const w = canvas.width, h = canvas.height;
      ctx.clearRect(0, 0, w, h);
      const level = Math.min(1, Math.max(0.06, levelRef.current ?? 0));
      const cols = 17;
      const t = performance.now() / 180;
      ctx.fillStyle = `rgba(${tint},0.92)`;
      for (let i = 0; i < cols; i++) {
        const wave = 0.5 + 0.5 * Math.sin(t + i * 0.75);
        const amp = (0.25 + level * 0.95) * (0.45 + wave * 0.55);
        const dotH = 3 + amp * (h * 0.68);
        const x = 8 + i * ((w - 16) / (cols - 1));
        ctx.beginPath();
        ctx.roundRect(x - 1.4, (h - dotH) / 2, 2.8, dotH, 1.4);
        ctx.fill();
      }
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [levelRef, tint]);

  return (
    <AnimatePresence>
      {visible && (
        <motion.div
          initial={{ opacity: 0, y: -14, scale: 0.85, x: '-50%' }}
          animate={{ opacity: 1, y: 0, scale: 1, x: '-50%' }}
          exit={{ opacity: 0, y: -10, scale: 0.9, x: '-50%' }}
          transition={{ type: 'spring', stiffness: 420, damping: 30 }}
          style={{
            position: 'fixed', top: 14, left: '50%', transform: 'translateX(-50%)', zIndex: 60,
            width: 128, height: 30, borderRadius: 999,
            background: 'rgba(12,12,14,0.82)', backdropFilter: 'blur(18px)',
            border: '1px solid rgba(255,255,255,0.14)',
            boxShadow: '0 10px 36px rgba(0,0,0,0.55), inset 0 1px 0 rgba(255,255,255,0.08)',
            display: 'flex', alignItems: 'center', justifyContent: 'center',
          }}
          aria-hidden
        >
          <canvas ref={canvasRef} width={112} height={22} style={{ display: 'block' }} />
        </motion.div>
      )}
    </AnimatePresence>
  );
}
