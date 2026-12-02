"""'Try demo' seeds a year of history ending today — it must work whatever
today is, including the first days of a month (it crashed on the 1st)."""
from datetime import date, timedelta

import pytest

from app.demo.seed import seed_demo_dataset
from app.models.transaction import Transaction
from app.models.user import User


@pytest.mark.parametrize("today", [date(2026, 12, 1) + timedelta(days=d) for d in range(31)] + [date(2028, 2, 29), date(2027, 1, 1)])
def test_demo_seeding_works_on_every_day_of_the_month(db_session, today):
    user = User(google_sub=f"seed-{today.isoformat()}", email=f"seed-{today.isoformat()}@example.com", name="Seed", is_demo=True)
    db_session.add(user)
    db_session.commit()

    seed_demo_dataset(db_session, user.id, today=today)

    dates = [t.date for t in db_session.query(Transaction).filter(Transaction.user_id == user.id)]
    assert dates, "demo account should have transactions"
    assert max(dates) <= today


def test_current_month_is_seeded_in_proportion_to_how_much_has_passed(db_session):
    from app.analysis.dashboard import spend_to_date_comparison
    from app.analysis.types import TxnRecord

    user = User(google_sub="seed-proportion", email="seed-proportion@example.com", name="Seed", is_demo=True)
    db_session.add(user)
    db_session.commit()
    today = date(2026, 12, 2)
    seed_demo_dataset(db_session, user.id, today=today)

    txns = db_session.query(Transaction).filter(Transaction.user_id == user.id).all()
    this_month = [t for t in txns if (t.date.year, t.date.month) == (2026, 12) and t.amount_minor < 0]
    last_month = [t for t in txns if (t.date.year, t.date.month) == (2026, 11) and t.amount_minor < 0]
    # Two days into the month: rent plus a handful of purchases, not a full month's worth.
    assert len(this_month) < len(last_month) / 3

    records = [TxnRecord(date=t.date, amount_minor=t.amount_minor, category="x") for t in txns]
    spent = spend_to_date_comparison(records, as_of=today).spend_to_date_minor
    last_month_total = -sum(t.amount_minor for t in last_month)
    assert spent < last_month_total * 0.6
