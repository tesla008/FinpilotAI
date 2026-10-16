import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, StrictInt, ValidationInfo, field_validator, model_validator

from app.core.validation import (
    MoneyError,
    check_amount_minor,
    check_txn_date,
    clean_description,
    parse_money_to_minor,
)

# A field literally named `date` on these models shadows the bare name `date`
# inside Pydantic's forward-ref resolution namespace, breaking sibling fields'
# `date | None` annotations — importing the module and spelling `dt.date`
# sidesteps the collision entirely.


class TransactionResponse(BaseModel):
    id: str
    date: dt.date
    description: str
    amount_minor: int
    category_id: str | None
    category_name: str | None = None
    category_confirmed: bool
    source: str

    model_config = {"from_attributes": True}


def _amount_minor_checked(v: int | None) -> int | None:
    if v is None:
        return None
    try:
        return check_amount_minor(v)
    except MoneyError as exc:
        raise ValueError(str(exc)) from exc


class TransactionCreate(BaseModel):
    """Signed like the rest of the API: negative = money out, positive = money
    in. Send the amount as EITHER `amount` (rupees; a number or text such as
    "-1,200.50") OR `amount_minor` (paise). `amount` is parsed with Decimal."""

    date: dt.date
    description: str
    amount_minor: StrictInt | None = None
    amount: Decimal | None = Field(default=None, validate_default=True)
    category_id: str | None = None
    # Set by the client after the user confirms a flagged near-identical
    # transaction really is a second one.
    allow_duplicate: bool = False

    @field_validator("date")
    @classmethod
    def date_in_range(cls, v: dt.date) -> dt.date:
        return check_txn_date(v)

    @field_validator("description")
    @classmethod
    def description_clean(cls, v: str) -> str:
        return clean_description(v)

    @field_validator("amount_minor")
    @classmethod
    def amount_minor_valid(cls, v: int | None) -> int | None:
        return _amount_minor_checked(v)

    @field_validator("amount", mode="before")
    @classmethod
    def amount_parsed(cls, v: object, info: ValidationInfo) -> Decimal | None:
        if v is None:
            # Only an error when amount_minor wasn't supplied either (and didn't
            # itself fail validation — that error is already reported).
            if "amount_minor" in info.data and info.data["amount_minor"] is None:
                raise ValueError("Enter an amount.")
            return None
        try:
            return Decimal(parse_money_to_minor(v)) / 100
        except MoneyError as exc:
            raise ValueError(str(exc)) from exc

    @model_validator(mode="after")
    def only_one_amount(self) -> "TransactionCreate":
        if self.amount is not None and self.amount_minor is not None:
            if int(self.amount * 100) != self.amount_minor:
                raise ValueError("Send either amount or amount_minor, not two different amounts.")
        return self

    def minor(self) -> int:
        """The validated signed amount in paise."""
        if self.amount_minor is not None:
            return self.amount_minor
        assert self.amount is not None
        return int(self.amount * 100)


class TransactionUpdate(BaseModel):
    date: dt.date | None = None
    description: str | None = None
    amount_minor: StrictInt | None = None
    category_id: str | None = None

    @field_validator("date")
    @classmethod
    def date_in_range(cls, v: dt.date | None) -> dt.date | None:
        return None if v is None else check_txn_date(v)

    @field_validator("description")
    @classmethod
    def description_clean(cls, v: str | None) -> str | None:
        return None if v is None else clean_description(v)

    @field_validator("amount_minor")
    @classmethod
    def amount_minor_valid(cls, v: int | None) -> int | None:
        return _amount_minor_checked(v)


class TransactionFilter(BaseModel):
    date_from: dt.date | None = None
    date_to: dt.date | None = None
    category_id: str | None = None
    amount_min_minor: int | None = None
    amount_max_minor: int | None = None
    search: str | None = None


# --- CSV upload ---


class ColumnMappingSchema(BaseModel):
    date: str | None = None
    description: str | None = None
    amount: str | None = None
    debit: str | None = None
    credit: str | None = None


class CategoryGuess(BaseModel):
    category: str | None
    # Only set when the ML classifier produced a real probability — a
    # keyword-rule match has no numeric confidence to show, so this stays
    # null rather than a made-up number.
    confidence: float | None = None


class UploadPreviewResponse(BaseModel):
    columns: list[str]
    suggested_mapping: ColumnMappingSchema
    sample_rows: list[dict]
    category_guesses: list[CategoryGuess]
    total_rows: int
    upload_token: str


class UploadCommitRequest(BaseModel):
    upload_token: str
    mapping: ColumnMappingSchema
    # Keyed by the row's original CSV position (0-based), only for rows the
    # user edited the category pill on in the preview table.
    category_overrides: dict[int, str] = Field(default_factory=dict)


class UploadCommitResponse(BaseModel):
    inserted: int
    duplicates_skipped: int
    unparseable_skipped: int


# --- Shared review-and-confirm step (CSV and screenshot both land here) ---

MAX_BULK_ROWS = 5000


class UploadReviewRequest(BaseModel):
    upload_token: str
    mapping: ColumnMappingSchema


class ReviewRowOut(BaseModel):
    row_id: int
    date: dt.date
    description: str
    amount_minor: StrictInt
    category: str | None = None
    confidence: float | None = None
    # "existing" = already in the account; "in_file" = repeats an earlier
    # row of this same upload. Flagged, never silently dropped.
    duplicate: Literal["existing", "in_file"] | None = None


class UploadReviewResponse(BaseModel):
    rows: list[ReviewRowOut]
    unparseable_skipped: int


class BulkRow(BaseModel):
    date: dt.date
    description: str
    amount_minor: int
    category: str | None = None
    # True only when the user changed the category in the review table; an
    # untouched suggestion is saved as a guess, not a confirmed label, so it
    # doesn't feed the classifier's training set.
    category_edited: bool = False
    # True when the user ticked a flagged duplicate to import it anyway.
    allow_duplicate: bool = False

    @field_validator("date")
    @classmethod
    def date_in_range(cls, v: dt.date) -> dt.date:
        return check_txn_date(v)

    @field_validator("description")
    @classmethod
    def description_clean(cls, v: str) -> str:
        return clean_description(v)

    @field_validator("amount_minor")
    @classmethod
    def amount_valid(cls, v: int) -> int:
        checked = _amount_minor_checked(v)
        assert checked is not None
        return checked


class BulkCommitRequest(BaseModel):
    source: Literal["csv", "screenshot"]
    rows: list[BulkRow] = Field(min_length=1, max_length=MAX_BULK_ROWS)


class BulkCommitResponse(BaseModel):
    inserted: int
    duplicates_skipped: int
