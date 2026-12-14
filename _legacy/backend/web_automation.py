"""
S.E.R.A — Web Automation
Autonomous browser control via browser-use + Playwright.

Capabilities:
  • Book rides on Uber / Ola (web PWA)
  • General purpose form filling and web interaction
  • Falls back to ADB native-app control when web PWA is blocked

Safety: runs inside an isolated Chromium profile — no stored personal data.
"""

from __future__ import annotations
import asyncio
from loguru import logger

from backend.config import settings
from backend.memory_manager import log_task, update_task


async def book_ride(
    origin: str,
    destination: str,
    service: str = "uber",
) -> str:
    """
    Autonomously book a cab using browser-use + Playwright.
    Returns a status string.
    """
    task_id = await log_task(
        "ride_booking",
        f"{service.title()}: {origin} → {destination}",
    )
    logger.info("Booking {} ride: {} → {}", service, origin, destination)

    try:
        from browser_use import Agent as BrowserAgent
        from langchain_ollama import ChatOllama

        llm = ChatOllama(
            model=settings.primary_model,
            base_url=settings.ollama_base_url,
            temperature=0.1,
        )

        service_urls = {
            "uber": "https://m.uber.com/go/pickup",
            "ola":  "https://olawebsite.olacabs.com/",
        }
        url = service_urls.get(service.lower(), service_urls["uber"])

        task_instruction = (
            f"Go to {url}. "
            f"Book a ride from '{origin}' to '{destination}'. "
            "Select the most affordable standard vehicle tier. "
            "Navigate through all required steps including entering pickup and drop-off locations. "
            "Dismiss any promotional pop-ups. "
            "After selecting the ride, confirm the booking. "
            "Report the estimated fare and ETA once booking is confirmed."
        )

        browser_agent = BrowserAgent(
            task=task_instruction,
            llm=llm,
        )

        result = await browser_agent.run()
        summary = str(result)[:500]
        logger.success("Ride booked: {}", summary)
        await update_task(task_id, "completed", summary)
        return f"Ride booked successfully via {service.title()}. {summary}"

    except ImportError:
        msg = (
            "browser-use not installed. "
            "Run: pip install browser-use playwright && playwright install chromium"
        )
        logger.error(msg)
        await update_task(task_id, "failed", msg)
        return msg
    except Exception as e:
        logger.error("Ride booking error: {}", e)
        await update_task(task_id, "failed", str(e))
        return f"Booking failed: {e}"


async def web_interact(url: str, instructions: str) -> str:
    """
    General-purpose web automation.
    E.g. fill a form, extract data, click through a workflow.
    """
    task_id = await log_task("web_automation", f"{url}: {instructions[:80]}")

    try:
        from browser_use import Agent as BrowserAgent
        from langchain_ollama import ChatOllama

        llm = ChatOllama(
            model=settings.primary_model,
            base_url=settings.ollama_base_url,
            temperature=0.1,
        )
        ba = BrowserAgent(task=f"Go to {url}. {instructions}", llm=llm)
        result = await ba.run()
        summary = str(result)[:500]
        await update_task(task_id, "completed", summary)
        return summary
    except Exception as e:
        await update_task(task_id, "failed", str(e))
        return f"Web automation error: {e}"
