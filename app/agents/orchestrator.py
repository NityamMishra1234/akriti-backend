"""Orchestrator: one utterance in -> route -> agent -> reply out.

Two-tier routing for speed AND smarts:
  Tier 1 (instant, no LLM): sticky modes. Translation mode on? Straight
         to the translator — zero routing latency for the hot path.
  Tier 2 (Gemini): a tiny classification call picks the agent, using a
         prompt BUILT from the registry.
"""
import json

from app.agents.llm import generate
from app.agents.registry import registry
from app.agents.session import SessionState, TranslationMode

LANG_NAMES = {
    "hi": "Hindi", "en": "English", "ta": "Tamil", "te": "Telugu",
    "bn": "Bengali", "mr": "Marathi", "kn": "Kannada", "ml": "Malayalam",
    "gu": "Gujarati", "pa": "Punjabi", "de": "German", "es": "Spanish",
    "fr": "French", "ja": "Japanese",
}

STOP_WORDS = ("stop translat", "translation stop", "band karo",
              "बंद करो", "रुक जाओ", "रोको")


def _router_prompt() -> str:
    return f"""You are the router of Akriti, a voice-first multi-agent assistant.
Reply with ONLY a JSON object, no other text, no markdown:

{{"agent": "<name>", "target_language": "<2-letter code or null>"}}

Agents:
{registry.routing_card()}
- "translation_start": user asks to BEGIN one-way translation into a
  language ("translate everything I say into German"). Set target_language.
- "translation_conversation": user asks to interpret a CONVERSATION
  between two languages ("help me talk to someone in Tamil",
  "translate between Hindi and English", "मुझे तमिल में बात करनी है").
  Set target_language to the OTHER person's language.

Pick the single best agent for the utterance."""


async def route_and_handle(state: SessionState, text: str, lang: str) -> dict:
    """Entry point called by voice.py for every completed utterance."""
    state.user_language = lang

    # ── Tier 1: sticky translation mode ──
    if state.translation_mode:
        if any(w in text.lower() for w in STOP_WORDS):
            state.translation_mode = None
            return {"agent": "translation", "reply": "Translation stopped.",
                    "language": lang}
        return await registry.get("translation").handler(state, text)

    # ── Tier 2: Gemini routes ──
    raw = await generate(_router_prompt(), [], text)
    try:
        cleaned = raw.strip().strip("`").removeprefix("json").strip()
        decision = json.loads(cleaned)
    except json.JSONDecodeError:
        print(f"⚠️ [ROUTER] unparseable decision: {raw!r} -> general")
        decision = {"agent": "general"}

    agent_name = decision.get("agent", "general")
    print(f"🧭 [ROUTER] '{text[:50]}' -> {agent_name}")

    # translation_start is orchestrator-level: it sets the sticky mode
    if agent_name == "translation_conversation":
        target = (decision.get("target_language") or "en").lower()
        state.translation_mode = TranslationMode(
            source=lang, target=target, two_way=True)
        t_name = LANG_NAMES.get(target, target)
        s_name = LANG_NAMES.get(lang, lang)
        return {"agent": "translation",
                "reply": f"Interpreter mode on: {s_name} and {t_name}. "
                         f"Either of you can speak now.",
                "language": lang}
    agent = registry.get(agent_name) or registry.get("general")
    return await agent.handler(state, text)