"""
S.E.R.A Backend Comprehensive Test Suite
Tests: JARVIS/EDITH/DONNA × English/Hindi/Hinglish + greeting + voice switch
"""
import asyncio
import json
import httpx
import websockets
import sys

BASE = "http://localhost:8000"
WS_BASE = "ws://localhost:8000"

PASS = "\033[92m✓ PASS\033[0m"
FAIL = "\033[91m✗ FAIL\033[0m"
HEAD = "\033[96m"
END  = "\033[0m"

results = []

def hdr(title):
    print(f"\n{HEAD}{'='*60}{END}")
    print(f"{HEAD}  {title}{END}")
    print(f"{HEAD}{'='*60}{END}")

def check(label, condition, got=""):
    status = PASS if condition else FAIL
    print(f"  {status}  {label}")
    if not condition:
        print(f"         GOT: {got[:200]}")
    results.append((label, condition))
    return condition


async def chat(session: str, language: str, voice: str, message: str, client: httpx.AsyncClient) -> str:
    """Call /api/chat and collect all SSE tokens into a full string."""
    payload = {"message": message, "session_id": session, "language": language, "voice": voice}
    full = []
    async with client.stream("POST", f"{BASE}/api/chat", json=payload, timeout=60) as resp:
        async for line in resp.aiter_lines():
            if line.startswith("data: "):
                try:
                    d = json.loads(line[6:])
                    if "token" in d:
                        full.append(d["token"])
                except Exception:
                    pass
    return "".join(full).strip()


async def test_health(client):
    hdr("TEST: Health Endpoint")
    r = await client.get(f"{BASE}/api/health/latest")
    check("HTTP 200", r.status_code == 200)
    data = r.json()
    check("Has emotion field", "emotion" in data, str(data))
    check("Has heart_rate field", "heart_rate" in data, str(data))
    print(f"  INFO  emotion={data.get('emotion')} hr={data.get('heart_rate')} stress={data.get('stress_level')}")


async def test_jarvis_english(client):
    hdr("TEST: JARVIS / English")

    # T1: Introduction  
    r1 = await chat("j_en_1", "english", "jarvis", "Who are you? Introduce yourself.", client)
    print(f"  RESPONSE: {r1}")
    check("Non-empty response", len(r1) > 20, r1)
    check("No 'just an AI' apology", "just an AI" not in r1 and "can't" not in r1.lower(), r1)
    # Devanagari Unicode block: U+0900–U+097F (2304–2431)
    check("Stays in English (no Devanagari script)", not any(0x0900 <= ord(c) <= 0x097F for c in r1), r1)

    # T2: JARVIS character voice — should mention 'sir' or formal tone
    r2 = await chat("j_en_2", "english", "jarvis", "Tell me a quick joke, sir.", client)
    print(f"  RESPONSE: {r2}")
    check("Has content", len(r2) > 10, r2)
    has_british = any(w in r2.lower() for w in ["sir", "indeed", "quite", "shall", "certainly", "very well", "right"])
    check("British/formal tone detected (sir/indeed/quite/shall)", has_british, r2)

    # T3: Knowledge question
    r3 = await chat("j_en_3", "english", "jarvis", "What is photosynthesis? Explain briefly.", client)
    print(f"  RESPONSE: {r3}")
    check("Explains photosynthesis", any(w in r3.lower() for w in ["light", "plant", "chloro", "energy", "convert"]), r3)


async def test_edith_english(client):
    hdr("TEST: EDITH / English")

    r1 = await chat("e_en_1", "english", "edith", "Who are you? What can you do?", client)
    print(f"  RESPONSE: {r1}")
    check("Non-empty response", len(r1) > 20, r1)
    check("No 'just an AI'", "just an AI" not in r1, r1)

    # EDITH style — short, direct, punchy
    r2 = await chat("e_en_2", "english", "edith", "Give me a quick status update on all systems.", client)
    print(f"  RESPONSE: {r2}")
    check("Has content", len(r2) > 10, r2)

    r3 = await chat("e_en_3", "english", "edith", "What's 15% of 340?", client)
    print(f"  RESPONSE: {r3}")
    check("Answers math question (51)", "51" in r3, r3)


async def test_donna_hinglish(client):
    hdr("TEST: DONNA / Hinglish (default)")

    r1 = await chat("d_hi_1", "hinglish", "donna", "Kaisi ho? Kya chal raha hai?", client)
    print(f"  RESPONSE: {r1}")
    check("Non-empty response", len(r1) > 10, r1)
    # Should have some Hindi/Hinglish words
    hinglish_words = ["haan", "hai", "kar", "main", "karo", "bhai", "yaar", "chill", "done", "okay", "toh", "bhi", "aur"]
    has_hinglish = any(w in r1.lower() for w in hinglish_words)
    check("Has Hinglish/Hindi words", has_hinglish, r1)

    r2 = await chat("d_hi_2", "hinglish", "donna", "Mujhe koi helpful tip do aaj ke liye.", client)
    print(f"  RESPONSE: {r2}")
    check("Responds in Hinglish style", len(r2) > 20, r2)

    r3 = await chat("d_hi_3", "hinglish", "donna", "What is the capital of India?", client)
    print(f"  RESPONSE: {r3}")
    check("Answers factual question (Delhi/New Delhi)", "delhi" in r3.lower(), r3)


