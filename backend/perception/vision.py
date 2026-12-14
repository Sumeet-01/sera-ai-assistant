"""
S.E.R.A. OS — Vision Perception
Image/screenshot analysis via Claude Vision.
Phase 1: Basic implementation. Full in Phase 2.
"""

from __future__ import annotations

import base64
import io

from loguru import logger
from PIL import Image

from backend.core.config import settings
from backend.core.ollama_client import get_ollama


async def analyze_screenshot(
    image_data: bytes,
    question: str,
    user_id: str,
    complexity: str = "low",
) -> dict:
    """Analyze an image using local Ollama Vision with dynamic routing."""
    try:
        ollama = get_ollama()
        if not await ollama.is_healthy():
            return {
                "answer": "Vision analysis failed: Ollama is not running.",
                "status": "error",
            }

        b64_image = base64.b64encode(image_data).decode("utf-8")

        # Dynamic model routing based on complexity
        # MiniCPM-V is lighter and faster for basic UI tasks
        # LLaVA:7b is used for high-complexity visual reasoning
        vision_model = "minicpm-v" if complexity == "low" else "llava:7b"
        
        prompt = f"Analyze this screenshot and answer the question concisely.\nQuestion: {question}"

        response_text = await ollama.generate(
            prompt=prompt,
            model=vision_model,
            images=[b64_image]
        )

        return {
            "answer": response_text,
            "status": "ok",
            "model": vision_model,
        }

    except Exception as e:
        logger.error("Vision analysis error: {}", e)
        return {
            "answer": f"Vision analysis failed: {e}",
            "status": "error",
        }


async def extract_text_ocr(image_data: bytes) -> str:
    """Extract text from an image using PyTesseract."""
    try:
        import pytesseract
        image = Image.open(io.BytesIO(image_data))
        text = pytesseract.image_to_string(image)
        return text.strip()
    except ImportError:
        logger.warning("pytesseract not installed.")
        return ""
    except Exception as e:
        logger.error("OCR error: {}", e)
        return ""

async def read_screen(question: str = "What is visible on the screen?", complexity: str = "low") -> str:
    """Capture screen and analyze it using hybrid VLM + OCR approach."""
    from backend.automation.desktop import get_desktop
    desktop = get_desktop()
    
    if not desktop.is_available:
        return "Screen reading requires desktop automation to be enabled."
        
    path = "/tmp/sera_vision_tmp.png"
    await desktop.screenshot(path)
    
    try:
        with open(path, "rb") as f:
            image_data = f.read()
            
        # OCR Fallback for precision text extraction (dense UI, terminal, code)
        ocr_text = await extract_text_ocr(image_data)
        
        # Multimodal Vision Contextual Understanding
        vision_result = await analyze_screenshot(image_data, question, "system", complexity)
        
        final_answer = vision_result.get("answer", "")
        if ocr_text:
            # Intelligently merge: VLM provides context, OCR provides exact string matches
            final_answer += f"\n\n--- OCR Exact Text Overlay ---\n{ocr_text[:2000]}"
            
        return final_answer
    except Exception as e:
        return f"Screen reading failed: {e}"
