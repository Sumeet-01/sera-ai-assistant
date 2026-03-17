"""
S.E.R.A — Health & Emotion Monitor
Continuous biometric intelligence via camera.

Core (always-on, OpenCV only):
  • Face detection via Haar cascade
  • rPPG heart rate estimation (green channel forehead ROI)
  • Speech energy analysis

Optional (loaded lazily, skipped if unavailable):
  • FER emotion detection (PyTorch-based)
  • MediaPipe face mesh (eye fatigue / blink rate)

Streams results via asyncio.Queue to the WebSocket broadcast layer.
"""

from __future__ import annotations
import asyncio
import time
import threading
from collections import deque
from dataclasses import dataclass, asdict, field
from typing import Deque

import cv2
import numpy as np
from loguru import logger

from backend.config import settings

# Optional heavy modules — loaded once in the capture thread
_fer_detector = None
_face_mesh    = None   # mediapipe FaceMesh instance (optional)
_face_cascade = None   # OpenCV Haar cascade (always-available fallback)


@dataclass
class HealthSnapshot:
    timestamp: float = field(default_factory=time.time)
    emotion: str = "neutral"
    emotion_confidence: float = 0.5
    heart_rate: int = 72
    eye_fatigue: float = 3.0          # 0–10
    stress_level: float = 3.0         # 0–10
    speech_energy: str = "moderate"   # low / moderate / high
    face_detected: bool = False
    raw_emotions: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


# ── Eye Aspect Ratio helper (used only when mediapipe is available) ───────────

def _ear(landmarks, indices: list[int], w: int, h: int) -> float:
    pts = np.array([[landmarks[i].x * w, landmarks[i].y * h] for i in indices])
    A = np.linalg.norm(pts[1] - pts[5])
    B = np.linalg.norm(pts[2] - pts[4])
    C = np.linalg.norm(pts[0] - pts[3])
    return (A + B) / (2.0 * C + 1e-6)


LEFT_EYE  = [362, 385, 387, 263, 373, 380]
RIGHT_EYE = [33,  160, 158, 133, 153, 144]
EAR_THRESHOLD = 0.22


# ── Health Monitor ────────────────────────────────────────────────────────────

