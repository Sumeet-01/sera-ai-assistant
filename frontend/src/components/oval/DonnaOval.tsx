'use client';

/**
 * DONNA oval — glossy black vertical-oval character (Hex reference).
 *
 * DOM/CSS body (layered gradients for the wet-gel specular highlight +
 * rim light) with a framer-motion face. A single rAF loop drives, via
 * refs only (zero React re-renders per frame):
 *   - pupil gaze (camera face centre when available, else cursor, lerped)
 *   - irregular blinking (eyes squash shut ~120ms every 2–6s)
 *   - speaking mouth openness from the real viseme timeline
 *     (avatarStore mouthCues + audioStartedAt via opennessAt)
 *   - idle breathing (±0.5%, disabled under prefers-reduced-motion)
 * State-driven face shapes (brows/mouth curve/rim tint) are framer-motion
 * springs keyed off behaviorStore.state.
 */
import { useEffect, useRef, useState } from 'react';
import { motion } from 'framer-motion';
import { useBehaviorStore, type DonnaState } from '@/store/behaviorStore';
import { useAvatarStore, opennessAt } from '@/store/avatarStore';

interface FacePose {
  browY: number; browRotL: number; browRotR: number;
  eyeY: number; eyeSquash: number; // scaleY multiplier for narrowed eyes
  mouthCurve: number; // 0 flat … 1 smile (border radius trick via scaleX below)
  mouthH: number;
  rim: string; rimOpacity: number;
  pupilDX: number; pupilDY: number; // state-imposed gaze bias (-1..1)
}

const POSES: Record<DonnaState, FacePose> = {
  IDLE:        { browY: 0,  browRotL: 0,   browRotR: 0,   eyeY: 0,  eyeSquash: 1,    mouthCurve: 1,   mouthH: 18, rim: '129,140,160',  rimOpacity: 0.16, pupilDX: 0,    pupilDY: 0 },
  INTERRUPTED: { browY: -3, browRotL: 3,   browRotR: -3,  eyeY: 0,  eyeSquash: 1.05, mouthCurve: 0.1, mouthH: 6,  rim: '168,230,255',  rimOpacity: 0.3,  pupilDX: 0,    pupilDY: 0 },
  LISTENING:   { browY: -4, browRotL: -4,  browRotR: 4,   eyeY: 0,  eyeSquash: 1.06, mouthCurve: 0.35, mouthH: 9,  rim: '180,220,255',  rimOpacity: 0.34, pupilDX: 0,    pupilDY: 0 },
  THINKING:    { browY: -1, browRotL: 6,   browRotR: -6,  eyeY: -3, eyeSquash: 0.94, mouthCurve: 0,   mouthH: 3,  rim: '196,181,253',  rimOpacity: 0.26, pupilDX: -0.8, pupilDY: -0.7 },
  SPEAKING:    { browY: -2, browRotL: -3,  browRotR: 3,   eyeY: 0,  eyeSquash: 1,    mouthCurve: 0.7, mouthH: 12,  rim: '168,230,255',  rimOpacity: 0.32, pupilDX: 0,    pupilDY: 0 },
  EXECUTING:   { browY: 0,  browRotL: 3,   browRotR: -3,  eyeY: 2,  eyeSquash: 0.96, mouthCurve: 0.25, mouthH: 7,  rim: '252,211,106',  rimOpacity: 0.26, pupilDX: 0.6,  pupilDY: 0.7 },
  WARNING:     { browY: -1, browRotL: -7,  browRotR: 7,   eyeY: 1,  eyeSquash: 0.95, mouthCurve: -0.25, mouthH: 7,  rim: '248,180,113',  rimOpacity: 0.3,  pupilDX: 0,    pupilDY: 0 },
  SLEEPING:    { browY: -1, browRotL: 0,   browRotR: 0,   eyeY: 3,  eyeSquash: 0.16, mouthCurve: 0.4, mouthH: 11, rim: '100,116,139',  rimOpacity: 0.08, pupilDX: 0,    pupilDY: 0.4 },
  LOCKED:      { browY: -1, browRotL: 0,   browRotR: 0,   eyeY: 3,  eyeSquash: 0.18, mouthCurve: 0.4, mouthH: 11, rim: '140,160,190',  rimOpacity: 0.12, pupilDX: 0,    pupilDY: 0.4 },
  UNRECOGNIZED:{ browY: -3, browRotL: -9,  browRotR: 9,   eyeY: 1,  eyeSquash: 1.0,  mouthCurve: 0.15, mouthH: 8,  rim: '150,170,200',  rimOpacity: 0.18, pupilDX: 0,    pupilDY: -0.2 },
  ENROLLING:   { browY: -3, browRotL: -3,  browRotR: 3,   eyeY: 0,  eyeSquash: 1,    mouthCurve: 0.8, mouthH: 14,  rim: '168,230,255',  rimOpacity: 0.3,  pupilDX: 0,    pupilDY: 0 },
};

