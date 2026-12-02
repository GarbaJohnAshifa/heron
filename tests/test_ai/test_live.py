"""Opt-in live test against the real Gemini API: ``uv run pytest -m live``.

Skipped without GEMINI_API_KEY (in the environment or in .env), so CI stays free and
passing without a key. Synthetic samples only: never send a real email.
"""

import pytest

from heron.ai.classify import generate_assessment
from heron.ai.gemini import GeminiClient
from heron.config import Settings
from heron.models import ParsedEmail

pytestmark = pytest.mark.live


@pytest.mark.skipif(Settings().gemini_api_key is None, reason="no API key: live test skipped")
def test_the_live_model_returns_a_valid_assessment(phishing_email: ParsedEmail) -> None:
    result = generate_assessment(phishing_email, GeminiClient.from_settings(Settings()))
    assert result.verdict in {"benign", "suspicious", "phishing"}
