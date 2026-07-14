"""DEBUG-ONLY endpoints to exercise the agent brain over plain HTTP.

Lets us test routing + agents with curl/docs — no mic, no app, no TTS.
Remove or protect this before production.
"""
from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.agents.orchestrator import route_and_handle
from app.agents.registry import registry
from app.agents.session import SessionState
from app.routes.auth import get_current_user

router = APIRouter(prefix="/debug", tags=["debug"])

# One shared state per server process so sticky modes can be tested
# across multiple calls (translation mode on -> next call translates).
_states: dict[str, SessionState] = {}


class AgentTestIn(BaseModel):
    text: str
    language: str = "en"     # pretend-STT detected language
    reset: bool = False      # true = fresh session state


@router.post("/agent")
async def agent_test(body: AgentTestIn, user: dict = Depends(get_current_user)):
    email = user["email"]
    if body.reset or email not in _states:
        _states[email] = SessionState(user_email=email)
    state = _states[email]

    result = await route_and_handle(state, body.text, body.language)
    return {
        "routed_to": result["agent"],
        "reply": result["reply"],
        "reply_language": result.get("language"),
        "session": {
            "translation_mode": (
                {"source": state.translation_mode.source,
                 "target": state.translation_mode.target}
                if state.translation_mode else None
            ),
            "history_turns": len(state.history),
            "action_items": state.action_items,
        },
    }


@router.get("/agents")
async def list_agents(user: dict = Depends(get_current_user)):
    return {"registered": [
        {"name": a.name, "description": a.description}
        for a in registry._agents.values()
    ]}