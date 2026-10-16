import logging
from datetime import date, timedelta

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from sqlalchemy import or_
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.ai.extraction import ExtractionFailedError, extract_transaction, extract_transactions
from app.ai.vision_schema import ExtractionBatch, TransactionExtraction
from app.categorization import classifier
from app.categorization.service import CategoryNotFoundError, categorize_with_confidence, resolve_category
from app.core.config import get_settings
from app.core.database import get_db
from app.core.rate_limit import enforce_ip_rate_limit
from app.core.security import get_effective_user
from app.core.validation import user_write_lock
from app.ingestion import staging
from app.ingestion.csv_parser import ColumnMapping, CsvFormatError, build_preview, read_csv_with_header
from app.ingestion.service import (
    BulkSaveError,
    TooManyRowsError,
    build_review_rows,
    commit_rows,
    insert_reviewed_rows,
)
from app.models.base import utcnow
from app.models.category import Category
from app.models.transaction import Transaction
from app.models.user import User
from app.schemas.transaction import (
    BulkCommitRequest,
    BulkCommitResponse,
    CategoryGuess,
    TransactionCreate,
    TransactionResponse,
    TransactionUpdate,
    UploadCommitRequest,
    UploadCommitResponse,
    UploadPreviewResponse,
    UploadReviewRequest,
    UploadReviewResponse,
)

router = APIRouter(prefix="/transactions", tags=["transactions"])
settings = get_settings()
logger = logging.getLogger("finpilot.transactions")

# An identical transaction (same date, amount and description) created within
# this window is treated as a probable double-submit or a retry of a request
# whose response was lost, and is flagged rather than silently saved twice.
DUPLICATE_WINDOW = timedelta(seconds=60)


def _to_response(txn: Transaction) -> TransactionResponse:
    resp = TransactionResponse.model_validate(txn)
    resp.category_name = txn.category.name if txn.category_id and txn.category else None
    return resp


def _field_error(field: str, message: str) -> HTTPException:
    """A 422 shaped exactly like FastAPI's own validation errors, so the
    frontend maps it to the right form field the same way."""
    return HTTPException(422, detail=[{"loc": ["body", field], "msg": message, "type": "value_error"}])


def _commit_or_500(db: Session, user_id: str, action: str) -> None:
    """Commits, or rolls back and answers with a clean 500. Only the exception
    *class* is logged: SQLAlchemy error text embeds the bound parameters, i.e.
    the user's description and amount."""
    try:
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        logger.error("Could not %s: %s (user=%s)", action, type(exc).__name__, user_id)
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            f"Couldn't {action}. Nothing was changed — please try again.",
        ) from exc


def _retrain_safely(db: Session, user_id: str) -> None:
    """Retraining is a nice-to-have that runs after the row is already saved;
    if it throws, the request must still succeed — a 500 here would make the
    client retry and create a duplicate."""
    try:
        classifier.train(db, user_id)
    except Exception as exc:
        logger.warning("Classifier retraining failed: %s (user=%s)", type(exc).__name__, user_id)


def _recent_duplicate(db: Session, user_id: str, txn_date: date, amount_minor: int, description: str) -> Transaction | None:
    return (
        db.query(Transaction)
        .filter(
            Transaction.user_id == user_id,
            Transaction.date == txn_date,
            Transaction.amount_minor == amount_minor,
            Transaction.raw_description == description,
            Transaction.created_at >= utcnow() - DUPLICATE_WINDOW,
        )
        .first()
    )


@router.get("", response_model=list[TransactionResponse])
def list_transactions(
    date_from: date | None = None,
    date_to: date | None = None,
    category_id: str | None = None,
    amount_min_minor: int | None = None,
    amount_max_minor: int | None = None,
    search: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_effective_user),
):
    query = db.query(Transaction).filter(Transaction.user_id == current_user.id)
    if date_from:
        query = query.filter(Transaction.date >= date_from)
    if date_to:
        query = query.filter(Transaction.date <= date_to)
    if category_id:
        query = query.filter(Transaction.category_id == category_id)
    if amount_min_minor is not None:
        query = query.filter(Transaction.amount_minor >= amount_min_minor)
    if amount_max_minor is not None:
        query = query.filter(Transaction.amount_minor <= amount_max_minor)
    if search:
        like = f"%{search}%"
        query = query.filter(or_(Transaction.description.ilike(like), Transaction.raw_description.ilike(like)))

    txns = query.order_by(Transaction.date.desc(), Transaction.created_at.desc()).all()
    return [_to_response(t) for t in txns]


