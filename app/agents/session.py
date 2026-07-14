"""Per-session state — the shared memory all agents read and write.

One SessionState per WebSocket connection. This is what makes behavior
STICKY: once the user says "translate to German", translation_mode stays
set and every following utterance flows straight to the translator
without re-routing.
"""
from dataclasses import dataclass, field


@dataclass
class TranslationMode:
    """Two flavors:
    - one_way:  everything -> target (classic "translate to German")
    - two_way:  a conversation between lang_a and lang_b speakers;
                each utterance is translated to the OTHER language.
    """
    source: str                 # lang_a
    target: str                 # lang_b
    two_way: bool = False

    def direction_for(self, detected: str) -> tuple[str, str]:
        """Given the detected language of THIS utterance,
        return (from_lang, to_lang)."""
        if not self.two_way:
            return (self.source, self.target)
        if detected == self.target:
            return (self.target, self.source)   # B speaking -> back to A
        return (self.source, self.target)       # A (or default) -> B

@dataclass
class SessionState:
    user_email: str
    user_language: str = "en"        # last language detected by STT
    history: list[dict] = field(default_factory=list)  # [{role, content}]
    translation_mode: TranslationMode | None = None
    meeting_notes: list[str] = field(default_factory=list)
    action_items: list[dict] = field(default_factory=list)

    def remember(self, role: str, content: str) -> None:
        """Append to conversation memory, capped so prompts stay fast."""
        self.history.append({"role": role, "content": content})
        self.history = self.history[-30:]