const spring = { type: 'spring' as const, stiffness: 260, damping: 26, mass: 0.9 };

/** Personality expression overlay (spec §25): backend emotion/gesture
 *  events arrive as `donna-gesture` window events (dispatched by
 *  useDonnaVoice). They previously had NO listener — the oval only
 *  ever showed the behaviorStore state pose. Map them to a temporary
 *  pose overlay: JOY/WARM → slight smile (playful/supportive only),
 *  CONCERN → composed WARNING brow, THINKING → THINKING gaze.
 *  Never overrides LOCKED/SLEEPING/UNRECOGNIZED/ENROLLING, and never
 *  interrupts listening/speaking mechanics (mouth openness still
 *  comes from the viseme timeline in the rAF loop). */
const EMOTION_POSE_OVERRIDES: Record<string, FacePose> = {
  JOY: { ...POSES.IDLE, mouthCurve: 1, mouthH: 20 },
  JOY_LIFT: { ...POSES.IDLE, mouthCurve: 1, mouthH: 20 },
  WARM: { ...POSES.IDLE, mouthCurve: 0.85, mouthH: 15 },
  IDLE_NOD: { ...POSES.IDLE, mouthCurve: 0.85, mouthH: 15 },
  CONCERN: POSES.WARNING,
  CONCERN_LEAN: POSES.WARNING,
  THINKING: POSES.THINKING,
  THINK_TILT: POSES.THINKING,
};
const OVERLAY_MS = 3000;
const OVERLAY_BLOCKED_STATES: DonnaState[] = ['LOCKED', 'SLEEPING', 'UNRECOGNIZED', 'ENROLLING', 'INTERRUPTED'];

interface Props {
  onTap?: () => void;
  onHoldStart?: () => void;
  onHoldEnd?: () => void;
  interactive?: boolean;
  size?: number; // oval height in px (width derives 1:1.3)
}

