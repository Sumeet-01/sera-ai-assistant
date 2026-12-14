"""
S.E.R.A. OS — Desktop Automation
PyAutoGUI-based desktop control with safety controls.
"""

from __future__ import annotations

import platform
from typing import Optional

from loguru import logger

from backend.core.safety import safety_manager


class DesktopAutomation:
    """Desktop automation via PyAutoGUI."""

    def __init__(self):
        self._available = False
        self._pyautogui = None
        self._init()

    def _init(self):
        try:
            import pyautogui
            pyautogui.FAILSAFE = True  # Move mouse to corner to abort
            pyautogui.PAUSE = 0.5     # Half-second pause between actions
            self._pyautogui = pyautogui
            self._available = True
            logger.info("PyAutoGUI available (platform: {})", platform.system())
        except ImportError:
            logger.info("PyAutoGUI not installed. Desktop automation disabled.")
        except Exception as e:
            logger.warning("PyAutoGUI init failed: {}", e)

    async def screenshot(self, path: str = "/tmp/sera_desktop.png") -> str:
        """Take a desktop screenshot."""
        if not self._available:
            return "Desktop automation not available."

        safety_manager.log_execution(
            user_id="system",
            action_type="screenshot",
            action_detail={"path": path},
        )

        try:
            img = self._pyautogui.screenshot()
            img.save(path)
            return f"Desktop screenshot saved: {path}"
        except Exception as e:
            return f"Screenshot error: {e}"

    async def get_screen_size(self) -> dict:
        """Get screen dimensions."""
        if not self._available:
            return {"width": 0, "height": 0}
        size = self._pyautogui.size()
        return {"width": size.width, "height": size.height}

    async def get_mouse_position(self) -> dict:
        """Get current mouse position."""
        if not self._available:
            return {"x": 0, "y": 0}
        pos = self._pyautogui.position()
        return {"x": pos.x, "y": pos.y}

    async def move_mouse(self, x: int, y: int) -> str:
        """Move mouse to position."""
        if not self._available:
            return "Desktop automation not available."
        if safety_manager.requires_approval("click_element"):
            return f"⚠️ Mouse movement requires approval in {safety_manager.mode.value} mode."
        self._pyautogui.moveTo(x, y, duration=0.3)
        return f"Mouse moved to ({x}, {y})"

    async def click_at(self, x: int, y: int) -> str:
        """Click at position."""
        if not self._available:
            return "Desktop automation not available."
        if safety_manager.requires_approval("click_element"):
            return f"⚠️ Click requires approval: ({x}, {y})"

        safety_manager.log_execution(
            user_id="system",
            action_type="click_element",
            action_detail={"x": x, "y": y},
        )
        self._pyautogui.click(x, y)
        return f"Clicked at ({x}, {y})"

    async def hotkey(self, *keys: str) -> str:
        """Press hotkey combination."""
        if not self._available:
            return "Desktop automation not available."
        if safety_manager.requires_approval("click_element"):
            return f"⚠️ Hotkey requires approval: {'+'.join(keys)}"
        self._pyautogui.hotkey(*keys)
        return f"Hotkey pressed: {'+'.join(keys)}"

    @property
    def is_available(self) -> bool:
        return self._available


# Singleton
_desktop: DesktopAutomation | None = None


def get_desktop() -> DesktopAutomation:
    global _desktop
    if _desktop is None:
        _desktop = DesktopAutomation()
    return _desktop
