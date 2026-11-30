import json as jsonlib
import logging
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.ai.fino_context import build_fino_context
from app.ai.fino_history import split_history, to_anthropic_messages
from app.ai.fino_prompt import build_fino_system_prompt
from app.ai.fino_rules import reply as rule_based_reply
from app.core.config import get_settings
from app.core.database import SessionLocal, get_db
from app.core.rate_limit import enforce_ip_rate_limit
from app.core.security import get_effective_user
from app.llm.base import LLMUnavailableError
from app.llm.factory import get_provider
from app.models.fino_message import FinoMessage
from app.models.user import User
from app.schemas.fino import FinoMessageResponse, FinoSendRequest

logger = logging.getLogger("finpilot.fino")
settings = get_settings()
router = APIRouter(prefix="/api/fino", tags=["fino"])

_CAPABILITIES_PATH = Path(__file__).resolve().parent.parent / "ai" / "platform_capabilities.json"
_capabilities_cache: dict | None = None

FALLBACK_MESSAGE = (
    "I'm having trouble connecting right now — give it a moment and try again. "
    "Your numbers on the dashboard are unaffected either way."
)


def _load_capabilities() -> dict:
    global _capabilities_cache
    if _capabilities_cache is None:
        _capabilities_cache = jsonlib.loads(_CAPABILITIES_PATH.read_text())
    return _capabilities_cache


def _llm_configured() -> bool:
    """Whether Fino has a language model to talk to. Without one it answers
    with the built-in rule-based finance chat (app/ai/fino_rules.py) rather
    than making a call that can only fail."""
    if settings.llm_provider_fino == "claude":
        return bool(settings.anthropic_api_key)
    return True


def _rule_based_reply(message: str, context: dict) -> str:
    try:
        return rule_based_reply(message, context)
    except Exception:  # noqa: BLE001 — a reply bug must never break the chat
        logger.exception("Rule-based Fino reply failed")
        return FALLBACK_MESSAGE


def _stream_reply(system_prompt: str, messages: list[dict]):
    provider = get_provider("fino")
    return provider.generate(messages=messages, system_prompt=system_prompt, stream=True)


@router.get("/messages", response_model=list[FinoMessageResponse])
def list_messages(db: Session = Depends(get_db), current_user: User = Depends(get_effective_user)):
    return (
        db.query(FinoMessage).filter(FinoMessage.user_id == current_user.id).order_by(FinoMessage.created_at).all()
    )


@router.post("/messages")
def send_message(
    request: Request,
    payload: FinoSendRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_effective_user),
):
    limit = settings.fino_demo_rate_limit_per_minute if current_user.is_demo else settings.fino_rate_limit_per_minute
    enforce_ip_rate_limit(request, f"fino-{current_user.id}", max_per_minute=limit)

    db.add(FinoMessage(user_id=current_user.id, role="user", content=payload.message))
    db.commit()

    history = (
        db.query(FinoMessage).filter(FinoMessage.user_id == current_user.id).order_by(FinoMessage.created_at).all()
    )
    recent, older_summary = split_history(history)
    context = build_fino_context(db, current_user.id)
    system_prompt = build_fino_system_prompt(context, _load_capabilities(), older_summary)
    messages = to_anthropic_messages(recent)
    user_id = current_user.id

    def generate():
        # Retry only covers the connection/first-chunk phase — once real
        # content has started streaming to the client we can't un-send
        # bytes, so a mid-stream failure just ends the stream rather than
        # restarting it (which would duplicate everything already sent).
        full_text = ""
        stream = None
        last_error: Exception | None = None

        if not _llm_configured():
            full_text = _rule_based_reply(payload.message, context)
            yield full_text
            _save_reply(user_id, full_text)
            return

        for attempt in range(2):
            try:
                stream = _stream_reply(system_prompt, messages)
                first_chunk = next(stream)
                full_text += first_chunk
                yield first_chunk
                last_error = None
                break
            except StopIteration:
                last_error = LLMUnavailableError("empty response")
            except LLMUnavailableError as exc:
                last_error = exc
                logger.warning("Fino stream failed to start (attempt %d): %s", attempt + 1, exc)

        if last_error is not None:
            # The model is configured but unreachable right now — answer from
            # the rule-based engine instead of a bare apology.
            full_text = _rule_based_reply(payload.message, context)
            yield full_text
        elif stream is not None:
            try:
                for delta in stream:
                    full_text += delta
                    yield delta
            except LLMUnavailableError as exc:
                logger.warning("Fino stream interrupted mid-response: %s", exc)

        _save_reply(user_id, full_text)

    return StreamingResponse(generate(), media_type="text/plain")


def _save_reply(user_id: str, content: str) -> None:
    # The request-scoped `db` dependency is closed by the time the streaming
    # generator actually runs (FastAPI tears down yield-dependencies right
    # after the endpoint returns, not after streaming finishes), so persist
    # the reply with a fresh session.
    session = SessionLocal()
    try:
        session.add(FinoMessage(user_id=user_id, role="assistant", content=content))
        session.commit()
    finally:
        session.close()