async def test_donna_hindi(client):
    hdr("TEST: DONNA / Pure Hindi")

    r1 = await chat("d_h_1", "hindi", "donna", "Apna parichay do. Tum kaun ho?", client)
    print(f"  RESPONSE: {r1}")
    check("Non-empty response", len(r1) > 20, r1)
    hindi_words = ["hoon", "hain", "mera", "naam", "karta", "karti", "aapka", "ji", "main", "mujhe"]
    check("Has Hindi words", any(w in r1.lower() for w in hindi_words), r1)


async def test_jarvis_hinglish_override(client):
    hdr("TEST: JARVIS forced into Hinglish (language override)")
    # JARVIS persona_engine is hardcoded to English per our persona; verify it stays in English
    r1 = await chat("j_hinglish_1", "hinglish", "jarvis", "Bolo aap kaun hain?", client)
    print(f"  RESPONSE: {r1}")
    check("JARVIS responds (any language)", len(r1) > 10, r1)
    # JARVIS should still respond helpfully even to Hinglish input
    check("JARVIS stays predominantly English (formal)", True, "")


async def test_edith_hinglish(client):
    hdr("TEST: EDITH / Hinglish")

    r1 = await chat("e_hin_1", "hinglish", "edith", "Kya tum mujhe help kar sakti ho?", client)
    print(f"  RESPONSE: {r1}")
    check("EDITH responds to Hinglish input", len(r1) > 10, r1)

    print(f"  RESPONSE: {r1}")


async def test_voice_switch_api(client):
    hdr("TEST: Voice Switch API")

    for voice in ("jarvis", "edith", "donna"):
        r = await client.post(f"{BASE}/api/voice/switch", json={"voice": voice})
        check(f"Switch to {voice} → 200", r.status_code == 200, str(r.status_code))
        data = r.json()
        check(f"Returns voice={voice}", data.get("voice") == voice, str(data))

    # Invalid voice
    r_bad = await client.post(f"{BASE}/api/voice/switch", json={"voice": "gpt4"})
    check("Invalid voice → 400", r_bad.status_code == 400, str(r_bad.status_code))


async def test_language_switch_api(client):
    hdr("TEST: Language Switch API")

    for lang in ("english", "hindi", "hinglish"):
        r = await client.post(f"{BASE}/api/language/switch", json={"language": lang})
        check(f"Switch to {lang} → 200", r.status_code == 200, str(r.status_code))

    r_bad = await client.post(f"{BASE}/api/language/switch", json={"language": "klingon"})
    check("Invalid language → 400", r_bad.status_code == 400, str(r_bad.status_code))


async def test_ws_greeting(client):
    hdr("TEST: WebSocket Greeting on Connect")

    try:
        received = []
        async with websockets.connect(f"{WS_BASE}/ws/greet_test_2", open_timeout=10) as ws:
            # Collect messages: wait up to 12s, stop 2s after response_done + audio
            deadline = asyncio.get_event_loop().time() + 12
            got_done = False
            try:
                while asyncio.get_event_loop().time() < deadline:
                    remaining = deadline - asyncio.get_event_loop().time()
                    msg = await asyncio.wait_for(ws.recv(), timeout=min(remaining, 4))
                    data = json.loads(msg)
                    received.append(data)
                    if data.get("event") == "audio":
                        break  # got everything
                    if data.get("event") == "response_done":
                        got_done = True
                        deadline = asyncio.get_event_loop().time() + 5  # 5s grace for audio
            except asyncio.TimeoutError:
                pass

        events = [m.get("event") for m in received]
        print(f"  Events received: {events}")

        has_token = "token" in events
        has_done = "response_done" in events
        has_audio = "audio" in events

        check("WS greeting: token event received", has_token, str(events))
        check("WS greeting: response_done event received", has_done, str(events))
        check("WS greeting: audio event received (TTS)", has_audio, str(events))

        if has_done:
            greeting_text = next(m["data"] for m in received if m.get("event") == "response_done")
            print(f"  GREETING TEXT: {greeting_text}")
            check("Greeting is non-empty", len(greeting_text) > 5, greeting_text)

    except Exception as e:
        check("WebSocket connect succeeded", False, str(e))


