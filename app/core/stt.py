"""Modular live STT — provider-agnostic, India-first auto-routing.

Design (Strategy pattern + Wrapper):

  BaseTranscriber              <- the contract every provider fulfills
    ├─ SarvamTranscriber        <- PRIMARY: Indian languages + English +
    │                              Hindi-English code-switching (saarika)
    ├─ DeepgramTranscriber      <- FALLBACK: foreign languages (es, fr, ja...)
    └─ AutoRoutingTranscriber   <- wraps both: starts on Sarvam (India-first),
                                   switches to Deepgram only if the speech is
                                   a language Sarvam can't handle. No user input.

  create_transcriber(language, on_transcript)  <- factory

voice.py only ever talks to BaseTranscriber. Language detection results
flow to the caller via on_transcript(text, is_final, language) — the agent
layer (Step 4.3) uses that language for translation intents.
"""
import asyncio
import base64
import json
from abc import ABC, abstractmethod
from typing import Awaitable, Callable

import websockets
from deepgram import (
    DeepgramClient,
    LiveOptions,
    LiveTranscriptionEvents,
)

from app.core.config import settings

# Called with (text, is_final, detected_language)
TranscriptHandler = Callable[[str, bool, str], Awaitable[None]]

# ── Sarvam's territory: Indian languages + English (+ code-switching) ──
SARVAM_LANGUAGES = {
    "hi": "hi-IN", "ta": "ta-IN", "te": "te-IN", "kn": "kn-IN",
    "ml": "ml-IN", "bn": "bn-IN", "mr": "mr-IN", "gu": "gu-IN",
    "pa": "pa-IN", "od": "od-IN", "en": "en-IN",
}

# ── Deepgram's territory: foreign languages ──
DEEPGRAM_LANGUAGES = {"es", "fr", "de", "ja", "zh", "pt", "it", "ru",
                      "ko", "nl", "tr", "id", "sv", "uk"}


# ═══════════════════════════════════════════════ contract ══

class BaseTranscriber(ABC):
    """The contract. voice.py depends ONLY on this interface."""

    def __init__(self, on_transcript: TranscriptHandler, language: str):
        self._on_transcript = on_transcript
        self._language = language

    @abstractmethod
    async def start(self) -> None: ...

    @abstractmethod
    def send_audio(self, chunk: bytes) -> None: ...

    @abstractmethod
    async def stop(self) -> None: ...


# ═══════════════════════════════════════════════ sarvam ══

class SarvamTranscriber(BaseTranscriber):
    """PRIMARY. Sarvam saarika: Indian languages, Indian-accent English,
    and natural Hindi-English code-switching.

    language="unknown" -> Sarvam auto-detects and reports language_code
    back in each result. That's our detection engine.

    NOTE: verify message shapes against docs.sarvam.ai if errors appear —
    only this class would ever need to change.
    """

    SARVAM_WS = "wss://api.sarvam.ai/speech-to-text/ws"

    def __init__(self, on_transcript: TranscriptHandler, language: str = "unknown"):
        super().__init__(on_transcript, language)
        self._ws = None
        self._receive_task: asyncio.Task | None = None
        self._send_queue: asyncio.Queue[bytes] = asyncio.Queue()
        self._send_task: asyncio.Task | None = None

    async def start(self) -> None:
        # "unknown" = let saarika detect; otherwise force e.g. "hi-IN"
        lang_code = SARVAM_LANGUAGES.get(self._language, "unknown")
        if self._language in ("auto", "unknown", "", None):
            lang_code = "unknown"

        uri = (f"{self.SARVAM_WS}"
               f"?language-code={lang_code}"
               f"&model=saarika:v2.5"
               f"&vad_signals=true"
               f"&high_vad_sensitivity=true")
        self._ws = await websockets.connect(
            uri,
            additional_headers={
                "api-subscription-key": settings.sarvam_api_key,
            },
        )
        self._receive_task = asyncio.create_task(self._receive_loop())
        self._send_task = asyncio.create_task(self._send_loop())
        print(f"🎧 [STT:sarvam] open (language={lang_code})")

    async def _send_loop(self) -> None:
        try:
            while True:
                chunk = await self._send_queue.get()
                await self._ws.send(json.dumps({
                    "audio": {
                        "data": base64.b64encode(chunk).decode(),
                        "sample_rate": 16000,
                        "encoding": "audio/wav",
                    }
                }))
        except (asyncio.CancelledError, websockets.ConnectionClosed):
            pass

    async def _receive_loop(self) -> None:
        try:
            async for raw in self._ws:
                msg = json.loads(raw)
                if msg.get("type") == "data":
                    payload = msg.get("data") or {}
                    text = payload.get("transcript", "")
                    # saarika reports what it heard, e.g. "hi-IN"
                    detected = (payload.get("language_code")
                                or self._language or "unknown")
                    detected = detected.split("-")[0].lower()
                    if text:
                        await self._on_transcript(text, True, detected)
                elif msg.get("type") == "error":
                    print(f"🔴 [STT:sarvam] {msg}")
        except (asyncio.CancelledError, websockets.ConnectionClosed):
            pass

    def send_audio(self, chunk: bytes) -> None:
        self._send_queue.put_nowait(chunk)

    async def stop(self) -> None:
        for task in (self._send_task, self._receive_task):
            if task:
                task.cancel()
        if self._ws:
            await self._ws.close()
            self._ws = None
        print("🎧 [STT:sarvam] closed")


# ══════════════════════════════════════════════ deepgram ══

