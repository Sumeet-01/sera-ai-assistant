"""
S.E.R.A. OS — AsyncIO Event Bus
Internal pub/sub for decoupled communication between components.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Any, Callable, Coroutine

from loguru import logger


class EventBus:
    """Async event bus for internal component communication."""

    def __init__(self):
        self._subscribers: dict[str, list[Callable[..., Coroutine]]] = defaultdict(list)
        self._event_log: list[dict] = []
        self._max_log_size: int = 1000

    def subscribe(self, event_type: str, handler: Callable[..., Coroutine]) -> None:
        """Subscribe to an event type."""
        self._subscribers[event_type].append(handler)
        logger.debug("Event subscriber added: {} → {}", event_type, handler.__name__)

    def unsubscribe(self, event_type: str, handler: Callable[..., Coroutine]) -> None:
        """Unsubscribe from an event type."""
        if handler in self._subscribers[event_type]:
            self._subscribers[event_type].remove(handler)

    async def emit(self, event_type: str, data: Any = None) -> None:
        """Emit an event to all subscribers."""
        # Log the event
        event_record = {
            "type": event_type,
            "data": str(data)[:200] if data else None,
        }
        self._event_log.append(event_record)
        if len(self._event_log) > self._max_log_size:
            self._event_log = self._event_log[-self._max_log_size:]

        handlers = self._subscribers.get(event_type, [])
        if not handlers:
            return

        # Fire all handlers concurrently
        tasks = []
        for handler in handlers:
            try:
                tasks.append(asyncio.create_task(handler(data)))
            except Exception as e:
                logger.error("Event handler error ({}): {}", handler.__name__, e)

        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def get_event_log(self, limit: int = 50) -> list[dict]:
        """Get recent event log entries."""
        return self._event_log[-limit:]


# Global event bus instance
event_bus = EventBus()
