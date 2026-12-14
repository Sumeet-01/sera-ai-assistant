"""
S.E.R.A. OS — Thermal Safety Monitor
MacBook Air M5 (fanless) — critical for sustained inference.

Uses powermetrics (macOS) to read CPU die temperature.
Falls back to psutil (cross-platform) for Linux/Windows.

Thresholds:
  SAFE:     < 75°C  — full performance
  WARM:     75–82°C — reduce inference parallelism  
  HOT:      82–88°C — pause generation, warn user
  CRITICAL: > 88°C  — emergency stop, wait 30s

Design: async-safe singleton, cached readings (5s TTL).
Never blocks the event loop — runs temperature read in thread pool.
"""

from __future__ import annotations

import asyncio
import platform
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from loguru import logger


class ThermalState(str, Enum):
    SAFE = "safe"          # < 75°C
    WARM = "warm"          # 75–82°C
    HOT = "hot"            # 82–88°C
    CRITICAL = "critical"  # > 88°C
    UNKNOWN = "unknown"    # Cannot read temperature


@dataclass
class ThermalReading:
    cpu_temp_c: float
    state: ThermalState
    timestamp: float = field(default_factory=time.time)
    source: str = "unknown"

    @property
    def age_seconds(self) -> float:
        return time.time() - self.timestamp

    @property
    def should_pause_inference(self) -> bool:
        return self.state in (ThermalState.HOT, ThermalState.CRITICAL)

    @property
    def should_reduce_load(self) -> bool:
        return self.state in (ThermalState.WARM, ThermalState.HOT, ThermalState.CRITICAL)

    def as_dict(self) -> dict:
        return {
            "cpu_temp_c": round(self.cpu_temp_c, 1),
            "state": self.state.value,
            "should_pause_inference": self.should_pause_inference,
            "should_reduce_load": self.should_reduce_load,
            "source": self.source,
            "age_seconds": round(self.age_seconds, 1),
        }


def _classify_temp(temp_c: float) -> ThermalState:
    if temp_c < 75.0:
        return ThermalState.SAFE
    elif temp_c < 82.0:
        return ThermalState.WARM
    elif temp_c < 88.0:
        return ThermalState.HOT
    else:
        return ThermalState.CRITICAL


def _read_temp_macos() -> Optional[float]:
    """
    Read CPU temperature via powermetrics on macOS.
    Requires sudo OR the process running with sufficient entitlements.
    Falls back to smc-based approach if powermetrics fails.
    """
    import subprocess
    import json

    try:
        # powermetrics: sample for 100ms, output JSON
        result = subprocess.run(
            ["sudo", "-n", "powermetrics", "-n", "1", "-i", "100",
             "--samplers", "smc", "-f", "json"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode == 0 and result.stdout:
            # powermetrics outputs one JSON object per sample
            # Take the last complete JSON block
            lines = result.stdout.strip().split("\n")
            for line in reversed(lines):
                line = line.strip()
                if line.startswith("{"):
                    try:
                        data = json.loads(line)
                        # Look for CPU die temp in thermal sensors
                        temps = data.get("thermal_pressure", {})
                        smc = data.get("smc", {})
                        if isinstance(smc, dict):
                            for key, val in smc.items():
                                if "cpu" in key.lower() and isinstance(val, (int, float)):
                                    if 20 < val < 120:  # Sanity check
                                        return float(val)
                    except (json.JSONDecodeError, KeyError):
                        continue
    except (subprocess.TimeoutExpired, FileNotFoundError, PermissionError):
        pass

    # Fallback: try reading via osx-cpu-temp or iStats if available
    try:
        result = subprocess.run(
            ["osx-cpu-temp"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        if result.returncode == 0:
            temp_str = result.stdout.strip().replace("°C", "").strip()
            return float(temp_str)
    except (subprocess.TimeoutExpired, FileNotFoundError, ValueError):
        pass

    return None


def _read_temp_psutil() -> Optional[float]:
    """
    Cross-platform temperature reading via psutil.
    Works on Linux with sensors. Limited on macOS/Windows.
    """
    try:
        import psutil
        temps = psutil.sensors_temperatures()
        if not temps:
            return None

        # Priority order for different platforms
        priority_keys = ["coretemp", "k10temp", "acpitz", "cpu_thermal", "cpu-thermal"]
        for key in priority_keys:
            if key in temps:
                readings = temps[key]
                if readings:
                    # Average all core readings
                    values = [r.current for r in readings if r.current and 20 < r.current < 120]
                    if values:
                        return sum(values) / len(values)

        # Try any available sensor
        for key, readings in temps.items():
            values = [r.current for r in readings if r.current and 20 < r.current < 120]
            if values:
                return sum(values) / len(values)

    except (AttributeError, ImportError):
        pass

    return None


async def _async_read_temp() -> ThermalReading:
    """Read temperature in thread pool to avoid blocking event loop."""
    loop = asyncio.get_event_loop()
    system = platform.system()

    if system == "Darwin":
        temp = await loop.run_in_executor(None, _read_temp_macos)
        source = "powermetrics"
    else:
        temp = await loop.run_in_executor(None, _read_temp_psutil)
        source = "psutil"

    # psutil fallback for macOS if powermetrics failed
    if temp is None and system == "Darwin":
        temp = await loop.run_in_executor(None, _read_temp_psutil)
        source = "psutil_fallback"

    if temp is None:
        # Return a safe-assumed reading — we just can't tell
        logger.debug("Thermal sensor unavailable — assuming safe temperature")
        return ThermalReading(
            cpu_temp_c=45.0,
            state=ThermalState.UNKNOWN,
            source="unavailable",
        )

    state = _classify_temp(temp)
    if state == ThermalState.HOT:
        logger.warning("⚠️  CPU temperature {}°C — pausing heavy inference", round(temp, 1))
    elif state == ThermalState.CRITICAL:
        logger.error("🔥 CPU temperature {}°C CRITICAL — emergency throttle", round(temp, 1))

    return ThermalReading(cpu_temp_c=temp, state=state, source=source)


class ThermalMonitor:
    """
    Singleton thermal monitor with 5-second cached readings.
    Safe to call from any async context.
    """

    _CACHE_TTL = 5.0  # seconds

    def __init__(self):
        self._last_reading: Optional[ThermalReading] = None
        self._lock = asyncio.Lock()

    async def get_reading(self) -> ThermalReading:
        """Return cached or fresh temperature reading."""
        # Return cache if fresh
        if self._last_reading and self._last_reading.age_seconds < self._CACHE_TTL:
            return self._last_reading

        async with self._lock:
            # Double-check after acquiring lock
            if self._last_reading and self._last_reading.age_seconds < self._CACHE_TTL:
                return self._last_reading

            reading = await _async_read_temp()
            self._last_reading = reading
            return reading

    async def is_safe_for_inference(self) -> bool:
        """Quick check — safe to run heavy local model inference?"""
        reading = await self.get_reading()
        return not reading.should_pause_inference

    async def wait_until_safe(self, max_wait: float = 60.0) -> bool:
        """
        Block until temperature drops to safe level.
        Returns True if safe, False if timed out.
        Used before starting long inference runs.
        """
        start = time.time()
        while time.time() - start < max_wait:
            if await self.is_safe_for_inference():
                return True
            logger.info("Thermal hold — waiting for temperature to drop…")
            await asyncio.sleep(5.0)
        return False


# ── Singleton ─────────────────────────────────────────────────────────────────

_monitor: Optional[ThermalMonitor] = None


def get_thermal_monitor() -> ThermalMonitor:
    global _monitor
    if _monitor is None:
        _monitor = ThermalMonitor()
    return _monitor
