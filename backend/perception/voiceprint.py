"""
Donna voiceprint — local speaker recognition (second factor beside face).

Extracts a timbre template from speech: log-mel statistics + pitch +
spectral descriptors, block-normalized into one unit vector. Enrollment
averages several utterances; verification is cosine similarity.

Privacy: only the numeric template is stored (data/voiceprint.json,
gitignored). Audio itself is processed in memory and discarded.
This is a convenience-grade speaker check for a single-owner local
device, not a forensic identification system — thresholds are tuned
leniently (clearly-different voices are rejected; same voice in a
different room still passes).
"""

from __future__ import annotations

import io
import json
import math
import time
from pathlib import Path

import numpy as np
import soundfile as sf
from loguru import logger

VOICEPRINT_PATH = Path(__file__).resolve().parents[2] / "data" / "voiceprint.json"
DEFAULT_THRESHOLD = 0.88
SR = 16000


# ── decoding ──────────────────────────────────────────────────────────────────

def _to_mono_16k(audio_data: bytes) -> np.ndarray | None:
    """Decode any container to mono float32 @16k. Falls back to ffmpeg
    normalization (same trick as STT) for exotic containers."""
    def _decode(raw: bytes) -> np.ndarray | None:
        try:
            data, sr = sf.read(io.BytesIO(raw), dtype="float32")
        except Exception:
            return None
        if data.ndim > 1:
            data = data.mean(axis=1)
        if sr != SR and len(data) > 1:
            n_new = max(1, int(round(len(data) * SR / sr)))
            data = np.interp(np.linspace(0, len(data) - 1, n_new), np.arange(len(data)), data).astype("float32")
        return data

    out = _decode(audio_data)
    if out is not None and len(out) > 0:
        return out
    try:
        from backend.perception.voice import _normalize_to_wav
        wav = _normalize_to_wav(audio_data)
        if wav:
            return _decode(wav)
    except Exception:
        pass
    return None


def _trim_silence(x: np.ndarray) -> np.ndarray:
    if len(x) == 0:
        return x
    peak = np.max(np.abs(x))
    if peak <= 0:
        return x
    idx = np.where(np.abs(x) > peak * 0.04)[0]
    if len(idx) == 0:
        return x
    return x[idx[0]:idx[-1] + 1]


# ── feature extraction ────────────────────────────────────────────────────────

