"""Tests for GeminiClient HTTPS payload construction, headers, multi-turn history, and errors."""

import json

from ai.conversation import ConversationBuffer, ConversationTurn
from ai.gemini_client import GeminiClient


def test_gemini_payload_and_headers():
    captured = {}

    def fake_transport(url, headers, payload, timeout):
        captured["url"] = url
        captured["headers"] = headers
        captured["payload"] = payload
        captured["timeout"] = timeout
        return 200, json.dumps({"candidates": [{"content": {"parts": [{"text": "Machine learning learns patterns from data."}]}}]})

    client = GeminiClient(api_key_provider=lambda: "TEST_API_KEY_123", transport=fake_transport)
    history = [
        ConversationTurn(role="user", content="Hi Jarvis", timestamp="2026-01-01T10:00:00"),
        ConversationTurn(role="assistant", content="Hello, sir.", timestamp="2026-01-01T10:00:01"),
    ]
    resp = client.generate(
        prompt="What is machine learning?",
        system_instruction="Be concise.",
        history=history,
    )

    assert resp.ok is True
    assert "Machine learning" in resp.text
    assert captured["url"].startswith("https://generativelanguage.googleapis.com/")
    assert captured["headers"]["x-goog-api-key"] == "TEST_API_KEY_123"
    assert len(captured["payload"]["contents"]) == 3
    assert captured["payload"]["contents"][1]["role"] == "model"


def test_gemini_missing_key_http_error_and_timeout():
    no_key_client = GeminiClient(api_key_provider=lambda: None)
    missing = no_key_client.generate("Hello")
    assert missing.ok is False
    assert "API key" in (missing.error_message or "")

    err_client = GeminiClient(
        api_key_provider=lambda: "KEY",
        transport=lambda _u, _h, _p, _t: (401, json.dumps({"error": {"message": "Invalid API key"}})),
    )
    http_fail = err_client.generate("Hello")
    assert http_fail.ok is False
    assert http_fail.status_code == 401
    assert "API key" in (http_fail.error_message or "")

    def timeout_transport(_u, _h, _p, _t):
        raise TimeoutError("timed out")

    timeout_client = GeminiClient(api_key_provider=lambda: "KEY", transport=timeout_transport)
    timed_out = timeout_client.generate("Hello")
    assert timed_out.ok is False
    assert "timed out" in (timed_out.error_message or "").lower()


def test_gemini_accepts_conversation_buffer_dict_history():
    captured = {}

    def fake_transport(url, headers, payload, timeout):
        captured["payload"] = payload
        return 200, json.dumps({"candidates": [{"content": {"parts": [{"text": "Doing well, sir."}]}}]})

    buf = ConversationBuffer()
    buf.add_turn("user", "hi")
    buf.add_turn("assistant", "Hello, sir.")
    client = GeminiClient(api_key_provider=lambda: "KEY", transport=fake_transport)
    resp = client.generate("how are you?", history=buf.to_gemini_contents())
    assert resp.ok is True
    assert resp.text == "Doing well, sir."
    assert len(captured["payload"]["contents"]) == 3
    assert captured["payload"]["contents"][1]["role"] == "model"


def test_gemini_transient_503_retry_backoff_and_recovery():
    sleeps = []
    attempts = [0]

    def recovering_transport(_url, _headers, _payload, _timeout):
        attempts[0] += 1
        if attempts[0] < 3:
            return 503, json.dumps({"error": {"message": "This model is currently experiencing high demand."}})
        return 200, json.dumps({"candidates": [{"content": {"parts": [{"text": "Recovered cleanly."}]}}]})

    client = GeminiClient(
        api_key_provider=lambda: "KEY",
        transport=recovering_transport,
        max_retries=2,
        retry_backoff_seconds=0.8,
        sleep_fn=sleeps.append,
    )
    resp = client.generate("Hello")
    assert resp.ok is True
    assert resp.text == "Recovered cleanly."
    assert attempts[0] == 3
    assert sleeps == [0.8, 1.6]

    # Persistent 503 stops after max_retries without infinite looping
    persistent_attempts = [0]

    def overloaded_transport(_url, _headers, _payload, _timeout):
        persistent_attempts[0] += 1
        return 503, json.dumps({"error": {"message": "Overloaded."}})

    fail_client = GeminiClient(
        api_key_provider=lambda: "KEY",
        transport=overloaded_transport,
        max_retries=2,
        retry_backoff_seconds=0.5,
        sleep_fn=lambda _s: None,
    )
    fail_resp = fail_client.generate("Hello")
    assert fail_resp.ok is False
    assert fail_resp.status_code == 503
    assert persistent_attempts[0] == 3
    assert "503" in (fail_resp.error_message or "")
