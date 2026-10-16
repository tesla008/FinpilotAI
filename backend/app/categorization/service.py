import logging

from sqlalchemy.orm import Session

from app.categorization import classifier
from app.categorization.rules import match_keyword_rule
from app.models.category import Category, owned_or_system

logger = logging.getLogger("finpilot.categorization")


def categorize(db: Session, description: str, user_id: str) -> tuple[str | None, bool]:
    """Returns (category_id, was_confident). Tries the ML classifier first
    (once there's enough confirmed history), then falls back to keyword
    rules, then "Other" is left for the caller to assign if both miss."""
    ml_result = classifier.predict(description, user_id)
    if ml_result:
        category_name, _confidence = ml_result
        category = (
            db.query(Category)
            .filter(Category.name == category_name, owned_or_system(user_id))
            .first()
        )
        if category:
            return category.id, True

    rule_match = match_keyword_rule(description)
    if rule_match:
        category = (
            db.query(Category)
            .filter(Category.name == rule_match, owned_or_system(user_id))
            .first()
        )
        if category:
            return category.id, True

    return None, False


def categorize_with_confidence(db: Session, description: str, user_id: str) -> tuple[str | None, float | None]:
    """Returns (category_name, confidence). Confidence is only ever a real
    number when the ML classifier produced one — a keyword-rule match is
    "confident" in the boolean sense `categorize()` uses, but we don't have
    an actual probability for it, so it comes back as None rather than a
    made-up number. Used by the CSV preview, which shows the confidence bar
    only when there's a genuine score behind it."""
    ml_result = classifier.predict(description, user_id)
    if ml_result:
        category_name, confidence = ml_result
        return category_name, confidence

    rule_match = match_keyword_rule(description)
    if rule_match:
        return rule_match, None

    return None, None


class CategoryNotFoundError(ValueError):
    """The category id isn't one this user may use — it doesn't exist, or it
    belongs to someone else. Deliberately the same error for both so the
    response never reveals that another user's category exists."""


FALLBACK_CATEGORY_NAME = "Other"


def fallback_category_id(db: Session, user_id: str) -> str | None:
    """The shared "Other" category — where a transaction lands when nothing
    else fits, instead of being left uncategorised."""
    category = (
        db.query(Category)
        .filter(Category.name == FALLBACK_CATEGORY_NAME, Category.is_system.is_(True), owned_or_system(user_id))
        .first()
    )
    return category.id if category else None


def resolve_category(
    db: Session, requested_category_id: str | None, description: str, user_id: str
) -> tuple[str | None, bool]:
    """Returns (category_id, confirmed) for a new transaction.

    - A category the user picked must be one they can use (own or system), else
      CategoryNotFoundError. A picked category is "confirmed".
    - Otherwise auto-categorize; if the categorizer is unsure — or errors —
      fall back to "Other". An auto-assigned category is never "confirmed"."""
    if requested_category_id is not None:
        owned = (
            db.query(Category.id)
            .filter(Category.id == requested_category_id, owned_or_system(user_id))
            .first()
        )
        if owned is None:
            raise CategoryNotFoundError("That category doesn't exist.")
        return requested_category_id, True

    try:
        guessed_id, _confident = categorize(db, description, user_id)
    except Exception as exc:  # a classifier hiccup must never block saving an expense
        logger.warning("Auto-categorization failed (%s); using fallback category", type(exc).__name__)
        guessed_id = None
    return guessed_id or fallback_category_id(db, user_id), False
