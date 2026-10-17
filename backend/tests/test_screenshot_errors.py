"""Why a screenshot can't be read, and what the user is told. A missing or
rejected API key is a server setup problem — it must say so (503) instead of
a "please try again" that can never succeed."""
import io

import anthropic
import httpx
import pytest
from PIL import Image

from app.ai.extraction import ExtractionFailedError, extract_transaction, extract_transactions
from app.llm.base import LLMUnavailableError
from app.llm.providers.claude import ClaudeProvider

USER_ID = "11111111-1111-1111-1111-111111111111"


@pytest.fixture(autouse=True)
def _fresh_rate_limiter():
    """The per-IP scan limiter keeps module-level state; without a reset, the
    endpoint tests here would trip it (429) depending on what ran before."""
    from app.core import rate_limit

    rate_limit._hits.clear()
    yield
    rate_limit._hits.clear()


def png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (40, 40), (200, 50, 50)).save(buf, format="PNG")
    return buf.getvalue()


def api_error(cls, status: int) -> anthropic.APIStatusError:
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    response = httpx.Response(status, request=request, json={"type": "error", "error": {"type": "x", "message": "boom"}})
    return cls("boom", response=response, body=None)


class FakeAnthropic:
    def __init__(self, error: Exception):
        self.messages = self
        self._error = error

    def create(self, **kwargs):
        raise self._error


# --- the provider classifies failures ---------------------------------------------


def test_missing_key_is_reported_as_not_configured():
    provider = ClaudeProvider("some-model", api_key="")
    with pytest.raises(LLMUnavailableError) as caught:
        provider.analyze_image(b"x", "image/jpeg", "sys", "user", dict)
    assert caught.value.reason == LLMUnavailableError.NOT_CONFIGURED


@pytest.mark.parametrize(
    "error, reason",
    [
        (api_error(anthropic.AuthenticationError, 401), LLMUnavailableError.AUTH),
        (api_error(anthropic.PermissionDeniedError, 403), LLMUnavailableError.AUTH),
        (api_error(anthropic.NotFoundError, 404), LLMUnavailableError.MODEL),
        (api_error(anthropic.RateLimitError, 429), LLMUnavailableError.RATE_LIMITED),
        (api_error(anthropic.InternalServerError, 500), LLMUnavailableError.OTHER),
        (anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.anthropic.com")), LLMUnavailableError.OTHER),
    ],
)
def test_anthropic_errors_are_classified(monkeypatch, error, reason):
    provider = ClaudeProvider("some-model", api_key="sk-ant-test-not-real")
    monkeypatch.setattr(anthropic, "Anthropic", lambda **kwargs: FakeAnthropic(error))
    with pytest.raises(LLMUnavailableError) as caught:
        provider.analyze_image(b"x", "image/jpeg", "sys", "user", dict)
    assert caught.value.reason == reason
    assert "sk-ant" not in str(caught.value)  # the key never ends up in an error message


# --- the extractor turns each reason into an honest message -----------------------


class Failing:
    def __init__(self, reason: str):
        self.reason = reason

    def analyze_image(self, *args, **kwargs):
        raise LLMUnavailableError("detail", self.reason)


@pytest.mark.parametrize(
    "reason, status, kind, must_mention",
    [
        (LLMUnavailableError.NOT_CONFIGURED, 503, "not_configured", "ANTHROPIC_API_KEY"),
        (LLMUnavailableError.AUTH, 503, "auth", "ANTHROPIC_API_KEY"),
        (LLMUnavailableError.MODEL, 503, "model", "ANTHROPIC_MODEL"),
        (LLMUnavailableError.RATE_LIMITED, 429, "rate_limited", "try again"),
        (LLMUnavailableError.OTHER, 422, "other", "try again"),
    ],
)
@pytest.mark.parametrize("extract", [extract_transaction, extract_transactions])
def test_each_failure_has_its_own_status_and_message(db_session, monkeypatch, extract, reason, status, kind, must_mention):
    monkeypatch.setattr("app.ai.extraction.get_provider", lambda purpose: Failing(reason))
    monkeypatch.setattr("app.ai.extraction._extract", lambda *a, **k: Failing(reason).analyze_image())

    with pytest.raises(ExtractionFailedError) as caught:
        extract(db_session, png(), USER_ID)

    assert caught.value.kind == kind
    assert caught.value.http_status == status
    assert must_mention in str(caught.value)


# --- the endpoints answer with those statuses -------------------------------------


@pytest.mark.parametrize("route", ["/transactions/extract", "/transactions/extract-batch"])
@pytest.mark.parametrize(
    "reason, status",
    [(LLMUnavailableError.NOT_CONFIGURED, 503), (LLMUnavailableError.RATE_LIMITED, 429), (LLMUnavailableError.OTHER, 422)],
)
def test_endpoints_return_the_matching_status(auth_client, monkeypatch, route, reason, status):
    monkeypatch.setattr("app.ai.extraction.get_provider", lambda purpose: Failing(reason))
    monkeypatch.setattr("app.ai.extraction._extract", lambda *a, **k: Failing(reason).analyze_image())

    res = auth_client.post(route, files={"file": ("a.png", png(), "image/png")})

    assert res.status_code == status
    assert isinstance(res.json()["detail"], str) and res.json()["detail"]
