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
