'use client';

import { useMemo, useRef } from 'react';
import { useFrame } from '@react-three/fiber';
import * as THREE from 'three';
import { useBehaviorStore, type SeraState } from '@/store/behaviorStore';
import { useAvatarStore } from '@/store/avatarStore';
import type { SpriteMaterial } from 'three';

/**
 * S.E.R.A. orb — Siri/Alexa-style presence.
 *
 * - Perfectly stationary: never rotates, never drifts. Only the surface
 *   shimmer and glow respond to state.
 * - IDLE/SLEEPING: rests — frozen frame, faint glow, zero motion.
 * - LISTENING: soft green aura, slow shimmer.
 * - THINKING: violet shimmer sweep.
 * - SPEAKING: full fluid aurora driven by live speech energy.
 * - EXECUTING: warm amber pulse. WARNING: red.
 */

// ─── State → visuals ────────────────────────────────────────────────

interface VisualTarget {
  tint: THREE.Color;
  energy: number;   // base surface activity 0..1
  glow: number;     // halo brightness
  flow: number;     // shimmer speed (0 = frozen)
  breathe: number;  // scale pulse amount (0 = still)
}

const STATE_VISUAL: Record<SeraState, VisualTarget> = {
  IDLE:      { tint: new THREE.Color('#0c4a6e'), energy: 0.05, glow: 0.6,  flow: 0.0,  breathe: 0.0 },
  LISTENING: { tint: new THREE.Color('#166534'), energy: 0.3,  glow: 0.85, flow: 0.35, breathe: 0.008 },
  THINKING:  { tint: new THREE.Color('#5b21b6'), energy: 0.45, glow: 0.75, flow: 0.6,  breathe: 0.006 },
  SPEAKING:  { tint: new THREE.Color('#0e7490'), energy: 0.7,  glow: 1.05, flow: 1.0,  breathe: 0.02 },
  EXECUTING: { tint: new THREE.Color('#92400e'), energy: 0.55, glow: 0.95, flow: 0.8,  breathe: 0.012 },
  WARNING:   { tint: new THREE.Color('#991b1b'), energy: 0.35, glow: 1.15, flow: 0.25, breathe: 0.0 },
  SLEEPING:  { tint: new THREE.Color('#1e293b'), energy: 0.0,  glow: 0.15, flow: 0.0,  breathe: 0.0 },
};

let lastGesture: string | null = null;
let lastGestureAt = 0;
if (typeof window !== 'undefined') {
  window.addEventListener('sera-gesture', ((e: CustomEvent<{ gesture: string }>) => {
    lastGesture = e.detail.gesture;
    lastGestureAt = performance.now();
  }) as EventListener);
}

const GESTURE_TINT: Record<string, string> = {
  JOY_LIFT: '#065f46',
  CONCERN_LEAN: '#92400e',
  THINK_TILT: '#5b21b6',
  SPEAK_EMPHASIS: '#0e7490',
  IDLE_NOD: '#155e75',
};

// ─── Aurora shader ──────────────────────────────────────────────────

const VERT = /* glsl */ `
  varying vec3 vNormal;
  varying vec3 vPosition;
  void main() {
    vNormal = normalize(normalMatrix * normal);
    vPosition = position;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`;

const FRAG = /* glsl */ `
  varying vec3 vNormal;
  varying vec3 vPosition;
  uniform float uTime;
  uniform float uEnergy;
  uniform vec3 uTint;
  uniform vec3 uAccentA;
  uniform vec3 uAccentB;

  // Cheap value-noise fbm (surface flow only — mesh never moves).
  float hash(vec3 p) { return fract(sin(dot(p, vec3(127.1, 311.7, 74.7))) * 43758.5453); }
  float noise(vec3 p) {
    vec3 i = floor(p); vec3 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    return mix(
      mix(mix(hash(i), hash(i + vec3(1,0,0)), f.x),
          mix(hash(i + vec3(0,1,0)), hash(i + vec3(1,1,0)), f.x), f.y),
      mix(mix(hash(i + vec3(0,0,1)), hash(i + vec3(1,0,1)), f.x),
          mix(hash(i + vec3(0,1,1)), hash(i + vec3(1,1,1)), f.x), f.y), f.z);
  }
  float fbm(vec3 p) {
    float v = 0.0; float a = 0.5;
    for (int i = 0; i < 4; i++) { v += a * noise(p); p *= 2.03; a *= 0.5; }
    return v;
  }

  void main() {
    vec3 n = normalize(vNormal);
    float fresnel = pow(1.0 - abs(n.z), 2.2);

    // Flowing bands across a static sphere.
    vec3 p = normalize(vPosition) * 2.4;
    float t = uTime;
    float w1 = fbm(p + vec3(0.0, t * 0.35, t * 0.12));
    float w2 = fbm(p * 1.7 - vec3(t * 0.22, 0.0, t * 0.28));
    float bands = smoothstep(0.25, 0.85, w1 * 0.65 + w2 * 0.35);

    vec3 deep = uTint * 0.6;
    vec3 mid = mix(uTint * 0.9, uAccentA, bands);
    vec3 glow = mix(mid, uAccentB, pow(bands, 2.0) * (0.4 + uEnergy * 0.6));
    vec3 col = mix(deep, glow, 0.45 + fresnel * 0.55 + uEnergy * 0.25);

    // Bright rim (Siri-like edge light).
    col += (uAccentA * 1.1 + uAccentB * 0.7) * fresnel * (0.45 + uEnergy * 0.55);

    gl_FragColor = vec4(col, 1.0);
  }
`;

// ─── Component ──────────────────────────────────────────────────────

