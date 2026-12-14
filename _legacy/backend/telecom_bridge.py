"""
S.E.R.A — Telecom Bridge
Handles SMS and call interception via Android gateway phone.

SMS flow  : Android (Termux SMS-Gate) → POST /telecom/sms  → LLM → reply via ADB
Call flow : Android (SIPDroid/Linphone) → POST /telecom/call → Whisper STT → LLM → Kokoro TTS → SIP

Webhook auth: Bearer token in Authorization header (set ANDROID_WEBHOOK_TOKEN in .env)
"""

from __future__ import annotations
import asyncio
from datetime import datetime
from loguru import logger

from fastapi import APIRouter, Request, HTTPException, Header
from pydantic import BaseModel

from backend.config import settings
from backend.agent_core import agent
from backend.audio_engine import synthesise_speech
from backend.memory_manager import log_task, update_task
from backend.device_manager import adb_bridge


router = APIRouter(prefix="/telecom", tags=["Telecom"])


# ── Pydantic schemas ──────────────────────────────────────────────────────────

class IncomingSMS(BaseModel):
    from_number: str
    message: str
    timestamp: str = ""


class IncomingCall(BaseModel):
    from_number: str
    caller_name: str = "Unknown"
    audio_url: str = ""          # URL to raw audio from SIP gateway (optional)


# ── Webhook auth ──────────────────────────────────────────────────────────────

def _verify_token(authorization: str | None) -> None:
    expected = f"Bearer {settings.android_webhook_token}"
    if authorization != expected:
        raise HTTPException(status_code=401, detail="Invalid webhook token.")


# ── SMS handler ───────────────────────────────────────────────────────────────

@router.post("/sms")
async def handle_incoming_sms(
    sms: IncomingSMS,
    authorization: str | None = Header(default=None),
):
    _verify_token(authorization)
    logger.info("Incoming SMS from {}: {}", sms.from_number, sms.message[:80])

    task_id = await log_task(
        "sms_reply",
        f"SMS from {sms.from_number}: {sms.message[:100]}",
    )

    # Build context-aware reply
    prompt = (
        f"A text message arrived from phone number {sms.from_number}:\n\n"
        f"\"{sms.message}\"\n\n"
        "Generate an appropriate, concise reply on my behalf. "
        "Keep it natural and brief (SMS length). Do not add any prefixes."
    )

    reply_parts: list[str] = []
    async for token in agent.run(
        user_input=prompt,
        session_id=f"sms_{sms.from_number}",
        language=settings.default_language,
        stream=False,
    ):
        reply_parts.append(token)

    reply = "".join(reply_parts).strip()
    logger.info("SMS reply to {}: {}", sms.from_number, reply[:80])

    # Send reply via ADB
    await adb_bridge.send_sms(sms.from_number, reply)
    await update_task(task_id, "completed", reply[:200])

    return {"status": "replied", "reply": reply}


# ── Incoming call handler ─────────────────────────────────────────────────────

@router.post("/call")
async def handle_incoming_call(
    call: IncomingCall,
    authorization: str | None = Header(default=None),
):
    """
    Invoked by the SIP gateway when a call arrives.
    Returns TTS audio that the gateway plays to the caller.
    """
    _verify_token(authorization)
    logger.info("Incoming call from {} ({})", call.from_number, call.caller_name)

    task_id = await log_task(
        "call_intercept",
        f"Call from {call.caller_name} ({call.from_number})",
    )

    greeting = (
        f"Someone named {call.caller_name} is calling from {call.from_number}. "
        "Generate a brief, professional greeting to answer this call on my behalf. "
        "Ask them to state their purpose and tell them the user will be with them shortly."
    )

    reply_parts: list[str] = []
    async for token in agent.run(
        user_input=greeting,
        session_id=f"call_{call.from_number}",
        language="english",
        stream=False,
    ):
        reply_parts.append(token)

    reply_text = "".join(reply_parts).strip()
    wav_bytes = await synthesise_speech(reply_text, voice="donna")

    await update_task(task_id, "intercepted", reply_text[:200])

    return {
        "status": "intercepted",
        "reply_text": reply_text,
        "audio_b64": __import__("base64").b64encode(wav_bytes).decode(),
    }


# ── Notify frontend of incoming call (called from WebSocket broadcast) ─────────

async def notify_incoming_call(ws_broadcast_fn, caller_name: str, number: str) -> None:
    """
    Fire a WebSocket event to the frontend so the holographic call overlay appears.
    """
    await ws_broadcast_fn(
        event="incoming_call",
        data={"caller_name": caller_name, "number": number, "timestamp": datetime.utcnow().isoformat()},
    )
