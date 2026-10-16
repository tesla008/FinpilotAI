import csv
import io

from app.models.transaction import Transaction


_FORMULA_TRIGGERS = ("=", "+", "-", "@", "\t", "\r")


def _safe_cell(text: str) -> str:
    """A text cell that starts with = + - @ is executed as a formula when the
    export is opened in Excel/Sheets (CSV injection). Prefixing a single quote
    makes spreadsheets treat it as plain text; the stored data is untouched."""
    return f"'{text}" if text.startswith(_FORMULA_TRIGGERS) else text


def transactions_to_csv(transactions: list[Transaction]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["date", "description", "amount", "category", "source"])
    for t in transactions:
        writer.writerow(
            [
                t.date.isoformat(),
                _safe_cell(t.description),
                f"{t.amount_minor / 100:.2f}",
                _safe_cell(t.category.name) if t.category else "",
                t.source,
            ]
        )
    return buffer.getvalue()