class DeepgramTranscriber(BaseTranscriber):
    """FALLBACK: foreign languages + multi auto-detect scouting."""

    def __init__(self, on_transcript: TranscriptHandler, language: str):
        super().__init__(on_transcript, language)
        self._dg = DeepgramClient(settings.deepgram_api_key)
        self._conn = None
        self._loop = None

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._conn = self._dg.listen.websocket.v("1")

        def handle_transcript(_conn, result, **kwargs):
            text = result.channel.alternatives[0].transcript
            if not text:
                return
            langs = getattr(result.channel.alternatives[0], "languages", None)
            detected = (langs[0] if langs else self._language)
            detected = detected.split("-")[0].lower()
            asyncio.run_coroutine_threadsafe(
                self._on_transcript(text, result.is_final, detected),
                self._loop,
            )

        def handle_error(_conn, error, **kwargs):
            print(f"🔴 [STT:deepgram] {error}")

        self._conn.on(LiveTranscriptionEvents.Transcript, handle_transcript)
        self._conn.on(LiveTranscriptionEvents.Error, handle_error)

        started = self._conn.start(LiveOptions(
            model="nova-3" if self._language == "multi" else "nova-2",
            language=self._language,
            encoding="linear16",
            sample_rate=16000,
            channels=1,
            interim_results=True,
            smart_format=True,
            endpointing=300,
        ))
        if not started:
            raise RuntimeError("Could not connect to Deepgram")
        print(f"🎧 [STT:deepgram] open (language={self._language})")

    def send_audio(self, chunk: bytes) -> None:
        if self._conn:
            self._conn.send(chunk)

    async def stop(self) -> None:
        if self._conn:
            self._conn.finish()
            self._conn = None
            print("🎧 [STT:deepgram] closed")


# ══════════════════════════════════════ auto (India-first) ══

class AutoRoutingTranscriber(BaseTranscriber):
    """No user input. India-first:

      1. Start on Sarvam (detect mode) — covers Indian langs, English,
         and Hindi-English mixing, i.e. ~everything our first users speak.
      2. Buffer all audio in parallel.
      3. If speech turns out to be a foreign language Sarvam can't serve
         (garbage/empty transcripts while Deepgram-territory speech),
         switch to Deepgram multi and REPLAY the buffer — no words lost.
      4. Decision is sticky for the session.
    """

    # If Sarvam produces nothing for this long while audio flows, suspect
    # a foreign language and try Deepgram.
    SILENT_SECONDS_BEFORE_FALLBACK = 6.0

    def __init__(self, on_transcript: TranscriptHandler, language: str = "auto"):
        super().__init__(on_transcript, language)
        self._active: BaseTranscriber | None = None
        self._buffer = bytearray()
        self._locked = False           # provider decision made?
        self._switching = False
        self._got_any_text = False
        self._audio_seconds = 0.0
        self._watchdog: asyncio.Task | None = None
        self._lock = asyncio.Lock()

    async def start(self) -> None:
        self._active = SarvamTranscriber(self._spy, "unknown")
        await self._active.start()
        self._watchdog = asyncio.create_task(self._fallback_watchdog())
        print("🧭 [STT:auto] India-first: listening on Sarvam (detect mode)")

    async def _spy(self, text: str, is_final: bool, detected: str) -> None:
        self._got_any_text = True
        if not self._locked:
            self._locked = True
            print(f"🧭 [STT:auto] Sarvam handling it (detected '{detected}') — locked")
        await self._on_transcript(text, is_final, detected)

    async def _fallback_watchdog(self) -> None:
        """Audio flowing but Sarvam silent for too long -> foreign language,
        switch to Deepgram."""
        try:
            while not self._locked:
                await asyncio.sleep(0.5)
                if (self._audio_seconds > self.SILENT_SECONDS_BEFORE_FALLBACK
                        and not self._got_any_text):
                    print("🧭 [STT:auto] Sarvam silent on real audio "
                          "-> falling back to Deepgram multi")
                    self._locked = True
                    await self._switch_to_deepgram()
                    return
        except asyncio.CancelledError:
            pass

    async def _switch_to_deepgram(self) -> None:
        async with self._lock:
            self._switching = True
            old = self._active
            self._active = None
            if old:
                await old.stop()

            dg = DeepgramTranscriber(self._on_transcript, "multi")
            await dg.start()

            replay = bytes(self._buffer)
            chunk_size = 3200  # 0.1s of 16kHz PCM16
            for i in range(0, len(replay), chunk_size):
                dg.send_audio(replay[i:i + chunk_size])
            print(f"🧭 [STT:auto] replayed {len(replay)} bytes into Deepgram")

            self._active = dg
            self._switching = False

    def send_audio(self, chunk: bytes) -> None:
        self._buffer.extend(chunk)
        self._audio_seconds = len(self._buffer) / 32000  # 16kHz * 2 bytes
        if self._active and not self._switching:
            self._active.send_audio(chunk)

    async def stop(self) -> None:
        if self._watchdog:
            self._watchdog.cancel()
        async with self._lock:
            if self._active:
                await self._active.stop()
                self._active = None
        self._buffer.clear()
        print("🧭 [STT:auto] stopped")


# ═══════════════════════════════════════════════ factory ══

def create_transcriber(
    language: str,
    on_transcript: TranscriptHandler,
) -> BaseTranscriber:
    """THE routing decision — the only place that knows providers exist."""
    if language in ("auto", "multi", "", None):
        print("🧭 [STT] auto mode (India-first)")
        return AutoRoutingTranscriber(on_transcript)
    if language in SARVAM_LANGUAGES:
        print(f"🧭 [STT] '{language}' -> Sarvam (explicit)")
        return SarvamTranscriber(on_transcript, language)
    print(f"🧭 [STT] '{language}' -> Deepgram (explicit)")
    return DeepgramTranscriber(on_transcript, language)