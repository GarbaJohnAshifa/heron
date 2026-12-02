import json
from pathlib import Path

import pytest

from heron.ai.gemini import GeminiClient
from heron.ai.llm import MockLLMClient
from heron.cli import main
from heron.config import Settings

PRIZE = Path(__file__).parents[2] / "data" / "samples" / "prize-scam.eml"
VALID = json.dumps(
    {
        "verdict": "phishing",
        "confidence": 0.9,
        "indicators": ["reply_to_mismatch: replies go to amaz0n-rewards.net"],
        "recommended_action": "block the reply-to domain",
        "narrative": "A prize scam that collects personal data.",
    }
)


def use_mock(monkeypatch: pytest.MonkeyPatch, *script: str) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    mock = MockLLMClient(list(script))

    def fake_from_settings(cls: type[GeminiClient], settings: Settings) -> MockLLMClient:
        return mock

    monkeypatch.setattr(GeminiClient, "from_settings", classmethod(fake_from_settings))


def test_without_a_key_assess_warns_and_keeps_the_heuristic_verdict(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main([str(PRIZE), "--assess"]) == 0
    captured = capsys.readouterr()
    assert "needs GEMINI_API_KEY" in captured.err
    assert "suspicious" in captured.out


def test_assess_prints_the_second_opinion(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    use_mock(monkeypatch, VALID)
    assert main([str(PRIZE), "--assess"]) == 0
    assert "AI second opinion: phishing (confidence 0.9)" in capsys.readouterr().out


def test_assess_adds_the_assessment_to_the_json(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    use_mock(monkeypatch, VALID)
    main([str(PRIZE), "--assess", "--json"])
    [row] = json.loads(capsys.readouterr().out)
    assert (row["verdict"], row["assessment"]["verdict"]) == ("suspicious", "phishing")


def test_a_failed_assessment_never_hides_the_heuristic_result(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    use_mock(monkeypatch, "not json", "still not json")
    assert main([str(PRIZE), "--assess"]) == 0
    captured = capsys.readouterr()
    assert "no AI assessment for prize-scam.eml" in captured.err
    assert "suspicious" in captured.out
