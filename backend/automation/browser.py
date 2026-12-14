"""
S.E.R.A. OS — Browser Automation
Playwright-based browser automation with safety controls.
"""

from __future__ import annotations

from typing import Optional

from loguru import logger

from backend.core.safety import safety_manager


class BrowserAutomation:
    """Headless browser automation via Playwright."""

    def __init__(self):
        self._browser = None
        self._page = None
        self._available = False

    async def launch(self):
        """Launch browser instance."""
        try:
            from playwright.async_api import async_playwright
            pw = await async_playwright().start()
            self._browser = await pw.chromium.launch(headless=True)
            self._page = await self._browser.new_page()
            self._available = True
            logger.success("Playwright browser launched")
        except ImportError:
            logger.warning("Playwright not installed. Run: pip install playwright && playwright install chromium")
            self._available = False
        except Exception as e:
            logger.error("Browser launch failed: {}", e)
            self._available = False

    async def navigate(self, url: str) -> str:
        """Navigate to URL and return page title."""
        if not self._available or not self._page:
            return "Browser not available. Install playwright first."

        safety_manager.log_execution(
            user_id="system",
            action_type="navigate_url",
            action_detail={"url": url},
        )

        try:
            await self._page.goto(url, wait_until="networkidle", timeout=30000)
            title = await self._page.title()
            return f"Navigated to: {title} ({url})"
        except Exception as e:
            return f"Navigation error: {e}"

    async def screenshot(self, path: str = "/tmp/sera_screenshot.png") -> str:
        """Take a screenshot of current page."""
        if not self._available or not self._page:
            return "Browser not available."
        try:
            await self._page.screenshot(path=path)
            return f"Screenshot saved: {path}"
        except Exception as e:
            return f"Screenshot error: {e}"

    async def get_text(self) -> str:
        """Extract visible text from page."""
        if not self._available or not self._page:
            return "Browser not available."
        try:
            text = await self._page.inner_text("body")
            return text[:5000]  # Limit output
        except Exception as e:
            return f"Text extraction error: {e}"

    async def click(self, selector: str) -> str:
        """Click an element (requires approval in supervised mode)."""
        if not self._available or not self._page:
            return "Browser not available."

        if safety_manager.requires_approval("click_element"):
            return f"⚠️ Click action requires approval: {selector}"

        try:
            await self._page.click(selector, timeout=5000)
            return f"Clicked: {selector}"
        except Exception as e:
            return f"Click error: {e}"

    async def type_text(self, selector: str, text: str) -> str:
        """Type text into a field."""
        if not self._available or not self._page:
            return "Browser not available."

        if safety_manager.requires_approval("type_text"):
            return f"⚠️ Type action requires approval: {selector}"

        try:
            await self._page.fill(selector, text)
            return f"Typed into: {selector}"
        except Exception as e:
            return f"Type error: {e}"

    async def close(self):
        """Close browser."""
        if self._browser:
            await self._browser.close()
            self._available = False


# Module-level instance
_browser: BrowserAutomation | None = None


async def get_browser() -> BrowserAutomation:
    global _browser
    if _browser is None:
        _browser = BrowserAutomation()
        await _browser.launch()
    return _browser
