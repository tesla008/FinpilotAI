import calendar
from dataclasses import dataclass
from datetime import date

from app.analysis.monthly import monthly_category_breakdown
from app.analysis.types import TxnRecord

RISING_THRESHOLD_PCT = 15.0
FALLING_THRESHOLD_PCT = -15.0
# Before this day of the month, the current month is too short to compare
# with whole months, so trends are judged on the last complete month instead.
MIN_DAYS_FOR_CURRENT_MONTH = 15


@dataclass(frozen=True)
class CategoryTrend:
    category: str
    latest_month: str
    latest_spend_minor: int
    rolling_avg_minor: float  # average of the up-to-3 months before latest_month
    pct_change: float | None  # None if there's no prior average to compare against
    direction: str  # "rising" | "falling" | "stable"


def detect_trends(records: list[TxnRecord], as_of: date | None = None) -> list[CategoryTrend]:
    """For the most recent month present in the data, compares each category's
    spend against its trailing 3-month rolling average (excluding that month).

    If that month is the one still in progress, a few days of it can't fairly
    be compared with whole months (everything looks like it fell 90%): in the
    first half of the month the last complete month is used instead, and
    later on the average is scaled to the share of the month that has passed."""
    as_of = as_of or date.today()
    by_month = monthly_category_breakdown(records)
    months = sorted(by_month.keys())
    if not months:
        return []

    current_key = f"{as_of.year:04d}-{as_of.month:02d}"
    month_share = 1.0
    if months[-1] == current_key and len(months) > 1:
        days_in_month = calendar.monthrange(as_of.year, as_of.month)[1]
        if as_of.day < MIN_DAYS_FOR_CURRENT_MONTH:
            months = months[:-1]
        elif as_of.day < days_in_month:
            month_share = as_of.day / days_in_month

    latest_month = months[-1]
    prior_months = months[-4:-1] if len(months) > 1 else []

    categories = set(by_month[latest_month].keys())
    for m in prior_months:
        categories |= set(by_month[m].keys())

    trends: list[CategoryTrend] = []
    for category in sorted(categories):
        latest_spend = by_month[latest_month].get(category, 0)
        prior_values = [by_month[m].get(category, 0) for m in prior_months]

        if not prior_values:
            trends.append(CategoryTrend(category, latest_month, latest_spend, 0.0, None, "stable"))
            continue

        rolling_avg = sum(prior_values) / len(prior_values) * month_share
        if rolling_avg == 0:
            pct_change = None if latest_spend == 0 else float("inf")
        else:
            pct_change = (latest_spend - rolling_avg) / rolling_avg * 100

        if pct_change is None:
            direction = "stable"
        elif pct_change == float("inf") or pct_change >= RISING_THRESHOLD_PCT:
            direction = "rising"
        elif pct_change <= FALLING_THRESHOLD_PCT:
            direction = "falling"
        else:
            direction = "stable"

        trends.append(CategoryTrend(category, latest_month, latest_spend, rolling_avg, pct_change, direction))

    return trends
