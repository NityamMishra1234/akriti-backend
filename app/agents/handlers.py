"""The agents themselves. Each is a handler + a registration.

Import this module ONCE at startup (main.py) and all agents register.
"""
import json

from app.agents.llm import generate
from app.agents.orchestrator import LANG_NAMES
from app.agents.registry import Agent, registry
from app.agents.session import SessionState

from app.core.search import web_search

# ── general agent (with web-search grounding) ────────────────

FRESH_HINTS = ("today", "latest", "current", "score", "match", "news",
               "price", "weather", "yesterday", "tonight",
               "आज", "अभी", "ताज़ा", "स्कोर", "मैच", "कल")


async def general_handler(state: SessionState, text: str) -> dict:
    needs_search = any(h in text.lower() for h in FRESH_HINTS)
    base_system = ("You are Akriti, a warm voice-first assistant. Reply in "
                   "the same language the user spoke. Your reply is spoken "
                   "aloud: 1-3 short sentences, no markdown, no lists, no URLs.")

    context = ""
    if needs_search:
        # Step 1: turn speech into a search query (works for any language)
        query = await generate(
            "Convert the user's message into a short English web search "
            "query (3-8 words). Output ONLY the query, nothing else.",
            [], text)
        # Step 2: fetch live snippets
        results = await web_search(query)
        if results:
            context = (f"\n\nLIVE WEB SEARCH RESULTS (current, trust these "
                       f"over your training data):\n{results}\n"
                       f"Answer using these results. If they don't contain "
                       f"the answer, say you couldn't find current info.")

    reply = await generate(base_system + context, state.history, text)
    state.remember("user", text)
    state.remember("assistant", reply)
    return {"agent": "general", "reply": reply, "language": state.user_language}

# ── translation agent ────────────────────────────────────────

async def translation_handler(state: SessionState, text: str) -> dict:
    mode = state.translation_mode
    # Which way is THIS utterance going? (detected language decides)
    from_lang, to_lang = mode.direction_for(state.user_language)
    src = LANG_NAMES.get(from_lang, from_lang)
    tgt = LANG_NAMES.get(to_lang, to_lang)

    system = (f"You are a professional live interpreter between {src} and "
              f"{tgt}. Translate the user's text from {src} to {tgt}.\n"
              f"Rules:\n"
              f"- Output ONLY the translation. No notes, quotes, preamble, "
              f"or alternatives in parentheses.\n"
              f"- Write it the way a native speaker would SAY it aloud, "
              f"not formal written style.\n"
              f"- Keep names and place names as-is.\n"
              f"- Numbers as words if short (say 'twenty', not '20').\n"
              f"- Preserve tone and politeness level.")
    reply = await generate(system, [], text)
    print(f"🌐 [TRANSLATE] {from_lang}->{to_lang}: {text[:40]} => {reply[:40]}")

    # Remember the exchange (for extraction later — tourist notes!)
    state.remember("user", f"[{from_lang}] {text}")
    state.remember("assistant", f"[{to_lang}] {reply}")

    return {"agent": "translation", "reply": reply, "language": to_lang}


# ── meeting agent ────────────────────────────────────────────

async def meeting_handler(state: SessionState, text: str) -> dict:
    system = ("You are Akriti's meeting agent. Track meeting context, "
              "decisions, schedules and action items across the "
              "conversation. Replies are spoken aloud: max 2 sentences, "
              "no markdown. When the user assigns a task to someone, end "
              "your reply with one line exactly like:\n"
              'ACTION_ITEM: {"owner": "<name>", "task": "<task>", "due": "<when or null>"}')
    reply = await generate(system, state.history, text)

    if "ACTION_ITEM:" in reply:
        reply, _, raw = reply.partition("ACTION_ITEM:")
        try:
            item = json.loads(raw.strip())
            state.action_items.append(item)
            print(f"📌 [MEETING] action item: {item}")
        except json.JSONDecodeError:
            print(f"⚠️ [MEETING] bad ACTION_ITEM json: {raw!r}")
        reply = reply.strip()

    state.remember("user", text)
    state.remember("assistant", reply)
    return {"agent": "meeting", "reply": reply, "language": state.user_language}


# ── register everything ──────────────────────────────────────

registry.register(Agent(
    name="general",
    description="General questions, chat, facts, current events "
                "(sports scores, news — it can search the web).",
    handler=general_handler,
))
registry.register(Agent(
    name="translation",
    description="Ongoing live translation between languages "
                "(only when translation mode is already active).",
    handler=translation_handler,
))
registry.register(Agent(
    name="meeting",
    description="Meetings: context, summaries, schedules, decisions, "
                "action items and task assignments.",
    handler=meeting_handler,
))