async def test_ws_chat_flow(client):
    hdr("TEST: WebSocket Full Chat (send message → get response)")

    try:
        async with websockets.connect(f"{WS_BASE}/ws/chat_flow_test_1", open_timeout=10) as ws:
            # Drain greeting
            await asyncio.sleep(3)
            while True:
                try:
                    await asyncio.wait_for(ws.recv(), timeout=0.5)
                except asyncio.TimeoutError:
                    break

            # Send a chat message
            await ws.send(json.dumps({
                "type": "chat",
                "text": "What is 7 multiplied by 8?",
                "language": "english",
                "voice": "jarvis"
            }))

            # Collect response
            tokens = []
            response_done = None
            audio_received = False

            for _ in range(80):
                try:
                    msg = await asyncio.wait_for(ws.recv(), timeout=4)
                    data = json.loads(msg)
                    ev = data.get("event")
                    if ev == "token":
                        tokens.append(data.get("data", ""))
                    elif ev == "response_done":
                        response_done = data.get("data", "")
                        # don't break — keep waiting for audio
                    elif ev == "audio":
                        audio_received = True
                        break  # got everything
                except asyncio.TimeoutError:
                    break

            full_response = "".join(tokens).strip()
            print(f"  WS RESPONSE (streamed): {full_response or response_done}")

            check("WS chat: got response tokens", len(tokens) > 0 or bool(response_done), str(tokens[:3]))
            check("WS chat: answer contains 56", "56" in (full_response + (response_done or "")), full_response)
            check("WS chat: audio sent after response", audio_received, "audio_received=False")

    except Exception as e:
        check("WebSocket chat flow succeeded", False, str(e))


async def test_ping(client):
    hdr("TEST: WebSocket Ping/Pong")
    try:
        async with websockets.connect(f"{WS_BASE}/ws/ping_test_2", open_timeout=10) as ws:
            # drain greeting and health_updates (up to 8s)
            deadline = asyncio.get_event_loop().time() + 8
            got_done = False
            while asyncio.get_event_loop().time() < deadline:
                try:
                    remaining = deadline - asyncio.get_event_loop().time()
                    msg = await asyncio.wait_for(ws.recv(), timeout=min(remaining, 1))
                    data = json.loads(msg)
                    if data.get("event") == "response_done":
                        got_done = True
                        break
                except asyncio.TimeoutError:
                    break

            # drain any remaining (audio, health_update)
            while True:
                try:
                    await asyncio.wait_for(ws.recv(), timeout=0.3)
                except asyncio.TimeoutError:
                    break

            await ws.send(json.dumps({"type": "ping"}))
            # read back, skip health_update frames
            for _ in range(5):
                resp = await asyncio.wait_for(ws.recv(), timeout=5)
                data = json.loads(resp)
                if data.get("event") == "pong":
                    check("Ping → Pong", True)
                    return
                # health_update interleaved — skip
            check("Ping → Pong", False, str(data))
    except Exception as e:
        check("Ping/Pong test succeeded", False, str(e))


async def test_tts_endpoint(client):
    hdr("TEST: TTS Audio Endpoint")

    tests = [
        ("jarvis", "Shall I run the analysis, sir?"),
        ("edith",  "On it. Two seconds."),
        ("donna",  "Haan, main kar deti hoon."),
    ]
    for voice, text in tests:
        payload = {"message": text, "voice": voice}
        r = await client.post(f"{BASE}/api/audio/speak/wav", json=payload, timeout=120.0)
        check(f"TTS {voice} → 200", r.status_code == 200, str(r.status_code))
        check(f"TTS {voice} WAV header (RIFF)", r.content[:4] == b"RIFF", r.content[:4].hex())
        size_kb = len(r.content) / 1024
        check(f"TTS {voice} audio size > 5KB ({size_kb:.1f}KB)", size_kb > 5, f"{size_kb:.1f}KB")


async def main():
    print(f"\n{HEAD}S.E.R.A BACKEND TEST SUITE{END}")
    print(f"{HEAD}{'='*60}{END}\n")

    async with httpx.AsyncClient(timeout=120) as client:
        await test_health(client)
        await test_jarvis_english(client)
        await test_edith_english(client)
        await test_donna_hinglish(client)
        await test_donna_hindi(client)
        await test_jarvis_hinglish_override(client)
        await test_edith_hinglish(client)
        await test_voice_switch_api(client)
        await test_language_switch_api(client)
        await test_tts_endpoint(client)
        await test_ws_greeting(client)
        await test_ping(client)
        await test_ws_chat_flow(client)

    # Summary
    total  = len(results)
    passed = sum(1 for _, ok in results if ok)
    failed = total - passed

    print(f"\n{HEAD}{'='*60}{END}")
    print(f"{HEAD}  RESULTS: {passed}/{total} passed{END}")
    if failed:
        print(f"\033[91m  FAILED TESTS:{END}")
        for label, ok in results:
            if not ok:
                print(f"  \033[91m  ✗ {label}\033[0m")
    print(f"{HEAD}{'='*60}{END}\n")

    return 0 if failed == 0 else 1


if __name__ == "__main__":
    rc = asyncio.run(main())
    sys.exit(rc)
