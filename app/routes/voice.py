"""Voice WebSocket endpoint.

Flow:
  1. Client connects to /ws/voice?token=<JWT>
  2. We validate the token BEFORE accepting (reject intruders at the door)
  3. Client sends:
     - TEXT frames  -> JSON control messages: {"type": "start"|"stop"|"ping"}
     - BINARY frames -> raw audio bytes (16kHz, 16-bit PCM, mono)
  4. For now (Step 3.2) we collect audio and save a WAV per session,
     so we can PROVE audio arrives clean before adding Pipecat.
"""
import json
import wave
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status

from app.core.database import get_db
from app.core.security import decode_token

from app.core.stt import BaseTranscriber, create_transcriber

from app.core.vad import ServerVAD

from app.agents.orchestrator import route_and_handle
from app.agents.session import SessionState
from app.core.tts import synthesize
router = APIRouter(tags=["voice"])

RECORDINGS_DIR = Path("recordings")
RECORDINGS_DIR.mkdir(exist_ok=True)

SAMPLE_RATE = 16000   # 16kHz - what STT engines want
SAMPLE_WIDTH = 2      # 16-bit = 2 bytes per sample
CHANNELS = 1          # mono


@router.websocket("/ws/voice")
async def voice_ws(websocket: WebSocket, token: str = ""):
    email = decode_token(token, expected_type="access")
    if not email:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    user = await get_db().users.find_one({"email": email})
    if not user:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    await websocket.accept()
    state = SessionState(user_email=email)
    last_lang = "en"
    vad = ServerVAD()
    print(f"🎙️  [WS] {email} connected")

    finals: list[str] = []  # finalized phrases of this utterance

    async def on_transcript(text: str, is_final: bool, lang: str):
        """STT provider -> phone, live."""
        nonlocal last_lang
        last_lang = lang
        if is_final:
            finals.append(text)
            print(f"🗣️  [STT final] {email} ({lang}): {text}")
        await websocket.send_text(json.dumps({
            "type": "transcript",
            "text": text,
            "is_final": is_final,
            "language": lang,
        }))

    try:
        while True:
            message = await websocket.receive()

            if message.get("type") == "websocket.disconnect":
                print(f"🎙️  [WS] {email} disconnected")
                break

            if "text" in message and message["text"] is not None:
                data = json.loads(message["text"])
                msg_type = data.get("type")

                if msg_type == "ping":
                    await websocket.send_text(json.dumps({"type": "pong"}))

                elif msg_type == "start":
                    finals.clear()
                    vad.reset()
                    language = data.get("language" , "multi")
                    transcriber = create_transcriber(language, on_transcript)
                    await transcriber.start()
                    await websocket.send_text(json.dumps(
                        {"type": "recording_started"}))

                elif msg_type == "stop":
                    if transcriber:
                        await transcriber.stop()
                        transcriber = None
                    utterance = " ".join(finals).strip()
                    print(f"📝 [UTTERANCE] {email}: {utterance}")
                    await websocket.send_text(json.dumps({
                        "type": "utterance_complete",
                        "text": utterance,
                    }))
                    if utterance:
                        try:
                            result = await route_and_handle(state, utterance, last_lang)
                            print(f"🤖 [{result['agent']}] {result['reply']}")
                            await websocket.send_text(json.dumps({
                                "type": "agent_reply",
                                "agent": result["agent"],
                                "text": result["reply"],
                            }))
                            audio = await synthesize(
                                result["reply"], result.get("language", last_lang))
                            if audio:
                                await websocket.send_bytes(audio)
                                print(f"🔊 [TTS] {len(audio)} bytes sent")
                        except Exception as e:
                            print(f"🔴 [AGENT] {e}")
                            await websocket.send_text(json.dumps({
                                "type": "error",
                                "message": "I hit a snag, try again."}))
                    # 4.2 HOOK: utterance -> Gemini/LangGraph agents here

            elif "bytes" in message and message["bytes"] is not None:
                if transcriber:
                    chunk = message["bytes"]
                    transcriber.send_audio(chunk)
                    if vad.feed(chunk) == "end_of_utterance":
                        print("🤫 [VAD] server detected end of utterance")
                        await websocket.send_text(json.dumps(
                            {"type": "auto_stop"}))

    except WebSocketDisconnect:
        print(f"🎙️  [WS] {email} disconnected")
    finally:
        if transcriber:
            await transcriber.stop()

def _save_wav(email: str, pcm: bytes) -> Path:
    """Wrap raw PCM bytes in a WAV header so any player can open it."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    safe = email.replace("@", "_at_").replace(".", "_")
    path = RECORDINGS_DIR / f"{safe}_{stamp}.wav"
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(SAMPLE_WIDTH)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm)
    return path