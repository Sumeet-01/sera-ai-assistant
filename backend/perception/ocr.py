"""
S.E.R.A. OS — OCR Perception
Text extraction from images.
Phase 1: Uses Claude Vision. Full dedicated OCR in Phase 2.
"""

from __future__ import annotations

from backend.perception.vision import analyze_screenshot


async def extract_text(image_data: bytes, user_id: str) -> str:
    """Extract text from an image using Claude Vision OCR mode."""
    result = await analyze_screenshot(
        image_data=image_data,
        question="Extract and return ALL text visible in this image, preserving formatting.",
        user_id=user_id,
    )
    return result.get("answer", "")
