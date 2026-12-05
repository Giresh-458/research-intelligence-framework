from __future__ import annotations

import pytest

import core.llm_provider as llm_provider

_REAL_GENERATE = llm_provider.generate

_GROQ = {
    "api_key": "test-key",
    "endpoint": "https://api.groq.com/openai/v1/chat/completions",
    "model": "llama-3.3-70b-versatile",
    "timeout": 5,
    "max_tokens": 64,
}


def _local_fails(prompt, model=None):
    raise RuntimeError("connection refused")


def test_local_provider_wins_and_groq_is_not_called(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(llm_provider, "_request_local", lambda prompt, model=None: "local answer")
    monkeypatch.setattr(llm_provider, "_groq_settings", lambda: _GROQ)
    monkeypatch.setattr(llm_provider, "_request_groq", lambda prompt, settings: calls.append("groq") or "groq answer")

    assert _REAL_GENERATE("hello") == "local answer"
    assert calls == []


def test_local_failure_falls_back_to_groq(monkeypatch):
    monkeypatch.setattr(llm_provider, "_request_local", _local_fails)
    monkeypatch.setattr(llm_provider, "_groq_settings", lambda: _GROQ)
    monkeypatch.setattr(llm_provider, "_request_groq", lambda prompt, settings: "groq answer")

    assert _REAL_GENERATE("hello") == "groq answer"


def test_both_fail_raises_typed_error_with_both_reasons(monkeypatch):
    monkeypatch.setattr(llm_provider, "_request_local", _local_fails)

    def groq_fails(prompt, settings):
        raise RuntimeError("HTTP 401 unauthorized")

    monkeypatch.setattr(llm_provider, "_groq_settings", lambda: _GROQ)
    monkeypatch.setattr(llm_provider, "_request_groq", groq_fails)

    with pytest.raises(llm_provider.LLMUnavailableError) as info:
        _REAL_GENERATE("hello")
    message = str(info.value)
    assert "local Ollama" in message and "connection refused" in message
    assert "Groq" in message and "401" in message
    assert isinstance(info.value, RuntimeError)


def test_no_groq_key_means_no_fallback_attempt(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(llm_provider, "_request_local", _local_fails)
    monkeypatch.setattr(llm_provider, "_groq_settings", lambda: None)
    monkeypatch.setattr(llm_provider, "_request_groq", lambda prompt, settings: calls.append("groq"))

    with pytest.raises(llm_provider.LLMUnavailableError) as info:
        _REAL_GENERATE("hello")
    assert calls == []
    assert "No LLM provider available" in str(info.value)


def test_empty_prompt_still_rejected(monkeypatch):
    monkeypatch.setattr(llm_provider, "_request_local", lambda prompt, model=None: "should not run")
    with pytest.raises(ValueError):
        _REAL_GENERATE("   ")


def test_groq_settings_from_environment(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "env-key")
    monkeypatch.delenv("GROQ_BASE_URL", raising=False)
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    monkeypatch.delenv("RIF_LLM_DISABLE_GROQ", raising=False)

    settings = llm_provider._groq_settings()
    assert settings is not None
    assert settings["api_key"] == "env-key"
    assert settings["endpoint"] == "https://api.groq.com/openai/v1/chat/completions"
    assert settings["model"]

    monkeypatch.setenv("GROQ_BASE_URL", "https://example.test/openai/v1")
    assert llm_provider._groq_settings()["endpoint"] == "https://example.test/openai/v1/chat/completions"

    monkeypatch.setenv("RIF_LLM_DISABLE_GROQ", "1")
    assert llm_provider._groq_settings() is None


def test_groq_response_parsing(monkeypatch):
    monkeypatch.setattr(
        llm_provider,
        "_send_groq_request",
        lambda payload, endpoint, api_key, timeout: {"choices": [{"message": {"content": "  hi there  "}}]},
    )
    assert llm_provider._request_groq("prompt", _GROQ) == "hi there"

    monkeypatch.setattr(
        llm_provider,
        "_send_groq_request",
        lambda payload, endpoint, api_key, timeout: {"choices": []},
    )
    with pytest.raises(RuntimeError, match="did not contain generated text"):
        llm_provider._request_groq("prompt", _GROQ)


def test_groq_payload_shape(monkeypatch):
    captured: dict = {}

    def fake_send(payload, endpoint, api_key, timeout):
        captured.update(payload=payload, endpoint=endpoint, api_key=api_key, timeout=timeout)
        return {"choices": [{"message": {"content": "ok"}}]}

    monkeypatch.setattr(llm_provider, "_send_groq_request", fake_send)
    assert llm_provider._request_groq("  hello  ", _GROQ) == "ok"
    assert captured["endpoint"] == _GROQ["endpoint"]
    assert captured["api_key"] == "test-key"
    assert captured["timeout"] == 5
    assert captured["payload"]["model"] == "llama-3.3-70b-versatile"
    assert captured["payload"]["messages"] == [{"role": "user", "content": "hello"}]
    assert captured["payload"]["temperature"] == 0
