import logging

from sqlalchemy.orm import Session

from app.ai.vision_prompt import (
    BATCH_EXTRACTION_USER_MESSAGE,
    EXTRACTION_USER_MESSAGE,
    build_batch_extraction_system_prompt,
    build_extraction_system_prompt,
)
from app.ai.vision_schema import ExtractionBatch, TransactionExtraction
from app.ingestion.image_processing import UnsupportedImageError, process_screenshot
from app.llm.base import LLMUnavailableError, LLMValidationError
from app.llm.factory import get_provider
from app.models.category import Category, owned_or_system

logger = logging.getLogger("finpilot.extraction")


class ExtractionFailedError(Exception):
    """Raised whenever we can't hand back a trustworthy extraction — a bad
    upload, an unreachable provider, or a response that failed schema
    validation. Callers turn this into a clean 4xx/5xx, never a raw model
    response or a stack trace.

    `kind` separates "the user can retry" from "the server needs fixing", so
    the API can answer honestly: a missing key is a 503 with a message that
    says so, not a "please try again" that can never succeed."""

    def __init__(self, message: str, kind: str = "other"):
        super().__init__(message)
        self.kind = kind

    @property
    def http_status(self) -> int:
        if self.kind in ("not_configured", "auth", "model"):
            return 503  # server-side setup problem; retrying won't help
        if self.kind == "rate_limited":
            return 429
        return 422


def _unavailable_failure(exc: LLMUnavailableError) -> ExtractionFailedError:
    """The user-facing explanation for a provider that couldn't answer. Names
    the environment variable to fix, never its value."""
    reason = getattr(exc, "reason", LLMUnavailableError.OTHER)
    if reason == LLMUnavailableError.NOT_CONFIGURED:
        return ExtractionFailedError(
            "Screenshot reading isn't set up on this server yet — an administrator needs to set ANTHROPIC_API_KEY.",
            "not_configured",
        )
    if reason == LLMUnavailableError.AUTH:
        return ExtractionFailedError(
            "The server's Anthropic API key was rejected — an administrator needs to check ANTHROPIC_API_KEY.", "auth"
        )
    if reason == LLMUnavailableError.MODEL:
        return ExtractionFailedError(
            "The configured vision model isn't available — an administrator needs to check ANTHROPIC_MODEL.", "model"
        )
    if reason == LLMUnavailableError.RATE_LIMITED:
        return ExtractionFailedError("Screenshot reading is busy right now — wait a minute and try again.", "rate_limited")
    return ExtractionFailedError("Could not read this image right now — please try again.", "other")


def _extract(jpeg_bytes: bytes, media_type: str, system_prompt: str, user_text: str) -> TransactionExtraction:
    provider = get_provider("vision")
    result = provider.analyze_image(jpeg_bytes, media_type, system_prompt, user_text, TransactionExtraction)
    assert isinstance(result, TransactionExtraction)
    return result


def extract_transaction(db: Session, raw_image: bytes, user_id: str) -> TransactionExtraction:
    try:
        jpeg_bytes, media_type = process_screenshot(raw_image)
    except UnsupportedImageError as exc:
        raise ExtractionFailedError(str(exc)) from exc

    category_names = [
        c.name for c in db.query(Category).filter(owned_or_system(user_id)).order_by(Category.name).all()
    ]
    system_prompt = build_extraction_system_prompt(category_names)

    try:
        extraction = _extract(jpeg_bytes, media_type, system_prompt, EXTRACTION_USER_MESSAGE)
    except LLMUnavailableError as exc:
        logger.warning("Screenshot extraction failed (%s): %s", getattr(exc, "reason", "other"), exc)
        raise _unavailable_failure(exc) from exc
    except LLMValidationError as exc:
        logger.warning("Screenshot extraction returned an invalid shape: %s", exc)
        raise ExtractionFailedError("Could not confidently read this image.") from exc

    # Extra guard beyond the prompt: never hand back a category we don't
    # actually have, even if the model ignored the instruction.
    if extraction.category is not None and extraction.category not in category_names:
        extraction.category = None
        extraction.unreadable_fields = [*extraction.unreadable_fields, "category"]

    return extraction


# ~120 tokens per extracted transaction × MAX_BATCH_TRANSACTIONS, with headroom —
# the default 1024 would truncate a long statement screenshot mid-JSON.
_BATCH_MAX_TOKENS = 8192


def extract_transactions(db: Session, raw_image: bytes, user_id: str) -> ExtractionBatch:
    """Reads every transaction out of a screenshot (one confirmation, or a
    statement/SMS-list with many). Writes nothing; the image is never stored."""
    try:
        jpeg_bytes, media_type = process_screenshot(raw_image)
    except UnsupportedImageError as exc:
        raise ExtractionFailedError(str(exc)) from exc

    category_names = [
        c.name for c in db.query(Category).filter(owned_or_system(user_id)).order_by(Category.name).all()
    ]
    system_prompt = build_batch_extraction_system_prompt(category_names)

    try:
        provider = get_provider("vision")
        batch = provider.analyze_image(
            jpeg_bytes, media_type, system_prompt, BATCH_EXTRACTION_USER_MESSAGE, ExtractionBatch,
            max_tokens=_BATCH_MAX_TOKENS,
        )
        assert isinstance(batch, ExtractionBatch)
    except LLMUnavailableError as exc:
        logger.warning("Screenshot batch extraction failed (%s): %s", getattr(exc, "reason", "other"), exc)
        raise _unavailable_failure(exc) from exc
    except LLMValidationError as exc:
        logger.warning("Screenshot batch extraction returned an invalid shape: %s", exc)
        raise ExtractionFailedError("Could not confidently read this image.") from exc

    # Keep only real transactions with something to review; the model is told
    # not to return anything else but this is the guard if it does.
    kept: list[TransactionExtraction] = []
    for item in batch.transactions:
        if not item.is_transaction:
            continue
        if item.category is not None and item.category not in category_names:
            item.category = None
            item.unreadable_fields = [*item.unreadable_fields, "category"]
        kept.append(item)

    batch.transactions = kept
    return batch