@router.post("", response_model=TransactionResponse, status_code=status.HTTP_201_CREATED)
def create_transaction(
    payload: TransactionCreate, db: Session = Depends(get_db), current_user: User = Depends(get_effective_user)
):
    amount_minor = payload.minor()

    try:
        category_id, category_confirmed = resolve_category(
            db, payload.category_id, payload.description, current_user.id
        )
    except CategoryNotFoundError as exc:
        logger.warning("Rejected a category the user can't use on create (user=%s)", current_user.id)
        raise _field_error("category_id", str(exc)) from exc

    # check-then-insert under a per-user lock so two simultaneous identical
    # requests can't both pass the duplicate check.
    with user_write_lock(current_user.id):
        if not payload.allow_duplicate:
            existing = _recent_duplicate(db, current_user.id, payload.date, amount_minor, payload.description)
            if existing is not None:
                logger.info("Flagged a probable duplicate create (user=%s)", current_user.id)
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    detail={
                        "code": "possible_duplicate",
                        "message": "An identical transaction was just added. If it's a second one, add it anyway.",
                        "existing_id": existing.id,
                    },
                )

        txn = Transaction(
            user_id=current_user.id,
            date=payload.date,
            description=payload.description,
            raw_description=payload.description,
            amount_minor=amount_minor,
            category_id=category_id,
            category_confirmed=category_confirmed,
            source="manual",
        )
        db.add(txn)
        _commit_or_500(db, current_user.id, "save the transaction")

    db.refresh(txn)

    if category_confirmed:
        _retrain_safely(db, current_user.id)

    return _to_response(txn)


@router.patch("/{transaction_id}", response_model=TransactionResponse)
def update_transaction(
    transaction_id: str,
    payload: TransactionUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_effective_user),
):
    txn = (
        db.query(Transaction)
        .filter(Transaction.id == transaction_id, Transaction.user_id == current_user.id)
        .first()
    )
    if not txn:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Transaction not found.")

    if payload.category_id is not None:
        try:
            resolve_category(db, payload.category_id, "", current_user.id)
        except CategoryNotFoundError as exc:
            logger.warning("Rejected a category the user can't use on update (user=%s)", current_user.id)
            raise _field_error("category_id", str(exc)) from exc

    category_changed = payload.category_id is not None and payload.category_id != txn.category_id

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(txn, field, value)

    if category_changed:
        # A user picking a category is exactly the override signal the
        # classifier should learn from next time it retrains.
        txn.category_confirmed = True

    _commit_or_500(db, current_user.id, "update the transaction")
    db.refresh(txn)

    if category_changed:
        _retrain_safely(db, current_user.id)

    return _to_response(txn)


@router.delete("/{transaction_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_transaction(
    transaction_id: str, db: Session = Depends(get_db), current_user: User = Depends(get_effective_user)
):
    txn = (
        db.query(Transaction)
        .filter(Transaction.id == transaction_id, Transaction.user_id == current_user.id)
        .first()
    )
    if not txn:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Transaction not found.")
    db.delete(txn)
    _commit_or_500(db, current_user.id, "delete the transaction")


@router.post("/upload/preview", response_model=UploadPreviewResponse)
async def upload_preview(
    file: UploadFile = File(...), db: Session = Depends(get_db), current_user: User = Depends(get_effective_user)
):
    raw = await file.read()
    if len(raw) > settings.max_csv_upload_mb * 1024 * 1024:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"File exceeds {settings.max_csv_upload_mb}MB limit.")
    if not raw:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Empty file.")

    try:
        preview = build_preview(raw)
    except CsvFormatError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    except Exception as exc:  # malformed CSV, bad encoding, etc.
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Could not parse CSV: {exc}") from exc

    # Best-effort category guess per previewed row, shown next to the sample
    # data so the user can correct it before committing — not persisted here.
    desc_col = preview.suggested_mapping.description
    guesses: list[CategoryGuess] = []
    if desc_col:
        for row in preview.sample_rows:
            category_name, confidence = categorize_with_confidence(
                db, str(row.get(desc_col, "")), current_user.id
            )
            guesses.append(CategoryGuess(category=category_name, confidence=confidence))
    else:
        guesses = [CategoryGuess(category=None, confidence=None) for _ in preview.sample_rows]

    token = staging.stage(raw)
    return UploadPreviewResponse(
        columns=preview.columns,
        suggested_mapping=preview.suggested_mapping.__dict__,
        sample_rows=preview.sample_rows,
        category_guesses=guesses,
        total_rows=preview.total_rows,
        upload_token=token,
    )


