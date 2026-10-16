import logging
from datetime import date

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.categorization import classifier
from app.categorization.service import categorize, categorize_with_confidence, fallback_category_id
from app.core.validation import user_write_lock
from app.ingestion.csv_parser import ColumnMapping, normalize_rows, validate_mapping
from app.ingestion.dedup import dedupe, flag_duplicates
from app.models.category import Category, owned_or_system
from app.models.transaction import Transaction
from app.schemas.transaction import BulkRow, ReviewRowOut

MAX_REVIEW_ROWS = 5000

logger = logging.getLogger("finpilot.ingestion")


class TooManyRowsError(ValueError):
    pass


class BulkSaveError(Exception):
    """The database write failed and was rolled back; nothing was saved."""


def build_review_rows(
    db: Session, raw: bytes, mapping: ColumnMapping, user_id: str, columns: list[str]
) -> tuple[list[ReviewRowOut], int]:
    """Everything the shared review table needs for a CSV: every parseable
    row with a suggested category and a duplicate flag. Writes nothing."""
    validate_mapping(columns, mapping)
    rows, unparseable = normalize_rows(raw, mapping)
    if len(rows) > MAX_REVIEW_ROWS:
        raise TooManyRowsError(
            f"This file has {len(rows):,} transactions — more than the {MAX_REVIEW_ROWS:,} we can review at once. "
            "Split it into smaller date ranges and upload them separately."
        )

    flags = flag_duplicates(db, [(date.fromisoformat(r.date), r.amount_minor, r.description) for r in rows], user_id)

    out: list[ReviewRowOut] = []
    for row, flag in zip(rows, flags, strict=True):
        category_name, confidence = categorize_with_confidence(db, row.description, user_id)
        out.append(
            ReviewRowOut(
                row_id=row.source_row_index,
                date=date.fromisoformat(row.date),
                description=row.description,
                amount_minor=row.amount_minor,
                category=category_name,
                confidence=confidence,
                duplicate=flag,
            )
        )
    return out, unparseable


def insert_reviewed_rows(db: Session, rows: list[BulkRow], source: str, user_id: str) -> tuple[int, int]:
    """Saves rows the user has reviewed, all-or-nothing. Returns
    (inserted, duplicates_skipped). Raises BulkSaveError (after rolling back)
    if the database write fails.

    Duplicates are re-checked server-side (the client's flags aren't trusted
    and the account may have changed since review); a flagged row is only
    inserted if the user explicitly ticked it (`allow_duplicate`)."""
    # One lookup for every category the user can use, instead of one per row.
    category_ids = {c.name: c.id for c in db.query(Category).filter(owned_or_system(user_id)).all()}
    fallback_id = fallback_category_id(db, user_id)

    inserted = 0
    duplicates_skipped = 0
    any_user_confirmed = False

    with user_write_lock(user_id):
        flags = flag_duplicates(db, [(r.date, r.amount_minor, r.description) for r in rows], user_id)

        for row, flag in zip(rows, flags, strict=True):
            if flag and not row.allow_duplicate:
                duplicates_skipped += 1
                continue

            category_id = category_ids.get(row.category) if row.category else None
            if category_id:
                category_confirmed = row.category_edited  # a guess stays a guess
                any_user_confirmed = any_user_confirmed or row.category_edited
            else:
                try:
                    category_id, _confident = categorize(db, row.description, user_id)
                except Exception as exc:  # a classifier hiccup must not lose the user's import
                    logger.warning("Auto-categorization failed: %s (user=%s)", type(exc).__name__, user_id)
                    category_id = None
                category_id = category_id or fallback_id
                category_confirmed = False

            db.add(
                Transaction(
                    user_id=user_id,
                    date=row.date,
                    description=row.description,
                    raw_description=row.description,
                    amount_minor=row.amount_minor,
                    category_id=category_id,
                    category_confirmed=category_confirmed,
                    source=source,
                )
            )
            inserted += 1

        try:
            db.commit()
        except SQLAlchemyError as exc:
            db.rollback()
            logger.error("Bulk save failed: %s (user=%s, rows=%d)", type(exc).__name__, user_id, len(rows))
            raise BulkSaveError from exc

    if any_user_confirmed:
        try:
            classifier.train(db, user_id)
        except Exception as exc:
            logger.warning("Classifier retraining failed: %s (user=%s)", type(exc).__name__, user_id)

    return inserted, duplicates_skipped


def commit_rows(
    db: Session,
    raw: bytes,
    mapping: ColumnMapping,
    user_id: str,
    category_overrides: dict[int, str] | None = None,
) -> tuple[int, int, int]:
    """Returns (inserted, duplicates_skipped, unparseable_skipped).

    category_overrides maps a row's original CSV position (NormalizedRow.
    source_row_index) to a category name — this is how a user's edit in the
    preview table actually gets applied, rather than being cosmetic."""
    category_overrides = category_overrides or {}
    all_rows, unparseable = normalize_rows(raw, mapping)
    to_insert, duplicates = dedupe(db, all_rows, user_id)

    any_override_applied = False

    for row in to_insert:
        override_name = category_overrides.get(row.source_row_index)
        if override_name:
            override_category = (
                db.query(Category)
                .filter(Category.name == override_name, owned_or_system(user_id))
                .first()
            )
        else:
            override_category = None

        if override_category:
            category_id = override_category.id
            category_confirmed = True  # the user picked this, not a guess
            any_override_applied = True
        else:
            category_id, _confident = categorize(db, row.description, user_id)
            category_confirmed = False

        db.add(
            Transaction(
                user_id=user_id,
                date=date.fromisoformat(row.date),
                description=row.description,
                raw_description=row.description,
                amount_minor=row.amount_minor,
                category_id=category_id,
                category_confirmed=category_confirmed,
                source="csv",
            )
        )

    db.commit()

    if any_override_applied:
        classifier.train(db, user_id)

    return len(to_insert), duplicates, unparseable
