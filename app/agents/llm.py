"""Single gateway to LLMs — Groq primary, Gemini fallback.

  generate(system, history, text)
    ├─ Groq (fast, generous free tier)  ← PRIMARY
    └─ Gemini                            ← fallback if Groq fails

Live web data is NOT handled here anymore — that's the web_search tool
in core/search.py, used by agents directly. This file is pure LLM.
"""
import httpx
from google import genai
from google.genai import types

from app.core.config import settings

# ── Groq (PRIMARY — OpenAI-compatible, plain httpx) ──────────

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL = "llama-3.3-70b-versatile"  # if 404: console.groq.com/docs/models

# ── Gemini (FALLBACK) ────────────────────────────────────────

_gemini = genai.Client(api_key=settings.gemini_api_key)
GEMINI_MODEL = "gemini-3.5-flash"


async def _groq_generate(system: str, history: list[dict],
                         user_text: str) -> str:
    messages = [{"role": "system", "content": system}]
    for turn in history[-20:]:
        role = "user" if turn["role"] == "user" else "assistant"
        messages.append({"role": role, "content": turn["content"]})
    messages.append({"role": "user", "content": user_text})

    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(
            GROQ_URL,
            headers={"Authorization": f"Bearer {settings.groq_api_key}"},
            json={"model": GROQ_MODEL, "messages": messages,
                  "temperature": 0.4},
        )
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"].strip()


async def _gemini_generate(system: str, history: list[dict],
                           user_text: str) -> str:
    contents = []
    for turn in history[-20:]:
        role = "user" if turn["role"] == "user" else "model"
        contents.append(types.Content(
            role=role, parts=[types.Part(text=turn["content"])]))
    contents.append(types.Content(
        role="user", parts=[types.Part(text=user_text)]))

    response = await _gemini.aio.models.generate_content(
        model=GEMINI_MODEL,
        contents=contents,
        config=types.GenerateContentConfig(system_instruction=system),
    )
    return (response.text or "").strip()


# ═════════════════════════════════════ the single entry point ══

async def generate(system: str, history: list[dict], user_text: str,
                   grounded: bool = False) -> str:
    """One turn -> reply. Groq first, Gemini if Groq fails.

    (`grounded` kept in the signature so old call sites don't break;
    it's ignored — live data is the web_search tool's job now.)
    """
    try:
        return await _groq_generate(system, history, user_text)
    except Exception as e:
        print(f"🔴 [LLM:groq] {e} -> falling back to Gemini")
        return await _gemini_generate(system, history, user_text)