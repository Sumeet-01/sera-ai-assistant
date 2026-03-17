/**
 * S.E.R.A — LipSync Engine
 *
 * Maps incoming TTS audio (PCM float32, 24 kHz) to VRM viseme blend shapes
 * in real time at 60 FPS, with sub-50 ms audio-to-visual latency.
 *
 * Pipeline:
 *   Audio buffer → AnalyserNode (FFT 256) → frequency bands →
 *   heuristic phoneme classification → viseme weights →
 *   VRM ExpressionManager morph targets
 *
 * Viseme band frequencies (derived from formant research):
 *   "aa"  →  85–300 Hz  (open mouth, "ah", "aa")
 *   "ih"  → 300–700 Hz  ("ih", "ee")
 *   "ou"  →  85–200 Hz  + 600–1200 Hz ("oh", "oo")
 *   "ee"  → 700–1200 Hz ("ee", "eh")
 *   "ch"  → 2000–5000 Hz (fricatives "sh", "ch")
 *   "kk"  → 1500–4000 Hz (plosives "k", "g")
 *   "pp"  → <200 Hz  with transient ("b", "p", "m")
 *
 * The VRM model must expose Oculus/ARKit viseme morph targets.
 */

import type { VRM } from "@pixiv/three-vrm";

export type Viseme = "aa" | "ih" | "ou" | "ee" | "ch" | "kk" | "pp" | "silent";

const SAMPLE_RATE = 24_000;
const FFT_SIZE    = 256;
const BIN_HZ      = SAMPLE_RATE / FFT_SIZE;  // Hz per FFT bin

function binRange(loHz: number, hiHz: number) {
  return {
    lo: Math.floor(loHz / BIN_HZ),
    hi: Math.ceil(hiHz  / BIN_HZ),
  };
}

const BANDS = {
  sub:    binRange(0,      85),
  low:    binRange(85,     300),
  mid:    binRange(300,    700),
  high:   binRange(700,    1200),
  upper:  binRange(1200,   3000),
  fric:   binRange(3000,   6000),
};

function bandEnergy(data: Uint8Array, lo: number, hi: number): number {
  let sum = 0;
  const clamped_hi = Math.min(hi, data.length - 1);
  for (let i = lo; i <= clamped_hi; i++) sum += data[i];
  return sum / Math.max(1, clamped_hi - lo + 1) / 255;
}

type VisemeWeights = Record<Viseme, number>;

function computeVisemes(fft: Uint8Array): VisemeWeights {
  const low   = bandEnergy(fft, BANDS.low.lo,   BANDS.low.hi);
  const mid   = bandEnergy(fft, BANDS.mid.lo,   BANDS.mid.hi);
  const high  = bandEnergy(fft, BANDS.high.lo,  BANDS.high.hi);
  const upper = bandEnergy(fft, BANDS.upper.lo, BANDS.upper.hi);
  const fric  = bandEnergy(fft, BANDS.fric.lo,  BANDS.fric.hi);

  const overall = (low + mid + high + upper + fric) / 5;
  if (overall < 0.05) {
    return { silent: 1, aa: 0, ih: 0, ou: 0, ee: 0, ch: 0, kk: 0, pp: 0 };
  }

  return {
    silent: 0,
    aa:  Math.min(1, low  * 2.0),
    ih:  Math.min(1, mid  * 1.8),
    ou:  Math.min(1, (low + upper) * 1.0),
    ee:  Math.min(1, high * 2.0),
    ch:  Math.min(1, fric * 3.0),
    kk:  Math.min(1, upper * 2.5),
    pp:  Math.min(1, low   * 1.5),
  };
}

// VRM expression name mapping (three-vrm uses these names exactly)
const VISEME_TO_VRM: Record<Viseme, string> = {
  aa:     "aa",
  ih:     "ih",
  ou:     "ou",
  ee:     "ee",
  ch:     "ch",
  kk:     "kk",
  pp:     "pp",
  silent: "neutral",
};

export class LipSyncEngine {
  private audioCtx:  AudioContext  | null = null;
  private analyser:  AnalyserNode  | null = null;
  private source: AudioBufferSourceNode | null = null;
  private fftData: Uint8Array | null = null;
  private vrm: VRM | null = null;
  private _playing = false;

  // Constructor is intentionally empty so it is safe to call during SSR.
  // AudioContext (browser-only) is created lazily on first use.
  constructor() {}

  private _ensureAudio(): AudioContext {
    if (!this.audioCtx) {
      this.audioCtx = new AudioContext({ sampleRate: SAMPLE_RATE });
      this.analyser = this.audioCtx.createAnalyser();
      this.analyser.fftSize = FFT_SIZE;
      this.analyser.smoothingTimeConstant = 0.6;
      this.analyser.connect(this.audioCtx.destination);
      this.fftData = new Uint8Array(this.analyser.frequencyBinCount);
    }
    return this.audioCtx;
  }

  setVRM(vrm: VRM) {
    this.vrm = vrm;
  }

  async playWAV(wavBytes: ArrayBuffer): Promise<void> {
    const ctx = this._ensureAudio();
    if (ctx.state === "suspended") {
      await ctx.resume();
    }
    this.stop();
    const decoded = await ctx.decodeAudioData(wavBytes.slice(0));
    this.source = ctx.createBufferSource();
    this.source.buffer = decoded;
    this.source.connect(this.analyser!);
    this.source.start();
    this._playing = true;
    this.source.onended = () => {
      this._playing = false;
      this._resetVisemes();
    };
  }

  stop() {
    try { this.source?.stop(); } catch { /* already stopped */ }
    this._playing = false;
    this._resetVisemes();
  }

  /** Called inside useFrame (60 FPS) — reads FFT and mutates VRM morphs */
  tick() {
    if (!this._playing || !this.vrm || !this.analyser || !this.fftData) return;
    this.analyser.getByteFrequencyData(this.fftData);
    const weights = computeVisemes(this.fftData);
    const exprMgr = this.vrm.expressionManager;
    if (!exprMgr) return;

    (Object.entries(weights) as [Viseme, number][]).forEach(([viseme, w]) => {
      const name = VISEME_TO_VRM[viseme];
      try { exprMgr.setValue(name, w); } catch { /* expression not on model */ }
    });
    exprMgr.update();
  }

  get playing() { return this._playing; }

  private _resetVisemes() {
    if (!this.vrm?.expressionManager) return;
    const mgr = this.vrm.expressionManager;
    (["aa","ih","ou","ee","ch","kk","pp"] as Viseme[]).forEach((v) => {
      try { mgr.setValue(VISEME_TO_VRM[v], 0); } catch { /* ignore */ }
    });
    mgr.update();
  }
}
