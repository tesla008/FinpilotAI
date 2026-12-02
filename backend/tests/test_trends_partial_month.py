from datetime import date

from app.analysis.trends import detect_trends
from app.analysis.types import TxnRecord


def _history():
    # Food steady at 10,000 a month for Aug–Nov.
    return [TxnRecord(date=date(2026, m, 10), amount_minor=-10_000, category="Food") for m in (8, 9, 10, 11)]


def test_early_in_a_month_trends_use_the_last_complete_month():
    records = _history() + [TxnRecord(date=date(2026, 12, 1), amount_minor=-500, category="Food")]
    trend = detect_trends(records, as_of=date(2026, 12, 2))[0]
    assert trend.latest_month == "2026-11"
    assert trend.direction == "stable"


def test_later_in_a_month_the_average_is_scaled_to_the_days_passed():
    # 5,500 by Dec 16 is on pace with 10,000 a month — not "falling 45%".
    records = _history() + [TxnRecord(date=date(2026, 12, 15), amount_minor=-5_500, category="Food")]
    trend = detect_trends(records, as_of=date(2026, 12, 16))[0]
    assert trend.latest_month == "2026-12"
    assert trend.direction == "stable"


def test_complete_months_are_compared_as_before():
    records = _history()
    trend = detect_trends(records, as_of=date(2027, 1, 20))[0]
    assert trend.latest_month == "2026-11"
    assert trend.pct_change == 0.0


def test_month_in_progress_is_never_flagged_as_an_anomaly():
    from app.analysis.anomalies import detect_category_month_anomalies

    records = _history() + [TxnRecord(date=date(2026, 12, 1), amount_minor=-50, category="Food")]
    flagged = detect_category_month_anomalies(records, as_of=date(2026, 12, 2))
    assert all(a.month != "2026-12" for a in flagged)
