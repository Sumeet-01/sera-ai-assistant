"""
DONNA OS — Privacy-aware latency/performance monitor (spec §57).

In-memory ring buffers per metric; aggregates only — no conversation
content, no user ids, no raw audio ever recorded here. Exposed via
GET /health/perf. Bounded (500 samples/metric) so it can never grow
or leak across restarts: metrics reset on process restart by design.
"""

from __future__ import annotations

import math
import statistics
import threading
import time
from collections import deque
from contextlib import contextmanager

_MAX_SAMPLES = 500


class PerfMonitor:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._samples: dict[str, deque] = {}

    def record(self, metric: str, duration_ms: float) -> None:
        if duration_ms is None or not math.isfinite(duration_ms) or duration_ms < 0:
            return
        with self._lock:
            buf = self._samples.get(metric)
            if buf is None:
                buf = deque(maxlen=_MAX_SAMPLES)
                self._samples[metric] = buf
            buf.append(float(duration_ms))

    @contextmanager
    def span(self, metric: str):
        start = time.perf_counter()
        try:
            yield
        finally:
            self.record(metric, (time.perf_counter() - start) * 1000)

    @staticmethod
    def _percentile(sorted_vals: list[float], pct: float) -> float:
        if not sorted_vals:
            return 0.0
        idx = min(len(sorted_vals) - 1, max(0, math.ceil(pct / 100 * len(sorted_vals)) - 1))
        return round(sorted_vals[idx], 2)

    def snapshot(self) -> dict:
        with self._lock:
            items = {k: list(v) for k, v in self._samples.items()}
        out = {}
        for metric, vals in sorted(items.items()):
            if not vals:
                continue
            s = sorted(vals)
            out[metric] = {
                "count": len(s),
                "p50_ms": self._percentile(s, 50),
                "p95_ms": self._percentile(s, 95),
                "p99_ms": self._percentile(s, 99),
                "max_ms": round(s[-1], 2),
            }
        return out

    def reset(self) -> None:
        with self._lock:
            self._samples.clear()


_perf: PerfMonitor | None = None


def get_perf() -> PerfMonitor:
    global _perf
    if _perf is None:
        _perf = PerfMonitor()
    return _perf