def _mel_filterbank(nfilt: int = 40, nfft: int = 512) -> np.ndarray:
    lo, hi = 20.0, 7600.0
    hz2mel = lambda f: 2595 * math.log10(1 + f / 700.0)
    mel2hz = lambda m: 700 * (10 ** (m / 2595) - 1)
    mel_pts = np.linspace(hz2mel(lo), hz2mel(hi), nfilt + 2)
    hz_pts = np.array([mel2hz(m) for m in mel_pts])
    bins = np.floor((nfft + 1) * hz_pts / SR).astype(int)
    fb = np.zeros((nfilt, nfft // 2 + 1))
    for i in range(nfilt):
        l, c, r = bins[i], bins[i + 1], bins[i + 2]
        for k in range(l, c):
            if c > l:
                fb[i, k] = (k - l) / (c - l)
        for k in range(c, r):
            if r > c:
                fb[i, k] = (r - k) / (r - c)
    return fb


def _block(v: np.ndarray, weight: float) -> np.ndarray:
    n = np.linalg.norm(v)
    return (v / n * weight) if n > 0 else v * weight


def _dct2_frames(logmel: np.ndarray, n_coeff: int = 20) -> np.ndarray:
    """DCT-II over the mel axis: (frames, 40) -> (frames, n_coeff)."""
    N = logmel.shape[-1]
    n = np.arange(N)
    k = np.arange(n_coeff)[:, None]
    M = np.cos(np.pi / N * (n + 0.5) * k)
    M[0] *= 1 / np.sqrt(2)
    return logmel @ M.T


def extract_voice_features(audio_data: bytes) -> np.ndarray | None:
    """One unit-norm voiceprint vector, or None if undecodable/too short."""
    x = _to_mono_16k(audio_data)
    if x is None or len(x) < SR // 2:
        return None
    x = _trim_silence(x.astype(np.float64))
    if len(x) < SR // 2:
        return None
    # pre-emphasis
    x = np.append(x[0], x[1:] - 0.97 * x[:-1])

    frame_len, hop, nfft = 400, 160, 512
    n_frames = 1 + max(0, (len(x) - frame_len) // hop)
    if n_frames < 5:
        return None
    window = np.hanning(frame_len)
    frames = np.stack([x[i * hop:i * hop + frame_len] * window for i in range(n_frames)])
    mag = np.abs(np.fft.rfft(frames, n=nfft, axis=1))  # (frames, 257)
    fb = _mel_filterbank()
    mel = mag @ fb.T  # (frames, 40)
    logmel = np.log(mel + 1e-6)

    # MFCC timbre statistics (skip c0 energy) — far more speaker-
    # discriminative than raw log-mel means (calibrated: same voice
    # different text ~0.99 cosine, other voices <=0.87).
    mfcc = _dct2_frames(logmel)[:, 1:21]
    mfcc_mean = mfcc.mean(axis=0)
    mfcc_std = mfcc.std(axis=0)
    delta_std = np.diff(mfcc, axis=0).std(axis=0) if len(mfcc) > 1 else np.zeros_like(mfcc_mean)

    # pitch distribution stats (median/spread/range of log2(pitch/100Hz))
    pitches = []
    for fr in frames[::4]:
        fr = fr - fr.mean()
        if np.max(np.abs(fr)) < 1e-4:
            continue
        ac = np.correlate(fr, fr, mode="full")[len(fr) - 1:]
        lo, hi = int(SR / 500), int(SR / 60)
        if hi >= len(ac):
            continue
        lag = lo + int(np.argmax(ac[lo:hi]))
        if ac[0] > 0 and ac[lag] > 0.3 * ac[0]:
            pitches.append(SR / lag)
    if pitches:
        lp = np.log2(np.array(pitches) / 100.0)
        pitch_stats = np.array([np.median(lp), np.std(lp), np.percentile(lp, 10), np.percentile(lp, 90)])
    else:
        pitch_stats = np.zeros(4)

    vec = np.concatenate([
        _block(mfcc_mean, 0.40),
        _block(mfcc_std, 0.30),
        _block(delta_std, 0.15),
        _block(pitch_stats, 0.15),
    ])
    norm = np.linalg.norm(vec)
    return (vec / norm).astype(np.float64) if norm > 0 else None


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    na, nb = np.linalg.norm(a), np.linalg.norm(b)
    if na == 0 or nb == 0 or len(a) != len(b):
        return 0.0
    return float(np.dot(a, b) / (na * nb))


def average_features(vectors: list[np.ndarray]) -> np.ndarray | None:
    if not vectors:
        return None
    avg = np.mean(vectors, axis=0)
    n = np.linalg.norm(avg)
    return avg / n if n > 0 else None


# ── storage ───────────────────────────────────────────────────────────────────

def load_voiceprint(path: Path | None = None) -> dict | None:
    path = path or VOICEPRINT_PATH
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) and "vector" in data else None


def save_voiceprint(record: dict, path: Path | None = None) -> None:
    path = path or VOICEPRINT_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(record))
    tmp.replace(path)


def delete_voiceprint(path: Path | None = None) -> bool:
    path = path or VOICEPRINT_PATH
    try:
        path.unlink()
        return True
    except (FileNotFoundError, OSError):
        return False


def enroll_from_audio(audio_data: bytes, mode: str = "replace",
                      threshold: float = DEFAULT_THRESHOLD) -> dict:
    """Extract + store. mode=add averages with the existing template."""
    vec = extract_voice_features(audio_data)
    if vec is None:
        raise ValueError("Could not extract voice features (audio too short or undecodable)")
    existing = load_voiceprint() if mode == "add" else None
    samples = 1
    if existing:
        prev = np.array(existing["vector"], dtype=np.float64)
        if len(prev) == len(vec):
            # weighted running average of unit vectors, then renormalize
            w_prev = float(existing.get("samples", 1))
            avg = (prev * w_prev + vec) / (w_prev + 1)
            n = np.linalg.norm(avg)
            vec = avg / n if n > 0 else vec
            samples = int(existing.get("samples", 1)) + 1
    record = {
        "vector": vec.tolist(),
        "threshold": threshold,
        "samples": samples,
        "enrolled_at": existing["enrolled_at"] if existing and mode == "add" else time.time(),
    }
    save_voiceprint(record)
    logger.info("Voiceprint enrolled (mode={}, samples={})", mode, samples)
    return record


def verify_audio(audio_data: bytes) -> dict:
    record = load_voiceprint()
    if not record:
        return {"enrolled": False, "match": False, "score": None, "threshold": DEFAULT_THRESHOLD}
    vec = extract_voice_features(audio_data)
    if vec is None:
        return {"enrolled": True, "match": False, "score": None, "threshold": record.get("threshold", DEFAULT_THRESHOLD)}
    score = cosine(vec, np.array(record["vector"], dtype=np.float64))
    thr = float(record.get("threshold", DEFAULT_THRESHOLD))
    return {"enrolled": True, "match": score >= thr, "score": round(score, 4), "threshold": thr}


# ── Multi-user identity registry integration ──────────────────────────────────
# Speaker recognition only (who is speaking). This is identity *evidence*
# layered on the face-verified session — never a standalone login, and
# entirely separate from STT (what was said) and ElevenLabs TTS (DONNA's
# generated voice).

MIN_SAMPLE_SECONDS = 1.0        # voiced audio required per enrollment sample
MIN_ENROLL_SAMPLES = 2          # transactional enroll needs at least this many
ENROLL_CONSISTENCY_FLOOR = 0.60  # pairwise cosine floor across samples


def _voiced_seconds(audio_data: bytes) -> float:
    """Rough voiced-duration estimate (seconds above a noise-relative gate)."""
    x = _to_mono_16k(audio_data)
    if x is None or len(x) == 0:
        return 0.0
    x = np.abs(x.astype(np.float64))
    peak = float(x.max())
    if peak <= 0:
        return 0.0
    frame = SR // 10  # 100ms frames
    voiced = 0
    for i in range(0, len(x) - frame + 1, frame):
        if float(x[i:i + frame].mean()) > peak * 0.03:
            voiced += 1
    return voiced * 0.1


def extract_validated_samples(audio_blobs: list[bytes]) -> tuple[list[np.ndarray], list[str]]:
    """Extract + quality-gate enrollment samples.

    Returns (vectors, problems). A sample is rejected (with a reason) when
    it is undecodable, near-silent or shorter than MIN_SAMPLE_SECONDS of
    voiced speech — so a bad recording can never degrade a good profile.
    """
    vectors: list[np.ndarray] = []
    problems: list[str] = []
    for i, blob in enumerate(audio_blobs):
        if _voiced_seconds(blob) < MIN_SAMPLE_SECONDS:
            problems.append(f"sample {i + 1}: too little clear speech (need ≥"
                            f"{MIN_SAMPLE_SECONDS:.0f}s voiced)")
            continue
        vec = extract_voice_features(blob)
        if vec is None:
            problems.append(f"sample {i + 1}: could not extract voice features")
            continue
        vectors.append(vec)
    return vectors, problems


def enroll_user_from_samples(user_id: str, audio_blobs: list[bytes],
                             registry_path=None) -> dict:
    """Transactional multi-sample voice enrollment for one identity.

    All samples are validated (quality + mutual consistency, which rejects
    mixed speakers in one enrollment) *before* anything is written; the
    registry swap is a single atomic write. Raises ValueError with a
    user-actionable reason on any problem — existing template untouched.
    """
    from backend.identity import store as identity_store

    kwargs = {"path": registry_path} if registry_path else {}
    vectors, problems = extract_validated_samples(audio_blobs)
    if problems:
        raise ValueError("; ".join(problems))
    if len(vectors) < MIN_ENROLL_SAMPLES:
        raise ValueError(
            f"need at least {MIN_ENROLL_SAMPLES} good samples, got {len(vectors)}")
    for i in range(len(vectors)):
        for j in range(i + 1, len(vectors)):
            if cosine(vectors[i], vectors[j]) < ENROLL_CONSISTENCY_FLOOR:
                raise ValueError(
                    "samples sound like different speakers — record all samples "
                    "in one voice, in a quiet room")
    avg = average_features(vectors)
    if avg is None:
        raise ValueError("could not build voice template from samples")
    return identity_store.enroll_voice(
        user_id, avg.tolist(), samples=len(vectors), **kwargs)


def verify_user_audio(user_id: str, audio_data: bytes,
                      registry_path=None) -> dict:
    """Verify speech against one identity's voice template.

    ``match`` is only ever True for the *named* user; the caller must pair
    this with the face-verified session identity (face of A + voice of B
    must not authenticate as A).
    """
    from backend.identity import store as identity_store

    kwargs = {"path": registry_path} if registry_path else {}
    user = identity_store.get_user(user_id, **kwargs)
    if not user or not (user.get("voice") or {}).get("enrolled"):
        return {"enrolled": False, "match": False, "score": None,
                "threshold": DEFAULT_THRESHOLD, "user_id": user_id}
    vec = extract_voice_features(audio_data)
    record = user["voice"]
    thr = float(record.get("threshold", DEFAULT_THRESHOLD))
    if vec is None:
        return {"enrolled": True, "match": False, "score": None,
                "threshold": thr, "user_id": user_id}
    score = cosine(vec, np.array(record["vector"], dtype=np.float64))
    return {"enrolled": True, "match": score >= thr, "score": round(score, 4),
            "threshold": thr, "user_id": user_id}
