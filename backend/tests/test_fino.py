"""Integration tests for the Fino router. _stream_reply is monkeypatched
(same pattern as the recommendations tests) so these never hit a real
LLM provider."""
import pytest

from app.llm.base import LLMUnavailableError
from app.routers.fino import _llm_configured as real_llm_configured


@pytest.fixture(autouse=True)
def _llm_configured(monkeypatch):
    """These tests exercise the language-model path with a mocked stream, so
    pretend a model is configured; the no-model path is tested explicitly."""
    monkeypatch.setattr("app.routers.fino._llm_configured", lambda: True)


def _mock_stream(chunks):
    def _stream(system_prompt, messages, max_tokens=1024):
        yield from chunks

    return _stream


def test_messages_requires_a_session(client):
    response = client.get("/api/fino/messages")
    assert response.status_code == 401


def test_empty_history_for_new_user(auth_client):
    response = auth_client.get("/api/fino/messages")
    assert response.status_code == 200
    assert response.json() == []


def test_sending_a_message_persists_user_and_assistant_turns(auth_client, monkeypatch):
    monkeypatch.setattr("app.routers.fino._stream_reply", _mock_stream(["Hello", " there!"]))

    response = auth_client.post("/api/fino/messages", json={"message": "How am I doing this month?"})
    assert response.status_code == 200
    assert response.text == "Hello there!"

    history = auth_client.get("/api/fino/messages").json()
    assert len(history) == 2
    assert history[0]["role"] == "user"
    assert history[0]["content"] == "How am I doing this month?"
    assert history[1]["role"] == "assistant"
    assert history[1]["content"] == "Hello there!"


def test_stream_failure_falls_back_to_the_rule_based_reply(auth_client, monkeypatch):
    def _always_fails(system_prompt, messages, max_tokens=1024):
        raise LLMUnavailableError("boom")
        yield  # pragma: no cover - makes this a generator

    monkeypatch.setattr("app.routers.fino._stream_reply", _always_fails)

    response = auth_client.post("/api/fino/messages", json={"message": "hi"})
    assert response.status_code == 200
    assert "I'm Fino" in response.text
    assert "trouble connecting" not in response.text

    history = auth_client.get("/api/fino/messages").json()
    assert history[1]["content"] == response.text


def test_rate_limit_returns_429_after_too_many_requests(auth_client, monkeypatch):
    monkeypatch.setattr("app.routers.fino._stream_reply", _mock_stream(["ok"]))
    monkeypatch.setattr("app.routers.fino.settings.fino_rate_limit_per_minute", 2)

    for _ in range(2):
        assert auth_client.post("/api/fino/messages", json={"message": "hi"}).status_code == 200

    response = auth_client.post("/api/fino/messages", json={"message": "hi"})
    assert response.status_code == 429


def test_a_second_user_never_sees_the_first_users_fino_history(client, monkeypatch):
    from app.core.security import GoogleIdentity

    monkeypatch.setattr(
        "app.routers.auth.verify_google_id_token",
        lambda token: GoogleIdentity(sub="fino-user-a", email="a@example.com", name="A", picture=None),
    )
    client.post("/api/auth/google", json={"id_token": "ta"})
    monkeypatch.setattr("app.routers.fino._stream_reply", _mock_stream(["hi from A"]))
    client.post("/api/fino/messages", json={"message": "hello"})

    monkeypatch.setattr(
        "app.routers.auth.verify_google_id_token",
        lambda token: GoogleIdentity(sub="fino-user-b", email="b@example.com", name="B", picture=None),
    )
    client.post("/api/auth/google", json={"id_token": "tb"})
    history_b = client.get("/api/fino/messages").json()

    assert history_b == []


def test_without_a_model_fino_answers_from_rules_and_never_calls_the_llm(auth_client, monkeypatch):
    monkeypatch.setattr("app.routers.fino._llm_configured", lambda: False)

    def _must_not_be_called(*args, **kwargs):
        raise AssertionError("the LLM must not be called when none is configured")

    monkeypatch.setattr("app.routers.fino._stream_reply", _must_not_be_called)

    response = auth_client.post("/api/fino/messages", json={"message": "What is a SIP?"})
    assert response.status_code == 200
    assert "Systematic Investment Plan" in response.text

    history = auth_client.get("/api/fino/messages").json()
    assert [m["role"] for m in history] == ["user", "assistant"]
    assert history[1]["content"] == response.text


def test_llm_is_considered_unconfigured_without_an_api_key(monkeypatch):
    from app.routers import fino

    monkeypatch.setattr(fino.settings, "llm_provider_fino", "claude")
    monkeypatch.setattr(fino.settings, "anthropic_api_key", "")
    assert real_llm_configured() is False
    monkeypatch.setattr(fino.settings, "anthropic_api_key", "sk-test")
    assert real_llm_configured() is True
