"""Agent registry — agents are DATA, not hardcoded if/else.

Each agent = name + description (used by the router to decide) + handler.
This is what makes Akriti agent-NATIVE:
  - adding an agent = one register() call, router adapts automatically
    (its prompt is BUILT from the registry descriptions)
  - later (Step 4.4), agents will register new helper agents at RUNTIME
    through this exact same mechanism.
"""
from dataclasses import dataclass
from typing import Awaitable, Callable

from app.agents.session import SessionState

# handler(state, text) -> {"agent": ..., "reply": ..., "language": ...}
AgentHandler = Callable[[SessionState, str], Awaitable[dict]]


@dataclass
class Agent:
    name: str
    description: str   # one line: the router reads this to route
    handler: AgentHandler


class AgentRegistry:
    def __init__(self) -> None:
        self._agents: dict[str, Agent] = {}

    def register(self, agent: Agent) -> None:
        self._agents[agent.name] = agent
        print(f"🤖 [REGISTRY] registered agent: {agent.name}")

    def get(self, name: str) -> Agent | None:
        return self._agents.get(name)

    def routing_card(self) -> str:
        """The router prompt is generated from live registrations."""
        return "\n".join(
            f'- "{a.name}": {a.description}' for a in self._agents.values()
        )


registry = AgentRegistry()