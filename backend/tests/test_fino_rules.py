"""The rule-based Fino engine: answers from the user's own numbers and from
the built-in finance explanations, with no language model involved."""
from app.ai.fino_rules import reply

CONTEXT = {
    "latest_month": "2026-11",
    "latest_month_category_spend": {"Shopping": 22559.0, "Rent": 15163.0, "Food": 6409.0},
    "trends": [
        {"category": "Food", "latest_spend": 6409.0, "rolling_3mo_avg": 14425.65, "pct_change": -55.6, "direction": "falling"},
        {"category": "Shopping", "latest_spend": 22559.0, "rolling_3mo_avg": 15000.0, "pct_change": 50.4, "direction": "rising"},
    ],
    "transaction_anomalies": [{"date": "2026-09-14", "category": "Shopping", "amount": -52000.0, "z_score": 9.15}],
    "category_month_anomalies": [],
    "savings_rate_by_month": [
        {"month": "2026-10", "income": 68000.0, "spend": 50000.0, "net": 18000.0, "savings_rate_pct": 26.5},
        {"month": "2026-11", "income": 70000.0, "spend": 44131.0, "net": 25869.0, "savings_rate_pct": 37.0},
    ],
    "budget_adherence": [],
    "next_month_forecast": {"predicted_total": 108360.53, "low": 76981.97, "high": 138712.64, "is_low_confidence": False},
    "active_goals": [],
}

EMPTY = {"latest_month_category_spend": {}, "savings_rate_by_month": [], "trends": [], "active_goals": []}


def test_greeting_lists_what_fino_can_do():
    assert "I'm Fino" in reply("hello", CONTEXT)


def test_spending_this_month_uses_real_totals_with_indian_grouping():
    answer = reply("How much have I spent this month?", CONTEXT)
    assert "₹44,131" in answer
    assert "November 2026" in answer


def test_biggest_category():
    answer = reply("What's my biggest expense?", CONTEXT)
    assert "Shopping" in answer and "₹22,559" in answer


def test_named_category_question():
    answer = reply("how much did I spend on food", CONTEXT)
    assert "Food" in answer and "₹6,409" in answer


def test_savings_rate():
    assert "37%" in reply("what is my savings rate?", CONTEXT)


def test_forecast():
    answer = reply("what will I spend next month", CONTEXT)
    assert "₹1,08,361" in answer


def test_unusual_transactions():
    assert "₹52,000" in reply("any unusual transactions?", CONTEXT)


def test_trends_name_rising_and_falling_categories():
    answer = reply("which categories are rising?", CONTEXT)
    assert "Shopping" in answer and "Food" in answer


def test_no_budgets_suggests_50_30_20_from_income():
    answer = reply("am I over budget?", CONTEXT)
    assert "Budgets" in answer and "₹35,000" in answer


def test_emergency_fund_is_sized_from_spending():
    answer = reply("how big should my emergency fund be?", CONTEXT)
    assert "3 to 6 months" in answer and "₹" in answer


def test_definitions_answer_general_questions_with_a_disclaimer():
    answer = reply("What is a SIP?", CONTEXT)
    assert "Systematic Investment Plan" in answer
    assert "not investment advice" in answer
    assert "Credit score" in reply("explain credit score", CONTEXT) or "CIBIL" in reply("explain credit score", CONTEXT)


def test_meaning_is_not_mistaken_for_me():
    assert "inflation" in reply("meaning of inflation", CONTEXT).lower()


def test_app_how_to():
    assert "Import" in reply("how do I upload a bank statement?", CONTEXT)


def test_no_data_points_to_import():
    assert "Import" in reply("how much have I spent?", EMPTY)


def test_unknown_question_offers_what_it_can_do():
    answer = reply("what's the weather like", CONTEXT)
    assert "I can help with" in answer


def test_never_crashes_on_odd_input():
    for message in ["", "   ", "?", "🙂", "a" * 2000, "my my my", "₹₹₹"]:
        assert isinstance(reply(message, EMPTY), str)


def test_spend_less_gives_personal_tips_not_a_total():
    answer = reply("how do I reduce my spending", CONTEXT)
    assert "Shopping" in answer and "What-if" in answer


def test_fd_vs_mutual_fund_compares_both():
    answer = reply("what is the difference between FD and mutual fund", CONTEXT)
    assert "FD vs mutual fund" in answer


def test_spending_total_does_not_claim_a_percentage_against_a_partial_month():
    answer = reply("how much have I spent this month", CONTEXT)
    assert "%" not in answer and "October 2026 came to ₹50,000" in answer


def test_trend_answers_name_the_month_they_describe():
    ctx = dict(CONTEXT, latest_month="2026-12",
               trends=[{"category": "Shopping", "month": "2026-11", "latest_spend": 28004.0,
                        "rolling_3mo_avg": 10850.0, "pct_change": 158.0, "direction": "rising"}])
    answer = reply("which categories are rising?", ctx)
    assert "November 2026" in answer and "Shopping" in answer
    assert "this month" not in answer