class HealthMonitor:
    def __init__(self) -> None:
        self._running = False
        self._thread: threading.Thread | None = None
        self._snapshot = HealthSnapshot()
        self._subscribers: list[asyncio.Queue] = []
        self._rppg_buf: Deque[float] = deque(maxlen=settings.rppg_window)
        self._rppg_ts:  Deque[float] = deque(maxlen=settings.rppg_window)
        self._blink_count = 0
        self._blink_win   = time.time()
        self._ear_closed  = False

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._capture_loop, daemon=True)
        self._thread.start()
        logger.info("Health monitor started (camera index {})", settings.camera_index)

    def stop(self) -> None:
        self._running = False

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=10)
        self._subscribers.append(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        try:
            self._subscribers.remove(q)
        except ValueError:
            pass

    @property
    def latest(self) -> dict:
        return self._snapshot.to_dict()

    # ── Capture loop ─────────────────────────────────────────────────────────

    def _capture_loop(self) -> None:
        global _fer_detector, _face_mesh, _face_cascade

        # ── 1. Load OpenCV Haar cascade (bundled with cv2, always works) ─────
        try:
            _face_cascade = cv2.CascadeClassifier(
                cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
            )
            logger.info("OpenCV Haar cascade loaded.")
        except Exception as e:
            logger.warning("Haar cascade failed ({}); face detection disabled.", e)

        # ── 2. Try MediaPipe face mesh (optional) ─────────────────────────────
        try:
            import mediapipe as mp
            _face_mesh = mp.solutions.face_mesh.FaceMesh(
                max_num_faces=1,
                refine_landmarks=True,
                min_detection_confidence=settings.face_confidence,
                min_tracking_confidence=0.5,
            )
            logger.info("MediaPipe FaceMesh loaded.")
        except Exception as e:
            logger.warning("MediaPipe unavailable ({}); eye-fatigue tracking disabled.", e)

        # ── 3. Try FER emotion (optional, PyTorch-based) ─────────────────────
        try:
            import sys, types
            # Stub out moviepy.editor so FER doesn't crash on import
            if "moviepy.editor" not in sys.modules:
                sys.modules.setdefault("moviepy", types.ModuleType("moviepy"))
                sys.modules["moviepy.editor"] = types.ModuleType("moviepy.editor")
            from fer import FER
            _fer_detector = FER(mtcnn=False)
            logger.info("FER emotion detector loaded.")
        except Exception as e:
            logger.warning("FER unavailable ({}); using neutral emotion default.", e)

        # ── 4. Open camera ────────────────────────────────────────────────────
        cap = cv2.VideoCapture(settings.camera_index)
        cap.set(cv2.CAP_PROP_FPS, 30)
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

        if not cap.isOpened():
            logger.warning("Camera index {} not available; health monitor inactive.", settings.camera_index)
            return

        last_emotion_time = 0.0

        while self._running:
            ret, frame = cap.read()
            if not ret:
                time.sleep(0.05)
                continue

            h, w = frame.shape[:2]
            rgb  = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            snap = HealthSnapshot()

            # ── Face detection (Haar cascade — always available) ─────────────
            face_detected = False
            forehead_roi  = None

            if _face_cascade is not None:
                gray  = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                faces = _face_cascade.detectMultiScale(
                    gray, scaleFactor=1.1, minNeighbors=5, minSize=(60, 60)
                )
                if len(faces) > 0:
                    face_detected = True
                    x, y, fw, fh = faces[0]
                    # Forehead ROI: top-third of detected face
                    fy1 = max(0, y)
                    fy2 = max(0, y + fh // 3)
                    fx1 = max(0, x + fw // 4)
                    fx2 = min(w, x + 3 * fw // 4)
                    forehead_roi = rgb[fy1:fy2, fx1:fx2]

            snap.face_detected = face_detected

            # ── rPPG heart rate (forehead green channel) ─────────────────────
            if forehead_roi is not None and forehead_roi.size > 0:
                gm = float(np.mean(forehead_roi[:, :, 1]))
                self._rppg_buf.append(gm)
                self._rppg_ts.append(time.time())
                snap.heart_rate = self._estimate_hr()
            else:
                snap.heart_rate = self._snapshot.heart_rate

            # ── Eye fatigue via MediaPipe (optional) ─────────────────────────
            if _face_mesh is not None and face_detected:
                try:
                    res = _face_mesh.process(rgb)
                    if res.multi_face_landmarks:
                        lm = res.multi_face_landmarks[0].landmark
                        l_ear = _ear(lm, LEFT_EYE,  w, h)
                        r_ear = _ear(lm, RIGHT_EYE, w, h)
                        avg   = (l_ear + r_ear) / 2
                        if avg < EAR_THRESHOLD and not self._ear_closed:
                            self._blink_count += 1
                            self._ear_closed = True
                        elif avg >= EAR_THRESHOLD:
                            self._ear_closed = False
                        elapsed = time.time() - self._blink_win
                        if elapsed >= 60:
                            bpm_b = self._blink_count
                            self._blink_count = 0
                            self._blink_win = time.time()
                            snap.eye_fatigue = max(0.0, min(10.0, 10 - bpm_b * 0.5))
                        else:
                            snap.eye_fatigue = self._snapshot.eye_fatigue
                    else:
                        snap.eye_fatigue = self._snapshot.eye_fatigue
                except Exception:
                    snap.eye_fatigue = self._snapshot.eye_fatigue
            else:
                snap.eye_fatigue = self._snapshot.eye_fatigue

            # ── FER emotion (every 1.5 s, optional) ──────────────────────────
            now = time.time()
            if now - last_emotion_time > 1.5:
                last_emotion_time = now
                try:
                    if _fer_detector is not None and face_detected:
                        dets = _fer_detector.detect_emotions(frame)
                        if dets:
                            emo = dets[0]["emotions"]
                            dom = max(emo, key=emo.get)
                            snap.emotion = dom.lower()
                            snap.emotion_confidence = round(emo[dom], 3)
                            snap.raw_emotions = {k: round(v, 3) for k, v in emo.items()}
                        else:
                            snap.emotion = self._snapshot.emotion
                            snap.emotion_confidence = self._snapshot.emotion_confidence
                            snap.raw_emotions = self._snapshot.raw_emotions
                    else:
                        snap.emotion = self._snapshot.emotion
                        snap.emotion_confidence = self._snapshot.emotion_confidence
                        snap.raw_emotions = self._snapshot.raw_emotions
                except Exception:
                    snap.emotion = self._snapshot.emotion
                    snap.emotion_confidence = self._snapshot.emotion_confidence
                    snap.raw_emotions = self._snapshot.raw_emotions
            else:
                snap.emotion = self._snapshot.emotion
                snap.emotion_confidence = self._snapshot.emotion_confidence
                snap.raw_emotions = self._snapshot.raw_emotions

            # ── Stress composite ──────────────────────────────────────────────
            snap.stress_level = self._stress(snap)

            self._snapshot = snap
            self._broadcast(snap)
            time.sleep(settings.health_sample_interval)

        cap.release()
        if _face_mesh is not None:
            try:
                _face_mesh.close()
            except Exception:
                pass

    # ── Heart rate estimation via rPPG ────────────────────────────────────────

    def _estimate_hr(self) -> int:
        if len(self._rppg_buf) < 30:
            return self._snapshot.heart_rate
        try:
            sig  = np.array(self._rppg_buf, dtype=np.float64)
            sig -= np.mean(sig)
            ts   = np.array(self._rppg_ts)
            fps  = len(ts) / max(ts[-1] - ts[0], 1e-3)
            fft  = np.abs(np.fft.rfft(sig))
            freq = np.fft.rfftfreq(len(sig), d=1.0 / fps)
            mask = (freq >= 0.75) & (freq <= 3.5)
            if not mask.any():
                return self._snapshot.heart_rate
            bpm = int(round(freq[mask][np.argmax(fft[mask])] * 60))
            return max(45, min(210, bpm))
        except Exception:
            return self._snapshot.heart_rate

    # ── Stress score ──────────────────────────────────────────────────────────

    @staticmethod
    def _stress(snap: HealthSnapshot) -> float:
        emo_map = {"fear": 8, "angry": 7, "sad": 5, "disgust": 6}
        es = emo_map.get(snap.emotion, 1)
        hr = max(0.0, (snap.heart_rate - 80) / 10)
        combined = es * 0.5 + hr * 0.3 + snap.eye_fatigue * 0.2
        return round(max(0.0, min(10.0, combined)), 1)

    # ── Broadcast ─────────────────────────────────────────────────────────────

    def _broadcast(self, snap: HealthSnapshot) -> None:
        data = snap.to_dict()
        for q in list(self._subscribers):
            try:
                q.put_nowait(data)
            except asyncio.QueueFull:
                pass


# ── Speech energy analysis (called per audio chunk) ──────────────────────────

def analyse_speech_energy(audio_bytes: bytes, sample_rate: int = 16000) -> str:
    """
    Return 'low' / 'moderate' / 'high' based on librosa RMS energy.
    """
    try:
        import librosa
        audio_np = np.frombuffer(audio_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        rms = float(np.sqrt(np.mean(audio_np ** 2)))
        if rms < 0.01:
            return "low"
        if rms < 0.05:
            return "moderate"
        return "high"
    except Exception:
        return "moderate"


health_monitor = HealthMonitor()
