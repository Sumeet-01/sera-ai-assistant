"""DONNA conversation latency benchmark (baseline + regression checks).

Measures, with medians:
  * HTTP /health, /voices latency (TestClient, in-process transport)
  * build_prompt / clean_final_response / resolve_identity cost
  * Deterministic greeting via run_agent (includes classify+retrieve
    in the pre-optimization pipeline — the regression signal)
  * Greeting via WebSocket /ws/{dev} end-to-end (connect reuse)

Usage: backend/.venv/bin/python scripts/benchmark_conversation.py
Writes messages for the benchmark greetings into the dev user's
sessions (same as any chat). No TTS/STT/cloud-LLM chat calls are made
except intent classification + embeddings inside retrieve_context.
"""

from __future__ import annotations

import asyncio
import json
import pathlib
import statistics
import sys
import time
import uuid

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))


def _median_ms(fn, runs=5):
    samples = []
    for _ in range(runs):
        t0 = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - t0) * 1000)
    return round(statistics.median(samples), 2)


async def _run_agent_greeting_ms(runs=3):
    from backend.agents.donna_agent import run_agent
    from backend.identity.store import DEV_USER_ID
    samples = []
    for _ in range(runs):
        t0 = time.perf_counter()
        r = await run_agent(DEV_USER_ID, str(uuid.uuid4()), "Hey Donna")
        assert "Sumeet" in r["response"], r["response"]
        samples.append((time.perf_counter() - t0) * 1000)
    return round(statistics.median(samples), 1)


def main() -> None:
    from fastapi.testclient import TestClient

    from backend.agents.donna_agent import DonnaState, build_prompt, clean_final_response
    from backend.core.personality import resolve_identity
    from backend.identity.store import DEV_USER_ID
    from backend.main import app

    out: dict = {}

    with TestClient(app, raise_server_exceptions=False) as client:
        out["http_health_ms"] = _median_ms(lambda: client.get("/health"))
        out["http_voices_ms"] = _median_ms(lambda: client.get("/api/v1/voices"))

        # WebSocket greeting e2e (connected socket reused across runs).
        ws_samples = []
        with client.websocket_connect(f"/ws/{DEV_USER_ID}") as ws:
            for _ in range(3):
                t0 = time.perf_counter()
                ws.send_json({"type": "chat", "text": "Hey Donna",
                              "session_id": str(uuid.uuid4()),
                              "persona": "donna", "language": "hinglish"})
                while True:
                    msg = ws.receive_json()
                    if msg.get("event") == "response_done":
                        break
                ws_samples.append((time.perf_counter() - t0) * 1000)
        out["ws_greeting_e2e_ms"] = round(statistics.median(ws_samples), 1)

    state = DonnaState(user_id=DEV_USER_ID, session_id=str(uuid.uuid4()), message="hello")
    out["build_prompt_ms"] = _median_ms(lambda: build_prompt(state))
    out["resolve_identity_ms"] = _median_ms(lambda: resolve_identity(DEV_USER_ID))
    out["clean_final_response_ms"] = _median_ms(
        lambda: clean_final_response("Namaste Sumeet, main check karta hoon.", state.identity))

    out["run_agent_greeting_ms"] = asyncio.run(_run_agent_greeting_ms())

    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
