from datetime import date

from sqlalchemy.orm import Session

from app.ingestion.csv_parser import NormalizedRow
from app.models.transaction import Transaction


def existing_keys(db: Session, dates: list[date], user_id: str) -> set[tuple[date, int, str]]:
    """Fetches (date, amount_minor, raw_description) for this user's existing
    rows in the given date range, so re-uploading an overlapping statement
    doesn't duplicate transactions already committed."""
    if not dates:
        return set()

    rows = (
        db.query(Transaction.date, Transaction.amount_minor, Transaction.raw_description)
        .filter(Transaction.date.in_(dates), Transaction.user_id == user_id)
        .all()
    )
    return {(d, amt, desc) for d, amt, desc in rows}


def flag_duplicates(
    db: Session, keys: list[tuple[date, int, str]], user_id: str
) -> list[str | None]:
    """For each (date, amount_minor, description) key, in order: "existing"
    if the account already has that transaction, "in_file" if an earlier key
    in this same batch matches, else None. Unlike `dedupe`, nothing is
    dropped — the review screen shows the flag and the user decides, since
    two identical rows can be two real purchases."""
    existing = existing_keys(db, [k[0] for k in keys], user_id)
    seen: set[tuple[date, int, str]] = set()
    flags: list[str | None] = []
    for key in keys:
        if key in existing:
            flags.append("existing")
        elif key in seen:
            flags.append("in_file")
        else:
            flags.append(None)
        seen.add(key)
    return flags


def dedupe(db: Session, rows: list[NormalizedRow], user_id: str) -> tuple[list[NormalizedRow], int]:
    """Returns (rows_to_insert, duplicate_count). Also drops duplicates
    within the same upload batch."""
    dates = [date.fromisoformat(r.date) for r in rows]
    existing = existing_keys(db, dates, user_id)

    seen_in_batch: set[tuple[str, int, str]] = set()
    kept: list[NormalizedRow] = []
    duplicates = 0

    for row in rows:
        key = (date.fromisoformat(row.date), row.amount_minor, row.description)
        batch_key = (row.date, row.amount_minor, row.description)
        if key in existing or batch_key in seen_in_batch:
            duplicates += 1
            continue
        seen_in_batch.add(batch_key)
        kept.append(row)

    return kept, duplicates
