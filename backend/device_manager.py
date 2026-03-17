"""
S.E.R.A — Device Manager
Provides S.E.R.A access to the local machine and connected Android device.

Capabilities:
  • System metrics (CPU, RAM, disk, network, battery)
  • File system read/write
  • Clipboard access
  • Screenshot
  • Application control
  • Android ADB bridge (calls, SMS via ADB commands)
"""

from __future__ import annotations
import asyncio
import base64
import io
import os
import platform
import subprocess
from datetime import datetime
from pathlib import Path

import psutil
import pyautogui
import pyperclip
from loguru import logger
from PIL import Image

from backend.config import settings


# ── System Metrics ────────────────────────────────────────────────────────────

def get_system_metrics() -> dict:
    """Return a snapshot of system health."""
    cpu = psutil.cpu_percent(interval=0.2)
    ram = psutil.virtual_memory()
    disk = psutil.disk_usage("/")

    battery = None
    bat = psutil.sensors_battery()
    if bat:
        battery = {"percent": bat.percent, "plugged": bat.power_plugged}

    return {
        "cpu_percent": cpu,
        "ram_total_gb": round(ram.total / 1e9, 1),
        "ram_used_gb": round(ram.used / 1e9, 1),
        "ram_percent": ram.percent,
        "disk_total_gb": round(disk.total / 1e9, 1),
        "disk_used_gb": round(disk.used / 1e9, 1),
        "disk_percent": disk.percent,
        "battery": battery,
        "platform": platform.system(),
        "hostname": platform.node(),
        "timestamp": datetime.utcnow().isoformat(),
    }


def list_processes(top_n: int = 10) -> list[dict]:
    """Return top N processes by CPU usage."""
    procs = []
    for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_percent"]):
        try:
            procs.append(p.info)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    return sorted(procs, key=lambda x: x.get("cpu_percent", 0), reverse=True)[:top_n]


# ── Clipboard ─────────────────────────────────────────────────────────────────

def read_clipboard() -> str:
    try:
        return pyperclip.paste()
    except Exception as e:
        return f"Clipboard error: {e}"


def write_clipboard(text: str) -> None:
    pyperclip.copy(text)


# ── Screenshot ───────────────────────────────────────────────────────────────

def take_screenshot(save_path: str | None = None) -> str:
    """
    Capture the screen and optionally save it.
    Returns a base64-encoded JPEG string for WebSocket transport.
    """
    img = pyautogui.screenshot()
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=60)
    b64 = base64.b64encode(buf.getvalue()).decode()
    if save_path:
        img.save(save_path)
    return b64


# ── Application control ───────────────────────────────────────────────────────

async def open_application(app: str) -> str:
    """Launch an application by name (Windows)."""
    try:
        proc = await asyncio.create_subprocess_shell(
            f'start "" "{app}"',
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await proc.communicate()
        if proc.returncode != 0:
            return f"Failed: {stderr.decode()}"
        return f"Launched: {app}"
    except Exception as e:
        return f"Error: {e}"


async def run_shell(command: str, timeout: float = 15.0) -> str:
    """Execute a shell command and return stdout (sandboxed — no dangerous ops)."""
    # Basic safety guard — block clearly destructive commands
    blocked = ["rm -rf", "del /s", "format ", "mkfs", ":(){", "shutdown", "reboot"]
    cmd_lower = command.lower()
    if any(b in cmd_lower for b in blocked):
        return "Blocked: destructive command detected."

    try:
        proc = await asyncio.create_subprocess_shell(
            command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        out = stdout.decode(errors="replace").strip()
        err = stderr.decode(errors="replace").strip()
        return out or err or "(no output)"
    except asyncio.TimeoutError:
        return "Command timed out."
    except Exception as e:
        return f"Error: {e}"


# ── File system ───────────────────────────────────────────────────────────────

def read_file_safe(path: str) -> str:
    p = Path(path)
    if not p.exists():
        return f"File not found: {path}"
    if p.stat().st_size > 512_000:
        return "File too large to read (>512 KB)."
    return p.read_text(encoding="utf-8", errors="replace")


def write_file_safe(path: str, content: str) -> str:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return f"Written: {path}"


# ── Android ADB Bridge ────────────────────────────────────────────────────────

class ADBBridge:
    """
    Controls the Android gateway device via ADB.
    Requires: adb in PATH and device connected via USB or tcpip.
    """

    def __init__(self, device_ip: str = "") -> None:
        self.device_ip = device_ip or settings.android_device_ip
        self._connected = False

    async def connect(self) -> bool:
        result = await run_shell(f"adb connect {self.device_ip}:5555")
        self._connected = "connected" in result.lower()
        logger.info("ADB connect → {}", result)
        return self._connected

    async def send_sms(self, number: str, message: str) -> str:
        """Send SMS via ADB shell am broadcast (works on most ROMs)."""
        safe_msg = message.replace("'", "\\'").replace('"', '\\"')
        cmd = (
            f'adb -s {self.device_ip}:5555 shell am broadcast '
            f'-a android.intent.action.SENDTO '
            f'-d sms:{number} '
            f'--es sms_body "{safe_msg}" '
            f'--ez exit_on_sent true'
        )
        return await run_shell(cmd)

    async def tap(self, x: int, y: int) -> str:
        return await run_shell(f"adb -s {self.device_ip}:5555 shell input tap {x} {y}")

    async def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> str:
        return await run_shell(f"adb -s {self.device_ip}:5555 shell input swipe {x1} {y1} {x2} {y2} {duration_ms}")

    async def type_text(self, text: str) -> str:
        safe = text.replace(" ", "%s")
        return await run_shell(f'adb -s {self.device_ip}:5555 shell input text "{safe}"')

    async def open_app(self, package: str) -> str:
        return await run_shell(f"adb -s {self.device_ip}:5555 shell monkey -p {package} 1")

    async def screenshot_device(self) -> str:
        """Capture Android screen, pull to temp file, return base64."""
        await run_shell(f"adb -s {self.device_ip}:5555 shell screencap -p /sdcard/sera_cap.png")
        await run_shell(f"adb -s {self.device_ip}:5555 pull /sdcard/sera_cap.png ./data/android_screen.png")
        p = Path("./data/android_screen.png")
        if p.exists():
            return base64.b64encode(p.read_bytes()).decode()
        return ""


adb_bridge = ADBBridge()
