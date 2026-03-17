"use client";
/**
 * S.E.R.A — 3D Scene
 * Vanilla Three.js (no @react-three/fiber) — avoids react-reconciler
 * ReactCurrentOwner conflicts with Next.js 15 App Router.
 */

import { useEffect, useRef } from "react";
import * as THREE from "three";
import { LipSyncEngine } from "@/lib/LipSyncEngine";

interface SceneProps {
  lipSync: any;
  emotion: string;
  isSpeaking: boolean;
  voice: "jarvis" | "edith" | "donna";
  vrmUrl?: string;
}

export default function Scene({ voice }: SceneProps) {
  const mountRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const mount = mountRef.current;
    if (!mount) return;

    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setSize(mount.clientWidth, mount.clientHeight);
    mount.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(45, mount.clientWidth / mount.clientHeight, 0.1, 100);
    camera.position.set(0, 0.5, 2.5);

    scene.add(new THREE.AmbientLight(0x1a1a2e, 0.3));
    const keyLight = new THREE.DirectionalLight(0xffffff, 2);
    keyLight.position.set(2, 4, 2);
    scene.add(keyLight);
    const fillLight = new THREE.DirectionalLight(0xa0c8ff, 0.8);
    fillLight.position.set(-2, 2, 1);
    scene.add(fillLight);
    const rimLight = new THREE.PointLight(0x00f5ff, 3);
    rimLight.position.set(0, 2, -3);
    scene.add(rimLight);

    const hex = voice === "jarvis" ? 0x0066ff : voice === "edith" ? 0xec4899 : 0x00f5ff;

    const icoMat = new THREE.MeshStandardMaterial({
      color: hex, wireframe: true, transparent: true,
      opacity: 0.6, emissive: hex, emissiveIntensity: 1.2,
    });
    const ico = new THREE.Mesh(new THREE.IcosahedronGeometry(0.6, 2), icoMat);
    scene.add(ico);

    const ring1 = new THREE.Mesh(
      new THREE.TorusGeometry(1.0, 0.006, 8, 64),
      new THREE.MeshStandardMaterial({ color: hex, emissive: hex, emissiveIntensity: 2 })
    );
    ring1.position.z = -0.5;
    scene.add(ring1);

    const ring2 = new THREE.Mesh(
      new THREE.TorusGeometry(1.3, 0.006, 8, 64),
      new THREE.MeshStandardMaterial({ color: hex, emissive: hex, emissiveIntensity: 2 })
    );
    ring2.position.z = -0.5;
    scene.add(ring2);

    const clock = new THREE.Clock();
    let animId: number;
    const animate = () => {
      animId = requestAnimationFrame(animate);
      const t = clock.getElapsedTime();
      ico.rotation.y = t * 0.4;
      icoMat.opacity = 0.5 + Math.sin(t * 2) * 0.15;
      ico.position.y = Math.sin(t * 0.5) * 0.05;
      ring1.rotation.z = t * 0.3;
      ring2.rotation.z = t * -0.2;
      renderer.render(scene, camera);
    };
    animate();

    const onResize = () => {
      if (!mount) return;
      camera.aspect = mount.clientWidth / mount.clientHeight;
      camera.updateProjectionMatrix();
      renderer.setSize(mount.clientWidth, mount.clientHeight);
    };
    window.addEventListener("resize", onResize);

    return () => {
      cancelAnimationFrame(animId);
      window.removeEventListener("resize", onResize);
      renderer.dispose();
      if (mount.contains(renderer.domElement)) mount.removeChild(renderer.domElement);
    };
  }, [voice]);

  return <div ref={mountRef} className="w-full h-full" />;
}