export default function DonnaOval({ onTap, onHoldStart, onHoldEnd, interactive = true, size = 380 }: Props) {
  const state = useBehaviorStore((s) => s.state);
  const [emotionPose, setEmotionPose] = useState<FacePose | null>(null);
  const emotionPoseRef = useRef<FacePose | null>(null);
  const emotionTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    const onGesture = (e: Event) => {
      const g = (e as CustomEvent<{ gesture?: string }>).detail?.gesture;
      if (!g) return;
      const override = EMOTION_POSE_OVERRIDES[g];
      if (!override) return;
      if (OVERLAY_BLOCKED_STATES.includes(useBehaviorStore.getState().state)) return;
      emotionPoseRef.current = override;
      setEmotionPose(override);
      if (emotionTimerRef.current) clearTimeout(emotionTimerRef.current);
      emotionTimerRef.current = setTimeout(() => {
        emotionPoseRef.current = null;
        setEmotionPose(null);
      }, OVERLAY_MS);
    };
    window.addEventListener('donna-gesture', onGesture);
    return () => {
      window.removeEventListener('donna-gesture', onGesture);
      if (emotionTimerRef.current) clearTimeout(emotionTimerRef.current);
    };
  }, []);

  const blocked = OVERLAY_BLOCKED_STATES.includes(state);
  const pose = (!blocked && emotionPose) ? emotionPose : (POSES[state] ?? POSES.IDLE);

  const bodyRef = useRef<HTMLDivElement | null>(null);
  const pupilLRef = useRef<HTMLDivElement | null>(null);
  const pupilRRef = useRef<HTMLDivElement | null>(null);
  const blinkLRef = useRef<HTMLDivElement | null>(null);
  const blinkRRef = useRef<HTMLDivElement | null>(null);
  const mouthRef = useRef<HTMLDivElement | null>(null);
  const holdTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const heldRef = useRef(false);

  // ── rAF loop: gaze + blink + breathing + speech mouth (refs only) ──
  useEffect(() => {
    let raf = 0;
    let gazeX = 0, gazeY = 0;
    let nextBlink = performance.now() + 1800 + Math.random() * 2500;
    let blinkStart = 0;
    let mouthSmooth = 0;
    let nextSaccade = performance.now() + 2500;
    let saccade: { dx: number; dy: number; until: number } | null = null;
    const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

    const cursor = { x: 0, y: 0 };
    const onMouse = (e: MouseEvent) => {
      cursor.x = (e.clientX / window.innerWidth - 0.5) * 2;
      cursor.y = (e.clientY / window.innerHeight - 0.5) * 2;
    };
    window.addEventListener('mousemove', onMouse, { passive: true });

    const loop = (now: number) => {
      raf = requestAnimationFrame(loop);
      const store = useBehaviorStore.getState();
      const st = store.state;
      const basePose = POSES[st] ?? POSES.IDLE;
      const p = (!OVERLAY_BLOCKED_STATES.includes(st) && emotionPoseRef.current)
        ? emotionPoseRef.current : basePose;

      // gaze: face centre (camera) wins when a face was recently tracked,
      // else cursor; state bias (thinking glance etc.) added on top.
      const faceGaze = store.gaze;
      const faceFresh = store.ownerStatus === 'recognized' || store.ownerStatus === 'unrecognized' || store.ownerStatus === 'enrolling' || store.ownerStatus === 'verifying';
      const baseX = faceFresh ? faceGaze.x : cursor.x;
      const baseY = faceFresh ? faceGaze.y : cursor.y;
      let tx = Math.max(-1, Math.min(1, baseX * 0.7 + p.pupilDX));
      let ty = Math.max(-1, Math.min(1, baseY * 0.55 + p.pupilDY));
      if (!reduced && st === 'IDLE') {
        if (now >= nextSaccade) {
          saccade = { dx: (Math.random() * 2 - 1) * 0.55, dy: (Math.random() * 2 - 1) * 0.35, until: now + 500 + Math.random() * 500 };
          nextSaccade = now + 2600 + Math.random() * 3500;
        }
        if (saccade && now < saccade.until) { tx += saccade.dx; ty += saccade.dy; }
        else if (saccade) saccade = null;
      }
      gazeX += (tx - gazeX) * 0.08;
      gazeY += (ty - gazeY) * 0.08;
      const px = gazeX * 7, py = gazeY * 5;
      if (pupilLRef.current) pupilLRef.current.style.transform = `translate(${px}px, ${py}px)`;
      if (pupilRRef.current) pupilRRef.current.style.transform = `translate(${px}px, ${py}px)`;

      // blink scheduler — slower/deeper than a flap, occasional double-blink
      let squash = p.eyeSquash;
      if (!reduced && st !== 'SLEEPING' && st !== 'LOCKED') {
        if (now >= nextBlink && !blinkStart) blinkStart = now;
        if (blinkStart) {
          const t = (now - blinkStart) / 190;
          if (t >= 1) {
            blinkStart = 0;
            nextBlink = now + (Math.random() < 0.22 ? 300 + Math.random() * 250 : 2200 + Math.random() * 3800);
          } else squash = p.eyeSquash * (1 - Math.sin(Math.min(1, t) * Math.PI) * 0.95);
        }
      }
      if (blinkLRef.current) blinkLRef.current.style.transform = `scaleY(${squash})`;
      if (blinkRRef.current) blinkRRef.current.style.transform = `scaleY(${squash})`;

      // speech mouth from the real viseme timeline
      let open = 0;
      if (st === 'SPEAKING') {
        const av = useAvatarStore.getState();
        if (av.audioStartedAt !== null && av.mouthCues.length) {
          const t = (performance.now() - av.audioStartedAt) / 1000;
          open = opennessAt(av.mouthCues, t);
        }
      }
      mouthSmooth += (open - mouthSmooth) * 0.45;
      if (mouthRef.current) {
        const idleSmile = st === 'IDLE' && !reduced ? 1 + Math.sin(now / 3000) * 0.05 : 1;
        mouthRef.current.style.transform = `scaleY(${1 + mouthSmooth * 2.6}) scaleX(${(1 + mouthSmooth * 0.5) * idleSmile})`;
        mouthRef.current.style.opacity = st === 'SPEAKING' ? '1' : '0.92';
      }

      // breathing + subtle press lean
      if (bodyRef.current) {
        const breathe = reduced ? 1 : 1 + Math.sin(now / 2600) * 0.006;
        bodyRef.current.style.transform = `scale(${breathe})`;
      }
    };
    raf = requestAnimationFrame(loop);
    return () => { cancelAnimationFrame(raf); window.removeEventListener('mousemove', onMouse); };
  }, []);

  const poseNow = pose;
  const eyesClosed = state === 'LOCKED' || state === 'SLEEPING';
  const w = Math.round(size / 1.3);

  const pressStart = () => {
    if (!interactive) return;
    heldRef.current = false;
    holdTimerRef.current = setTimeout(() => { heldRef.current = true; onHoldStart?.(); }, 220);
  };
  const pressEnd = () => {
    if (holdTimerRef.current) clearTimeout(holdTimerRef.current);
    if (!interactive) return;
    if (heldRef.current) { onHoldEnd?.(); heldRef.current = false; }
    else onTap?.();
  };

  return (
    <div
      role={interactive ? 'button' : undefined}
      aria-label={interactive ? 'DONNA se baat karo (tap), ya hold karke bolo' : undefined}
      tabIndex={interactive ? 0 : undefined}
      onPointerDown={pressStart}
      onPointerUp={pressEnd}
      onKeyDown={(e) => { if (interactive && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); onTap?.(); } }}
      className={interactive ? 'cursor-pointer select-none outline-none focus-visible:ring-2 focus-visible:ring-white/40 rounded-[50%]' : 'select-none'}
      style={{ width: w, height: size, position: 'relative', WebkitTapHighlightColor: 'transparent' }}
    >
      {/* rim / state glow behind the body */}
      <motion.div
        aria-hidden
        animate={{ opacity: poseNow.rimOpacity }}
        transition={spring}
        style={{
          position: 'absolute', inset: '-14%', borderRadius: '50%', pointerEvents: 'none',
          background: `radial-gradient(ellipse at 50% 45%, rgba(${poseNow.rim},0.55) 0%, rgba(${poseNow.rim},0.12) 45%, transparent 72%)`,
          filter: 'blur(6px)',
        }}
      />
      {/* body */}
      <div ref={bodyRef} style={{ width: '100%', height: '100%', willChange: 'transform' }}>
        <div
          style={{
            width: '100%', height: '100%', borderRadius: '50% / 50%', position: 'relative', overflow: 'hidden',
            background: [
              'radial-gradient(ellipse 55% 32% at 30% 14%, rgba(255,255,255,0.32) 0%, rgba(255,255,255,0.10) 38%, transparent 62%)',
              'radial-gradient(ellipse 80% 55% at 50% 118%, rgba(255,255,255,0.10) 0%, transparent 55%)',
              'linear-gradient(158deg, #232329 0%, #0b0b0d 34%, #050506 62%, #101014 88%, #000000 100%)',
            ].join(','),
            boxShadow: [
              'inset 0 0 0 1px rgba(255,255,255,0.10)',
              'inset -22px -30px 55px rgba(255,255,255,0.07)',
              'inset 16px 20px 45px rgba(255,255,255,0.08)',
              'inset 0 -34px 60px rgba(0,0,0,0.85)',
              '0 34px 90px rgba(0,0,0,0.95)',
            ].join(','),
          }}
        >
          {/* specular highlight streak (top-left, like the reference) */}
          <div
            aria-hidden
            style={{
              position: 'absolute', top: '2%', left: '8%', width: '17%', height: '40%',
              borderRadius: '50%', transform: 'rotate(-32deg)', pointerEvents: 'none',
              background: 'linear-gradient(100deg, rgba(255,255,255,0.95) 0%, rgba(255,255,255,0.30) 40%, transparent 70%)',
              filter: 'blur(2px)', opacity: 0.5,
            }}
          />
          {/* soft secondary sheen right edge */}
          <div
            aria-hidden
            style={{
              position: 'absolute', top: '18%', right: '2%', width: '16%', height: '52%',
              borderRadius: '50%', pointerEvents: 'none',
              background: 'linear-gradient(270deg, rgba(255,255,255,0.16), transparent 70%)',
              filter: 'blur(3px)',
            }}
          />

          {/* face */}
          <div style={{ position: 'absolute', inset: 0 }}>
            {/* brows */}
            <motion.div
              animate={{ y: pose.browY, rotate: pose.browRotL }}
              transition={spring}
              style={{ position: 'absolute', top: '30%', left: '28.5%', width: '15%', height: 7, borderRadius: 999, background: '#fff', opacity: 0.95 }}
            />
            <motion.div
              animate={{ y: pose.browY, rotate: pose.browRotR }}
              transition={spring}
              style={{ position: 'absolute', top: '30%', right: '28.5%', width: '15%', height: 7, borderRadius: 999, background: '#fff', opacity: 0.95 }}
            />
            {/* eyes */}
            <motion.div animate={{ y: pose.eyeY, opacity: eyesClosed ? 0 : 1 }} transition={spring} style={{ position: 'absolute', top: '35%', left: '25.5%', width: '17.5%', height: '17%' }}>
              <div ref={blinkLRef} style={{ width: '100%', height: '100%', willChange: 'transform' }}>
                <div style={{ width: '100%', height: '100%', borderRadius: '50%', background: '#fff', display: 'flex', alignItems: 'center', justifyContent: 'center', overflow: 'hidden' }}>
                  <div ref={pupilLRef} style={{ width: '48%', height: '54%', borderRadius: '50%', background: '#0a0a0a', willChange: 'transform', position: 'relative' }}>
                    <div style={{ position: 'absolute', top: '18%', left: '24%', width: '30%', height: '30%', borderRadius: '50%', background: '#fff', opacity: 0.9 }} />
                  </div>
                </div>
              </div>
            </motion.div>
            <motion.div animate={{ y: pose.eyeY, opacity: eyesClosed ? 0 : 1 }} transition={spring} style={{ position: 'absolute', top: '35%', right: '25.5%', width: '17.5%', height: '17%' }}>
              <div ref={blinkRRef} style={{ width: '100%', height: '100%', willChange: 'transform' }}>
                <div style={{ width: '100%', height: '100%', borderRadius: '50%', background: '#fff', display: 'flex', alignItems: 'center', justifyContent: 'center', overflow: 'hidden' }}>
                  <div ref={pupilRRef} style={{ width: '48%', height: '54%', borderRadius: '50%', background: '#0a0a0a', willChange: 'transform', position: 'relative' }}>
                    <div style={{ position: 'absolute', top: '18%', left: '24%', width: '30%', height: '30%', borderRadius: '50%', background: '#fff', opacity: 0.9 }} />
                  </div>
                </div>
              </div>
            </motion.div>
            {/* closed-eye arcs (LOCKED/SLEEPING rest peacefully, not slit-eyed) */}
            <motion.div animate={{ opacity: eyesClosed ? 1 : 0, y: pose.eyeY }} transition={spring}
              style={{ position: 'absolute', top: '35%', left: '25.5%', width: '17.5%', height: '17%', display: 'flex', alignItems: 'center', justifyContent: 'center', pointerEvents: 'none' }}>
              <div style={{ width: '68%', height: '52%', borderBottom: '4px solid #fff', borderRadius: '0 0 999px 999px', opacity: 0.95 }} />
            </motion.div>
            <motion.div animate={{ opacity: eyesClosed ? 1 : 0, y: pose.eyeY }} transition={spring}
              style={{ position: 'absolute', top: '35%', right: '25.5%', width: '17.5%', height: '17%', display: 'flex', alignItems: 'center', justifyContent: 'center', pointerEvents: 'none' }}>
              <div style={{ width: '68%', height: '52%', borderBottom: '4px solid #fff', borderRadius: '0 0 999px 999px', opacity: 0.95 }} />
            </motion.div>
            {/* mouth */}
            <motion.div
              animate={{ x: '-50%', y: poseNow.mouthCurve < 0 ? 1 : -poseNow.mouthCurve * 2 }}
              transition={spring}
              style={{ position: 'absolute', top: '57.5%', left: '50%' }}
            >
              <div ref={mouthRef} style={{ willChange: 'transform', transformOrigin: 'center center' }}>
                <div
                  style={{
                    width: 54, height: Math.max(8, poseNow.mouthH),
                    borderBottom: poseNow.mouthCurve >= 0 ? '3.5px solid #fff' : undefined,
                    borderTop: poseNow.mouthCurve < 0 ? '3.5px solid #fff' : undefined,
                    borderRadius: poseNow.mouthCurve >= 0 ? '0 0 999px 999px' : '999px 999px 0 0',
                    opacity: 0.96,
                  }}
                />
              </div>
            </motion.div>
          </div>
        </div>
      </div>
    </div>
  );
}
