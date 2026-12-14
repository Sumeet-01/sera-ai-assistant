'use client';

import { Suspense, useState } from 'react';
import { Canvas } from '@react-three/fiber';
import { ContactShadows } from '@react-three/drei';
import SeraAvatar from './SeraAvatar';

function SceneFallback() {
  return (
    <div className="flex h-full w-full items-center justify-center">
      <div className="h-24 w-24 animate-pulse rounded-full bg-cyan-500/20 blur-xl" />
    </div>
  );
}

export function AvatarErrorFallback() {
  return (
    <div className="flex h-full w-full flex-col items-center justify-center gap-3 p-6 text-center">
      <div
        className="h-28 w-28 rounded-full"
        style={{
          background: 'radial-gradient(circle at 35% 35%, rgba(103,232,249,0.9), rgba(8,47,73,0.9) 70%)',
          boxShadow: '0 0 60px rgba(103,232,249,0.35)',
        }}
      />
      <p className="text-xs text-white/40">3D unavailable — voice + chat fully working</p>
    </div>
  );
}

export default function AvatarScene() {
  const [failed, setFailed] = useState(false);
  if (failed) return <AvatarErrorFallback />;

  return (
    <div className="relative h-full w-full">
      <Suspense fallback={<SceneFallback />}>
        <Canvas
          dpr={[1, 1.75]}
          camera={{ position: [0, 0.15, 7.4], fov: 36 }}
          gl={{ antialias: true, alpha: true, powerPreference: 'high-performance' }}
          onCreated={({ gl }) => {
            gl.setClearColor(0x000000, 0);
          }}
          onError={() => setFailed(true)}
        >
          {/* Cinematic lighting (no env map — keeps reflections clean) */}
          <ambientLight intensity={0.35} />
          <directionalLight position={[4, 5, 4]} intensity={1.1} color="#e0f2fe" />
          <directionalLight position={[-5, 2, 3]} intensity={0.5} color="#818cf8" />
          <directionalLight position={[0, -4, 2]} intensity={0.25} color="#164e63" />
          <spotLight position={[0, 6, 2]} angle={0.5} intensity={0.8} color="#ffffff" />

          <SeraAvatar />
          <ContactShadows position={[0, -1.7, 0]} opacity={0.55} scale={8} blur={2.4} far={3} color="#000000" />
        </Canvas>
      </Suspense>

      {/* Vignette */}
      <div
        className="pointer-events-none absolute inset-0"
        style={{ background: 'radial-gradient(ellipse 70% 60% at 50% 45%, transparent 55%, rgba(0,0,0,0.55) 100%)' }}
      />
    </div>
  );
}