export default function SeraAvatar() {
  const orb = useRef<THREE.Mesh>(null);
  const haloMat = useRef<SpriteMaterial>(null);
  const baseRingMat = useRef<THREE.MeshBasicMaterial>(null);
  const glowLight = useRef<THREE.PointLight>(null);

  const uniforms = useMemo(() => ({
    uTime: { value: 0 },
    uEnergy: { value: 0 },
    uTint: { value: new THREE.Color('#155e75') },
    uAccentA: { value: new THREE.Color('#22d3ee') },
    uAccentB: { value: new THREE.Color('#f0abfc') },
  }), []);

  const smooth = useRef({ energy: 0, glow: 0.35, flow: 0, breathe: 0, scale: 1 });
  const shaderTime = useRef(0);
  const tintTarget = useRef(new THREE.Color('#155e75'));

  // Soft radial halo texture (generated once).
  const haloTexture = useMemo(() => {
    const size = 256;
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = size;
    const ctx = canvas.getContext('2d')!;
    const grad = ctx.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
    grad.addColorStop(0, 'rgba(103,232,249,0.55)');
    grad.addColorStop(0.4, 'rgba(103,232,249,0.18)');
    grad.addColorStop(1, 'rgba(103,232,249,0)');
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, size, size);
    const tex = new THREE.CanvasTexture(canvas);
    return tex;
  }, []);

  useFrame((_, rawDelta) => {
    const dt = Math.min(rawDelta, 0.05);
    const agentState = useBehaviorStore.getState().state;
    const avatar = useAvatarStore.getState();
    const target = STATE_VISUAL[agentState] ?? STATE_VISUAL.IDLE;

    // Gesture tint nudge (4s decay).
    if (lastGesture && performance.now() - lastGestureAt < 4000) {
      const g = GESTURE_TINT[lastGesture];
      if (g) tintTarget.current.set(g);
    } else {
      tintTarget.current.copy(target.tint);
    }

    // Live speech energy from viseme clock.
    let speech = 0;
    if (avatar.audioStartedAt !== null && avatar.mouthCues.length > 0) {
      const elapsed = (performance.now() - avatar.audioStartedAt) / 1000;
      const last = avatar.mouthCues[avatar.mouthCues.length - 1];
      if (elapsed <= last.end + 0.4) speech = 1;
    }

    const s = smooth.current;
    const k = 1 - Math.exp(-dt * 4);
    const wantEnergy = Math.max(target.energy, speech > 0 ? 0.65 + avatar.speechLevel * 0.35 : 0);
    s.energy += (wantEnergy - s.energy) * k;
    s.glow += (target.glow - s.glow) * k;
    s.flow += (target.flow - s.flow) * k;
    s.breathe += (target.breathe - s.breathe) * k;
    uniforms.uTint.value.lerp(tintTarget.current, k);

    // Advance shader time ONLY when there is flow — idle frame is frozen.
    shaderTime.current += dt * s.flow;
    uniforms.uTime.value = shaderTime.current;
    uniforms.uEnergy.value = s.energy;

    // Scale pulse only while speaking/active — rests at exactly 1.
    const pulse = s.breathe > 0.0005
      ? 1 + Math.sin(shaderTime.current * 2.2 + 1) * s.breathe + avatar.speechLevel * 0.035
      : 1;
    s.scale += (pulse - s.scale) * (1 - Math.exp(-dt * 10));
    if (orb.current) orb.current.scale.setScalar(s.scale);

    useAvatarStore.getState().setMouth(avatar.mouthOpen, s.energy);

    if (haloMat.current) {
      haloMat.current.opacity = 0.25 + s.glow * 0.55;
      haloMat.current.color.copy(uniforms.uTint.value).lerp(new THREE.Color('#ffffff'), 0.25);
    }
    if (baseRingMat.current) {
      const listening = agentState === 'LISTENING' ? 1 : 0.25;
      baseRingMat.current.opacity += (listening * 0.9 - baseRingMat.current.opacity) * k;
      baseRingMat.current.color.copy(uniforms.uTint.value).lerp(new THREE.Color('#4ade80'), agentState === 'LISTENING' ? 0.6 : 0);
    }
    if (glowLight.current) {
      glowLight.current.intensity = 2 + s.glow * 5;
      glowLight.current.color.copy(uniforms.uTint.value);
    }
  });

  return (
    <group position={[0, 0.1, 0]}>
      {/* Halo backdrop (static billboard) */}
      <sprite scale={[5.4, 5.4, 1]}>
        <spriteMaterial
          ref={haloMat}
          map={haloTexture}
          transparent
          opacity={0.4}
          depthWrite={false}
        />
      </sprite>

      {/* The orb — never moves, only its surface flows */}
      <mesh ref={orb}>
        <sphereGeometry args={[1.05, 64, 64]} />
        <shaderMaterial
          vertexShader={VERT}
          fragmentShader={FRAG}
          uniforms={uniforms}
        />
      </mesh>

      {/* Glass sheen */}
      <mesh scale={1.02}>
        <sphereGeometry args={[1.05, 64, 64]} />
        <meshPhysicalMaterial
          color="#ffffff"
          transparent
          opacity={0.06}
          roughness={0.05}
          metalness={0}
          clearcoat={1}
        />
      </mesh>

      {/* Alexa-style base ring — static, brightens while listening */}
      <mesh position={[0, -1.45, 0]} rotation={[-Math.PI / 2, 0, 0]}>
        <ringGeometry args={[1.15, 1.32, 96]} />
        <meshBasicMaterial
          ref={baseRingMat}
          color="#22d3ee"
          transparent
          opacity={0.25}
          side={THREE.DoubleSide}
          depthWrite={false}
        />
      </mesh>

      <pointLight ref={glowLight} position={[0, 0.4, 2.4]} intensity={4} distance={10} color="#22d3ee" />
    </group>
  );
}
