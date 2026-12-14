"""
S.E.R.A. OS — Structured Logging
JSON-formatted logging with request ID tracking.
"""

from __future__ import annotations

import sys

from loguru import logger

from backend.core.config import settings


def setup_logging() -> None:
    """Configure structured logging with loguru."""
    # Remove default handler
    logger.remove()

    # Console handler with color
    log_format = (
        "<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | "
        "<level>{level: <8}</level> | "
        "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> | "
        "<level>{message}</level>"
    )

    logger.add(
        sys.stderr,
        format=log_format,
        level=settings.log_level.upper(),
        colorize=True,
        backtrace=True,
        diagnose=settings.debug,
    )

    # Suppress overly verbose loggers
    import logging
    for name in ["httpx", "httpcore", "urllib3", "watchfiles"]:
        logging.getLogger(name).setLevel(logging.WARNING)

    logger.info("Logging initialized (level={})", settings.log_level.upper())
