"""An LLM second opinion on one email, as structured output that is validated.

The model is asked for JSON matching :class:`PhishingAssessment`, in the prompt and as a
schema the provider enforces; the reply is still validated with pydantic and retried once.
Model output is untrusted input: parse, validate, bound.
"""

from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from heron.ai.llm import LLMClient
from heron.models import ParsedEmail
from heron.scorer import triage


class PhishingAssessment(BaseModel):
    verdict: Literal["benign", "suspicious", "phishing"]
    confidence: float = Field(ge=0.0, le=1.0)
    indicators: list[str] = Field(
        max_length=10,
        description="One piece of evidence per item; start an item with the heuristic "
        "finding code it matches, e.g. 'reply_to_mismatch: ...'.",
    )
    recommended_action: str = Field(max_length=200)
    narrative: str


ASSESSMENT_SCHEMA = PhishingAssessment.model_json_schema()


class AssessmentError(RuntimeError):
    """The model did not produce a valid assessment."""


SYSTEM_PROMPT = (
    "You are a SOC (security operations center) analyst giving a second opinion on a "
    "suspicious email. You receive the parsed message and the output of a rule-based "
    "triage engine. Respond with ONLY a JSON object matching the schema: verdict "
    "(benign, suspicious or phishing), confidence (0 to 1), indicators, "
    "recommended_action, narrative. In indicators, write one short piece of evidence "
    "per item; when an item matches one of the heuristic findings, start it with that "
    "finding's code and a colon, e.g. "
    '"reply_to_mismatch: replies go to amaz0n-rewards.net".'
)

BODY_EXCERPT_CHARS = 1000


def build_prompt(email: ParsedEmail) -> str:
    heuristic = triage(email)
    lines = [
        f"from: {email.sender}",
        f"reply-to domain: {email.reply_to_domain or '(none)'}",
        f"subject: {email.subject}",
        f"links: {'; '.join(email.links) or '(none)'}",
        f"heuristic verdict: {heuristic.verdict} (score {heuristic.score})",
        "heuristic findings: " + (", ".join(f.code for f in heuristic.findings) or "(none)"),
        f"body excerpt: {email.body[:BODY_EXCERPT_CHARS]}",
    ]
    return "\n".join(lines)


def _strip_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json").strip()
    return text


def generate_assessment(email: ParsedEmail, client: LLMClient) -> PhishingAssessment:
    """Ask the model for an assessment, validate it strictly, retry once if it is invalid."""
    prompt = build_prompt(email)
    last_error: ValueError | None = None
    for _attempt in range(2):
        raw = client.complete(system=SYSTEM_PROMPT, user=prompt, json_schema=ASSESSMENT_SCHEMA)
        try:
            return PhishingAssessment.model_validate_json(_strip_fences(raw))
        except ValidationError as exc:  # also covers text that is not JSON at all
            last_error = exc
            prompt += "\n\nYour previous reply was not valid JSON for the schema. Reply again."
    raise AssessmentError(f"the model did not return a valid assessment: {last_error}")