@router.post("/upload/commit", response_model=UploadCommitResponse)
def upload_commit(
    payload: UploadCommitRequest, db: Session = Depends(get_db), current_user: User = Depends(get_effective_user)
):
    raw = staging.retrieve(payload.upload_token)
    if raw is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Upload session expired — please re-upload the file.")

    mapping = ColumnMapping(**payload.mapping.model_dump())
    if not mapping.is_complete():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Column mapping is incomplete.")

    try:
        inserted, duplicates, unparseable = commit_rows(
            db, raw, mapping, current_user.id, payload.category_overrides
        )
    except Exception as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Could not import CSV: {exc}") from exc

    return UploadCommitResponse(inserted=inserted, duplicates_skipped=duplicates, unparseable_skipped=unparseable)


@router.post("/extract", response_model=TransactionExtraction)
async def extract_from_screenshot(
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_effective_user),
):
    """Reads a transaction out of a screenshot via Claude vision. Extract and
    save are deliberately two separate calls — this endpoint writes nothing
    to the database and the image is never persisted, only held in memory
    for the duration of the request."""
    enforce_ip_rate_limit(request, "extract", max_per_minute=settings.screenshot_extract_rate_limit_per_minute)

    raw = await file.read()
    if len(raw) > settings.max_screenshot_upload_mb * 1024 * 1024:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Image exceeds {settings.max_screenshot_upload_mb}MB limit.")

    try:
        return extract_transaction(db, raw, current_user.id)
    except ExtractionFailedError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc


@router.post("/upload/review", response_model=UploadReviewResponse)
def upload_review(
    payload: UploadReviewRequest, db: Session = Depends(get_db), current_user: User = Depends(get_effective_user)
):
    """Parses the staged CSV with the (possibly user-corrected) column
    mapping and returns every row — suggested category and duplicate flag
    included — for the shared review table. Writes nothing."""
    raw = staging.retrieve(payload.upload_token)
    if raw is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Upload session expired — please re-upload the file.")

    mapping = ColumnMapping(**payload.mapping.model_dump())
    try:
        columns = list(read_csv_with_header(raw)[0].columns)
        rows, unparseable = build_review_rows(db, raw, mapping, current_user.id, columns)
    except (CsvFormatError, TooManyRowsError) as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc

    if not rows:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "No rows could be read with these columns — check that the date and amount columns are right.",
        )
    return UploadReviewResponse(rows=rows, unparseable_skipped=unparseable)


@router.post("/bulk", response_model=BulkCommitResponse, status_code=status.HTTP_201_CREATED)
def bulk_create(
    payload: BulkCommitRequest, db: Session = Depends(get_db), current_user: User = Depends(get_effective_user)
):
    """The single save point for the review table — CSV and screenshot both
    end here. Duplicates are re-checked server-side and skipped unless the
    row was explicitly allowed."""
    try:
        inserted, duplicates = insert_reviewed_rows(db, payload.rows, payload.source, current_user.id)
    except BulkSaveError as exc:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "Couldn't save these transactions. Nothing was added — please try again.",
        ) from exc
    return BulkCommitResponse(inserted=inserted, duplicates_skipped=duplicates)


@router.post("/extract-batch", response_model=ExtractionBatch)
async def extract_batch_from_screenshot(
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_effective_user),
):
    """Like /extract, but returns every transaction visible in the image (a
    statement screenshot can hold many). Writes nothing; the image is never
    persisted."""
    enforce_ip_rate_limit(request, "extract", max_per_minute=settings.screenshot_extract_rate_limit_per_minute)

    raw = await file.read()
    if len(raw) > settings.max_screenshot_upload_mb * 1024 * 1024:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Image exceeds {settings.max_screenshot_upload_mb}MB limit.")

    try:
        return extract_transactions(db, raw, current_user.id)
    except ExtractionFailedError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
