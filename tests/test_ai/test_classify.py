import json

import pytest

from heron.ai.classify import (
    ASSESSMENT_SCHEMA,
    SYSTEM_PROMPT,
    AssessmentError,
    build_prompt,
    generate_assessment,
)
from heron.ai.gemini import LLMResponseError
from heron.ai.llm import MockLLMClient
from heron.models import ParsedEmail

VALID = json.dumps(
    {
        "verdict": "phishing",
        "confidence": 0.95,
        "indicators": ["brand_mismatch: claims PayPal", "ip_link: http://192.0.2.44/login"],
        "recommended_action": "quarantine and notify the user",
        "narrative": "A credential phish that imitates PayPal.",
    }
)


def test_the_prompt_has_the_fields_and_the_heuristic_result(phishing_email: ParsedEmail) -> None:
    prompt = build_prompt(phishing_email)
    assert "paypa1-secure.net" in prompt
    assert "heuristic verdict: phishing" in prompt
    assert "brand_mismatch" in prompt


def test_valid_json_is_parsed(phishing_email: ParsedEmail) -> None:
    client = MockLLMClient(script=[VALID])
    assessment = generate_assessment(phishing_email, client)
    assert (assessment.verdict, assessment.confidence) == ("phishing", 0.95)
    assert client.seen_schemas == [ASSESSMENT_SCHEMA]  # provider-enforced JSON requested


def test_the_schema_allows_three_verdicts_and_asks_for_finding_codes() -> None:
    assert ASSESSMENT_SCHEMA["properties"]["verdict"]["enum"] == [
        "benign",
        "suspicious",
        "phishing",
    ]
    assert "start it with that finding's code" in SYSTEM_PROMPT


def test_code_fences_are_tolerated(phishing_email: ParsedEmail) -> None:
    client = MockLLMClient(script=[f"```json\n{VALID}\n```"])
    assert generate_assessment(phishing_email, client).verdict == "phishing"


def test_an_invalid_reply_is_retried_once_then_fails(phishing_email: ParsedEmail) -> None:
    client = MockLLMClient(script=["not json at all", '{"verdict": "bogus"}'])
    with pytest.raises(AssessmentError):
        generate_assessment(phishing_email, client)
    assert len(client.seen_prompts) == 2
    assert "was not valid JSON" in client.seen_prompts[1]


def test_a_retry_can_recover(phishing_email: ParsedEmail) -> None:
    assert generate_assessment(phishing_email, MockLLMClient(["oops", VALID])).verdict == "phishing"


def test_a_truncated_reply_is_not_retried(phishing_email: ParsedEmail) -> None:
    class Truncating:
        calls = 0

        def complete(self, *, system: str, user: str, json_schema: object = None) -> str:
            self.calls += 1
            raise LLMResponseError("MAX_TOKENS", "cut")

    client = Truncating()
    with pytest.raises(LLMResponseError):
        generate_assessment(phishing_email, client)
    assert client.calls == 1  # only invalid JSON is retried, not a provider limit
