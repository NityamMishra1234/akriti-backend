"""Server-side Voice Activity Detection on raw PCM16 chunks.

We measure RMS energy per chunk (loudness), calibrate a noise floor from
the first ~0.5s, then treat 'clearly above floor' as speech. After speech
has been heard, sustained silence => end of utterance.

One instance per recording; call reset() on every 'start'.
"""
import array
import math
import time


class ServerVAD:
    CALIBRATION_CHUNKS = 8        # learn noise floor from first N chunks
    SPEECH_FACTOR = 2.2           # rms > floor * factor => speech
    MIN_SPEECH_RMS = 250          # absolute minimum to count as speech
    SILENCE_HOLD = 1.5            # seconds of quiet after speech => done

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._floor = 0.0
        self._chunks_seen = 0
        self._heard_speech = False
        self._last_loud_at: float | None = None
        self._fired = False

    @staticmethod
    def _rms(pcm: bytes) -> float:
        if len(pcm) < 2:
            return 0.0
        samples = array.array("h")           # signed 16-bit
        samples.frombytes(pcm[: len(pcm) - (len(pcm) % 2)])
        if not samples:
            return 0.0
        acc = 0
        for s in samples:
            acc += s * s
        return math.sqrt(acc / len(samples))

    def feed(self, chunk: bytes) -> str | None:
        """Feed one PCM chunk. Returns 'end_of_utterance' exactly once
        when sustained silence follows speech; otherwise None."""
        if self._fired:
            return None

        rms = self._rms(chunk)
        self._chunks_seen += 1

        # ── calibration phase: learn the room ──
        if self._chunks_seen <= self.CALIBRATION_CHUNKS:
            self._floor = ((self._floor * (self._chunks_seen - 1)) + rms) \
                / self._chunks_seen
            return None

        threshold = max(self._floor * self.SPEECH_FACTOR,
                        self.MIN_SPEECH_RMS)
        now = time.monotonic()

        if rms > threshold:
            self._heard_speech = True
            self._last_loud_at = now
            return None

        if (self._heard_speech
                and self._last_loud_at is not None
                and now - self._last_loud_at >= self.SILENCE_HOLD):
            self._fired = True
            return "end_of_utterance"
        return None

    @property
    def heard_speech(self) -> bool:
        return self._heard_speech