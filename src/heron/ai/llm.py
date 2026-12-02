"""The LLM as one more dependency: a protocol, and a scripted fake for the tests."""

from dataclasses import dataclass, field
from typing import Any, Protocol


class LLMClient(Protocol):
    def complete(self, *, system: str, user: str, json_schema: dict[str, Any] | None = None) -> str:
        """Return the model's reply; with ``json_schema``, ask for JSON of that shape."""
        ...


@dataclass
class MockLLMClient:
    """Answers with the scripted replies, in order, and records every prompt."""

    script: list[str]
    seen_prompts: list[str] = field(default_factory=list)
    seen_schemas: list[dict[str, Any] | None] = field(default_factory=list)

    def complete(self, *, system: str, user: str, json_schema: dict[str, Any] | None = None) -> str:
        self.seen_prompts.append(user)
        self.seen_schemas.append(json_schema)
        if not self.script:
            raise AssertionError("MockLLMClient script exhausted")
        return self.script.pop(0)
