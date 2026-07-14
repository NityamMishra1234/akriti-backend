"""Modular TTS — provider routing by BEST VOICE per language.

  synthesize(text, language) -> audio bytes | None
    ├─ Sarvam bulbul   -> Indic languages (its strength)
    └─ Deepgram Aura   -> English (natural conversational voice)

TTS failure NEVER breaks the turn — text already reached the phone.
"""
import base64
import re

import httpx

from app.core.config import settings

# Indic only — English moved to Deepgram Aura (Problem A fix)
SARVAM_TTS_LANGS = {"hi": "hi-IN", "ta": "ta-IN", "te": "te-IN",
                    "kn": "kn-IN", "ml": "ml-IN", "bn": "bn-IN",
                    "mr": "mr-IN", "gu": "gu-IN", "pa": "pa-IN",
                    "od": "od-IN"}

# Deepgram Aura voices — try a few, keep the one you like:
# aura-2-thalia-en (warm f), aura-2-orion-en (m), aura-2-luna-en (soft f)
DEEPGRAM_VOICE = "aura-2-thalia-en"

# Sarvam speakers to audition: anushka, meera, abhilash, karun, vidya
SARVAM_SPEAKER = "anushka"


def _clean_for_tts(text: str) -> str:
    """Strip things that read fine but SOUND terrible."""
    t = text.strip()
    t = re.sub(r"\([^)]*\)", "", t)          # parentheticals
    t = re.sub(r"[\"“”'’`*_#]", "", t)       # quotes & markdown leftovers
    t = re.sub(r"\.{3,}|…", ".", t)          # ellipses -> period
    t = re.sub(r"\s{2,}", " ", t)            # collapse whitespace
    return t.strip()


async def synthesize(text: str, language: str) -> bytes | None:
    lang = (language or "en").split("-")[0].lower()
    clean = _clean_for_tts(text)
    if not clean:
        return None
    try:
        if lang in SARVAM_TTS_LANGS:
            return await _sarvam(clean, SARVAM_TTS_LANGS[lang])
        return await _deepgram(clean)
    except Exception as e:
        print(f"🔴 [TTS] {e}")
        return None


async def _sarvam(text: str, lang_code: str) -> bytes:
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(
            "https://api.sarvam.ai/text-to-speech",
            headers={"api-subscription-key": settings.sarvam_api_key},
            json={
                "text": text[:1000],
                "target_language_code": lang_code,
                "speaker": SARVAM_SPEAKER,
                "model": "bulbul:v2",
                "pace": 1.0,                  # 0.5-2.0; try 1.05 if sluggish
                "pitch": 0.0,                 # -0.75..0.75
                "loudness": 1.2,              # a touch louder for phone use
                "speech_sample_rate": 22050,  # higher = crisper than 8k default
            },
        )
        r.raise_for_status()
        audios = r.json().get("audios", [])
        return b"".join(base64.b64decode(a) for a in audios)


async def _deepgram(text: str) -> bytes:
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(
            f"https://api.deepgram.com/v1/speak?model={DEEPGRAM_VOICE}"
            f"&encoding=mp3",
            headers={"Authorization": f"Token {settings.deepgram_api_key}"},
            json={"text": text[:1000]},
        )
        r.raise_for_status()
        return r.content