"""Tests for rca_copilot.config: secrets stay hidden and defaults are local-first."""

import pytest

from rca_copilot.config import Settings


def test_api_key_is_hidden_when_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    # monkeypatch sets this env var for this test only and restores it afterwards.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    # _env_file=None ignores any real .env on this machine, so the test is repeatable.
    settings = Settings(_env_file=None)

    # The key must not appear when the settings object is printed or logged...
    assert "not-a-real-key" not in repr(settings)
    # ...but code that needs it can still read it on purpose.
    assert settings.anthropic_api_key is not None
    assert settings.anthropic_api_key.get_secret_value() == "not-a-real-key"


def test_defaults_are_local_first(monkeypatch: pytest.MonkeyPatch) -> None:
    # Clear any provider choice set in the shell so we see the built-in defaults.
    monkeypatch.delenv("LLM_PRIMARY", raising=False)
    monkeypatch.delenv("LLM_FALLBACK", raising=False)
    settings = Settings(_env_file=None)

    assert settings.llm_primary == "ollama"
    assert settings.llm_fallback == "anthropic"
