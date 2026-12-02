"""Fino without a language model: a rule-based finance chat.

Used whenever no AI provider is available (no API key configured, or the
provider fails), so Fino still answers instead of apologising. It works from
the same context dict the AI version receives (`build_fino_context`), so the
numbers it quotes always match the dashboard, plus a small built-in library
of plain-language finance explanations and the app's own screen list.

It deliberately stays educational: it explains concepts and the user's own
numbers, and never recommends a specific fund, stock, or product.
"""

from __future__ import annotations

import re
from datetime import date
from collections.abc import Callable

# --------------------------------------------------------------------------
# Formatting helpers
# --------------------------------------------------------------------------


def _inr(amount: float | None) -> str:
    """₹ with Indian digit grouping (1,23,456), no paise."""
    if amount is None:
        return "—"
    sign = "-" if amount < 0 else ""
    n = str(int(round(abs(amount))))
    if len(n) > 3:
        head, tail = n[:-3], n[-3:]
        head = re.sub(r"(\d)(?=(\d{2})+$)", r"\1,", head)
        n = f"{head},{tail}"
    return f"{sign}₹{n}"


def _month_label(month: str | None) -> str:
    """'2026-11' -> 'November 2026'."""
    if not month:
        return "this month"
    names = [
        "January", "February", "March", "April", "May", "June",
        "July", "August", "September", "October", "November", "December",
    ]
    try:
        year, mon = month.split("-")
        return f"{names[int(mon) - 1]} {year}"
    except (ValueError, IndexError):
        return month


def _has_any(text: str, words: tuple[str, ...]) -> bool:
    return any(re.search(rf"\b{re.escape(w)}", text) for w in words)


# --------------------------------------------------------------------------
# Answers from the user's own data
# --------------------------------------------------------------------------


def _spend_by_category(ctx: dict) -> dict[str, float]:
    return {k: v for k, v in (ctx.get("latest_month_category_spend") or {}).items() if v}


def _savings_rows(ctx: dict) -> list[dict]:
    return ctx.get("savings_rate_by_month") or []


def _income_rows(ctx: dict) -> list[dict]:
    """Months with income, for savings-rate answers. Early in a month the
    current one is left out: salary has arrived but most spending hasn't, so
    its savings rate (often 70%+) says nothing yet."""
    rows = [r for r in _savings_rows(ctx) if r.get("income")]
    today = date.today()
    if len(rows) > 1 and rows[-1].get("month") == f"{today.year:04d}-{today.month:02d}" and today.day < 15:
        rows = rows[:-1]
    return rows


def _no_data(ctx: dict) -> str | None:
    if not _spend_by_category(ctx) and not _savings_rows(ctx):
        return (
            "I don't see any transactions yet, so I can't talk about your numbers. "
            "Add some from the **Import** page (a bank CSV or a payment screenshot) and ask me again."
        )
    return None


def answer_spending(ctx: dict, _: str) -> str:
    if (msg := _no_data(ctx)) is not None:
        return msg
    spend = _spend_by_category(ctx)
    total = sum(spend.values())
    month = _month_label(ctx.get("latest_month"))
    parts = [f"You've spent **{_inr(total)}** in {month} so far."]

    rows = _savings_rows(ctx)
    if len(rows) >= 2 and rows[-2].get("spend"):
        # The latest month may not be over yet, so give last month's full
        # total for reference rather than a misleading percentage change.
        parts.append(f"For reference, {_month_label(rows[-2].get('month'))} came to {_inr(rows[-2]['spend'])} in total.")
    if spend:
        top = sorted(spend.items(), key=lambda kv: kv[1], reverse=True)[:3]
        parts.append("Biggest categories: " + ", ".join(f"{c} {_inr(v)}" for c, v in top) + ".")
    return " ".join(parts)


def answer_top_category(ctx: dict, _: str) -> str:
    if (msg := _no_data(ctx)) is not None:
        return msg
    spend = _spend_by_category(ctx)
    if not spend:
        return "There's no spending recorded for the latest month yet."
    total = sum(spend.values())
    ranked = sorted(spend.items(), key=lambda kv: kv[1], reverse=True)
    cat, amount = ranked[0]
    share = amount / total * 100 if total else 0
    lines = [f"Your biggest expense in {_month_label(ctx.get('latest_month'))} is **{cat}** at {_inr(amount)} ({share:.0f}% of spending)."]
    if len(ranked) > 1:
        lines.append("Next: " + ", ".join(f"{c} {_inr(v)}" for c, v in ranked[1:4]) + ".")
    return " ".join(lines)


def answer_category(ctx: dict, text: str) -> str | None:
    """A question naming one of the user's categories, e.g. 'how much on food'."""
    spend = _spend_by_category(ctx)
    trends = {t.get("category", "").lower(): t for t in ctx.get("trends") or []}
    known = set(spend) | {t.get("category", "") for t in ctx.get("trends") or []}
    for cat in sorted(known, key=len, reverse=True):
        if cat and re.search(rf"\b{re.escape(cat.lower())}\b", text):
            amount = spend.get(cat, 0.0)
            line = f"You've spent {_inr(amount)} on **{cat}** in {_month_label(ctx.get('latest_month'))}."
            t = trends.get(cat.lower())
            if t and t.get("rolling_3mo_avg") and t.get("pct_change") is not None:
                word = "up" if t["pct_change"] > 0 else "down"
                trend_month = t.get("month") or ctx.get("latest_month")
                if trend_month == ctx.get("latest_month"):
                    line += f" That's {word} {abs(t['pct_change']):.0f}% on your 3-month average of {_inr(t['rolling_3mo_avg'])}."
                else:
                    line += (
                        f" In {_month_label(trend_month)} it was {_inr(t['latest_spend'])}, {word} "
                        f"{abs(t['pct_change']):.0f}% on the 3-month average of {_inr(t['rolling_3mo_avg'])}."
                    )
            return line
    return None


def answer_trends(ctx: dict, _: str) -> str:
    if (msg := _no_data(ctx)) is not None:
        return msg
    trends = [t for t in ctx.get("trends") or [] if t.get("pct_change") is not None]
    rising = sorted((t for t in trends if t["pct_change"] > 10), key=lambda t: t["pct_change"], reverse=True)
    falling = sorted((t for t in trends if t["pct_change"] < -10), key=lambda t: t["pct_change"])
    month = next((t.get("month") for t in trends if t.get("month")), None)
    parts = [f"In {_month_label(month)}:"] if month else []
    if rising:
        parts.append(
            "rising compared with your 3-month average — "
            + ", ".join(f"{t['category']} (+{t['pct_change']:.0f}%)" for t in rising[:3])
            + "."
        )
    if falling and not rising:
        parts.append("no category is rising compared with your 3-month average.")
    if falling:
        parts.append(
            "Falling: " + ", ".join(f"{t['category']} ({t['pct_change']:.0f}%)" for t in falling[:3]) + "."
        )
    if not parts:
        return "Your spending is fairly steady — no category has moved more than 10% from its 3-month average."
    return " ".join(parts)


def answer_savings(ctx: dict, _: str) -> str:
    rows = _income_rows(ctx)
    if not rows:
        return (
            "I can't work out a savings rate yet because I don't see any income transactions. "
            "Once your salary or other income is imported, ask me again. "
            "As a rule of thumb, many people aim to save at least 20% of what they earn."
        )
    latest = rows[-1]
    recent = rows[-3:]
    avg = sum(r.get("savings_rate_pct") or 0 for r in recent) / len(recent)
    rate = latest.get("savings_rate_pct") or 0
    line = (
        f"In {_month_label(latest.get('month'))} you earned {_inr(latest.get('income'))}, spent {_inr(latest.get('spend'))} "
        f"and kept {_inr(latest.get('net'))} — a savings rate of **{rate:.0f}%**. "
        f"Your average over the last {len(recent)} months is {avg:.0f}%."
    )
    if rate >= 20:
        line += " That's at or above the common 20% benchmark — nicely done."
    elif rate > 0:
        line += " A common target is 20%; trimming your biggest flexible category is usually the quickest lever."
    else:
        line += " You spent more than you earned that month, so it's worth checking what drove it."
    return line


def answer_income(ctx: dict, _: str) -> str:
    rows = [r for r in _savings_rows(ctx) if r.get("income")]
    if not rows:
        return "I don't see any income recorded yet. Import your salary credits and I can track it for you."
    latest = rows[-1]
    return f"Your income in {_month_label(latest.get('month'))} was **{_inr(latest.get('income'))}**."


def answer_forecast(ctx: dict, _: str) -> str:
    f = ctx.get("next_month_forecast") or {}
    if not f.get("predicted_total"):
        return "I need a few months of history before I can forecast. Import more transactions and check the **Forecast** page."
    line = (
        f"Next month you're on track to spend about **{_inr(f['predicted_total'])}**, "
        f"most likely between {_inr(f.get('low'))} and {_inr(f.get('high'))}."
    )
    if f.get("is_low_confidence"):
        line += " This one is low-confidence because there isn't much history yet."
    return line + " The **Forecast** page shows the full chart."


def answer_budget(ctx: dict, _: str) -> str:
    budgets = ctx.get("budget_adherence") or []
    if not budgets:
        rows = [r for r in _savings_rows(ctx) if r.get("income")]
        tip = ""
        if rows:
            income = rows[-1]["income"]
            tip = (
                f" With an income of about {_inr(income)}, the 50/30/20 rule would suggest roughly "
                f"{_inr(income * 0.5)} for needs, {_inr(income * 0.3)} for wants and {_inr(income * 0.2)} for savings."
            )
        return "You haven't set any budgets yet — you can add a monthly limit per category on the **Budgets** page." + tip
    over = [b for b in budgets if b.get("is_over")]
    lines = []
    if over:
        lines.append("Over budget: " + ", ".join(f"{b['category']} ({_inr(b['spent'])} of {_inr(b['limit'])})" for b in over) + ".")
    close = [b for b in budgets if not b.get("is_over") and (b.get("pct_used") or 0) >= 80]
    if close:
        lines.append("Close to the limit: " + ", ".join(f"{b['category']} ({b['pct_used']:.0f}% used)" for b in close) + ".")
    if not lines:
        lines.append("You're within budget in every category so far this month.")
    return " ".join(lines)


def answer_anomalies(ctx: dict, _: str) -> str:
    txns = sorted(ctx.get("transaction_anomalies") or [], key=lambda a: a.get("z_score") or 0, reverse=True)
    if not txns:
        return "Nothing looks unusual — I haven't flagged any out-of-pattern transactions."
    items = [f"{_inr(abs(a.get('amount') or 0))} on {a.get('category')} ({a.get('date')})" for a in txns[:3]]
    return (
        "These transactions stood out as much larger than your usual pattern: "
        + "; ".join(items)
        + ". If any of them aren't yours, contact your bank straight away."
    )


def answer_goals(ctx: dict, _: str) -> str:
    goals = ctx.get("active_goals") or []
    if not goals:
        return "You don't have any savings goals yet. Add one on the **Goals** page with a target amount and date, and I'll track it."
    parts = [
        f"**{g['name']}**: {_inr(g.get('saved_amount'))} of {_inr(g.get('target_amount'))} "
        f"({g.get('progress_pct') or 0:.0f}%), due {g.get('target_date')}"
        for g in goals[:4]
    ]
    return "Your goals — " + "; ".join(parts) + "."


def answer_overview(ctx: dict, text: str) -> str:
    """'How am I doing?' — spending, savings rate and the one thing worth noticing."""
    if (msg := _no_data(ctx)) is not None:
        return msg
    parts = [answer_spending(ctx, text)]
    rows = _income_rows(ctx)
    if rows:
        parts.append(f"Your savings rate for {_month_label(rows[-1].get('month'))} is {rows[-1].get('savings_rate_pct') or 0:.0f}%.")
    if (focus := _top_priority(ctx)) is not None:
        parts.append(f"Worth a look: {focus}")
    return " ".join(parts)


def _top_priority(ctx: dict) -> str | None:
    over = [b for b in ctx.get("budget_adherence") or [] if b.get("is_over")]
    if over:
        b = over[0]
        return f"you're over your {b['category']} budget ({_inr(b['spent'])} of {_inr(b['limit'])})."
    rows = _income_rows(ctx)
    if rows and (rows[-1].get("savings_rate_pct") or 0) < 10:
        return f"your savings rate is only {rows[-1].get('savings_rate_pct') or 0:.0f}% — the usual target is 20%."
    rising = sorted(
        (t for t in ctx.get("trends") or [] if (t.get("pct_change") or 0) > 25 and t.get("latest_spend")),
        key=lambda t: t["pct_change"], reverse=True,
    )
    if rising:
        t = rising[0]
        return (
            f"{t['category']} is up {t['pct_change']:.0f}% on your 3-month average "
            f"({_inr(t['latest_spend'])} in {_month_label(t.get('month') or ctx.get('latest_month'))})."
        )
    return None


def answer_focus(ctx: dict, _: str) -> str:
    if (msg := _no_data(ctx)) is not None:
        return msg
    items = []
    if (focus := _top_priority(ctx)) is not None:
        items.append(focus[0].upper() + focus[1:])
    if not ctx.get("budget_adherence"):
        items.append("Set monthly limits for your biggest categories on the **Budgets** page so you get an early warning.")
    if not ctx.get("active_goals"):
        items.append("Create a savings goal on the **Goals** page — an emergency fund is a good first one.")
    if not items:
        items.append("You're in good shape — keep your savings rate steady and review your budgets monthly.")
    return "Here's what I'd focus on:\n" + "\n".join(f"- {i}" for i in items[:3])


def answer_low_confidence(ctx: dict, _: str) -> str:
    f = ctx.get("next_month_forecast") or {}
    base = (
        "A forecast is marked **low-confidence** when there isn't enough history (roughly under 3–4 months) or when "
        "spending jumps around a lot, so the likely range is wide. It gets sharper as you import more months of transactions."
    )
    if f.get("predicted_total"):
        status = "is" if f.get("is_low_confidence") else "isn't"
        base += f" Your current forecast {status} flagged as low-confidence: about {_inr(f['predicted_total'])}, range {_inr(f.get('low'))}–{_inr(f.get('high'))}."
    return base


_FIXED_CATEGORIES = {"rent", "emi", "loan", "utilities", "insurance", "education", "health", "income", "salary", "investment"}


def answer_spend_less(ctx: dict, _: str) -> str:
    spend = _spend_by_category(ctx)
    flexible = sorted(
        ((c, v) for c, v in spend.items() if c.lower() not in _FIXED_CATEGORIES), key=lambda kv: kv[1], reverse=True
    )
    lines = []
    if flexible:
        cat, amount = flexible[0]
        lines.append(
            f"Your biggest flexible expense is **{cat}** at {_inr(amount)} this month — cutting it by 20% would save "
            f"about {_inr(amount * 0.2)} a month, or {_inr(amount * 0.2 * 12)} a year."
        )
    lines.append(
        "A few habits that work: set a monthly limit for that category on the **Budgets** page, move your savings out "
        "on payday before you spend, cancel subscriptions you don't use, and wait 48 hours before non-essential "
        "purchases. The **What-if** page shows the effect of any cut on your savings."
    )
    return " ".join(lines)


def answer_emergency_fund(ctx: dict, _: str) -> str:
    rows = [r for r in _savings_rows(ctx) if r.get("spend")]
    base = (
        "An emergency fund is money set aside for surprises — a job loss, a medical bill, an urgent repair. "
        "The usual guideline is **3 to 6 months of essential expenses**, kept somewhere safe and easy to withdraw, "
        "like a savings account or a liquid fund, not in stocks."
    )
    if rows:
        recent = rows[-3:]
        avg = sum(r["spend"] for r in recent) / len(recent)
        base += f" Based on your average monthly spending of {_inr(avg)}, that's about {_inr(avg * 3)} to {_inr(avg * 6)}."
    return base


def answer_50_30_20(ctx: dict, _: str) -> str:
    base = (
        "The **50/30/20 rule** splits take-home income into 50% for needs (rent, groceries, bills, EMIs), "
        "30% for wants (eating out, shopping, entertainment) and 20% for savings and investments."
    )
    rows = [r for r in _savings_rows(ctx) if r.get("income")]
    if rows:
        income = rows[-1]["income"]
        base += (
            f" On your income of {_inr(income)}, that's about {_inr(income * 0.5)} / "
            f"{_inr(income * 0.3)} / {_inr(income * 0.2)}."
        )
    return base


# --------------------------------------------------------------------------
# General finance knowledge (educational, product-neutral)
# --------------------------------------------------------------------------

_KNOWLEDGE: list[tuple[tuple[str, ...], str]] = [
    (("sip", "systematic investment"),
     "A **SIP (Systematic Investment Plan)** invests a fixed amount in a mutual fund every month. Because you buy more "
     "units when prices are low and fewer when they're high, it smooths out market ups and downs (rupee-cost "
     "averaging) and builds a saving habit. SIPs suit long-term goals; you can usually start with as little as ₹500 a month."),
    (("index fund", "nifty", "sensex"),
     "An **index fund** simply copies a market index such as the Nifty 50 or Sensex, so you own a slice of the largest "
     "companies at once. They're low-cost and don't depend on a fund manager picking winners, which is why they're a "
     "common starting point for long-term investors."),
    (("mutual fund", "mf", "nav", "elss", "debt fund", "equity fund"),
     "A **mutual fund** pools money from many investors and a professional invests it — equity funds in shares, "
     "debt funds in bonds and deposits, hybrid funds in both. You buy units at the day's NAV (price per unit). Equity "
     "funds can grow more over 5+ years but swing in value; debt funds are steadier with lower returns. Always check the "
     "expense ratio, and remember mutual funds are subject to market risk. The **Mutual funds** page has more."),
    (("compound", "compounding"),
     "**Compounding** means your returns start earning returns of their own. ₹10,000 growing at 10% a year becomes about "
     "₹26,000 in 10 years and about ₹67,000 in 20 — the second decade adds far more than the first. Starting early "
     "matters more than starting big."),
    (("inflation",),
     "**Inflation** is the rise in prices over time, which quietly shrinks what your money can buy. At 6% inflation, "
     "₹1 lakh today buys only about ₹56,000 worth of goods in 10 years. That's why long-term savings need to earn more "
     "than inflation, not just sit in a low-interest account."),
    (("credit score", "cibil", "credit rating"),
     "Your **credit score** (CIBIL score in India, 300–900) shows lenders how reliably you repay. Above 750 is generally "
     "considered good. To build it: pay every EMI and card bill on time, keep card usage below about 30% of your limit, "
     "avoid applying for many loans at once, and keep old accounts open."),
    (("credit card",),
     "A **credit card** is useful if you pay the full bill every month — you get an interest-free period and sometimes "
     "rewards. Paying only the minimum is expensive: card interest is often 36–42% a year. If you carry a balance, "
     "clearing it is usually the best 'return' you can get."),
    (("debt", "loan", "emi", "repay", "snowball", "avalanche"),
     "Two popular ways to pay down several debts: the **avalanche** method pays extra on the highest-interest debt first "
     "(saves the most money), and the **snowball** method clears the smallest balance first (quick wins keep you "
     "motivated). Either way, keep paying the minimum on everything else, and try to keep total EMIs under about 40% of income."),
    (("fixed deposit", "fd", "recurring deposit"),
     "A **fixed deposit (FD)** locks money with a bank for a set time at a guaranteed rate — safe and predictable, but "
     "interest is taxed at your slab rate and may barely beat inflation. It suits short-term goals and emergency money. "
     "For goals more than 5 years away, people often combine FDs with equity investments for growth."),
    (("ppf", "epf", "provident fund", "nps", "pension"),
     "**PPF** is a 15-year government savings scheme with tax-free interest; **EPF** is the retirement fund your employer "
     "and you contribute to from salary; **NPS** is a market-linked pension scheme with extra tax benefits. All three are "
     "built for the long term and have withdrawal limits."),
    (("tax", "80c", "80d", "itr", "income tax"),
     "Under the old tax regime, **Section 80C** lets you deduct up to ₹1.5 lakh for things like PPF, EPF, ELSS funds, "
     "life insurance premiums and home-loan principal; **80D** covers health-insurance premiums. The new regime has lower "
     "rates but drops most deductions, so compare both each year. For your specific case, a tax professional is best."),
    (("insurance", "term plan", "health cover"),
     "Two covers matter most: **term life insurance** (pays your family if you die; aim for roughly 10–15× your annual "
     "income if people depend on you) and **health insurance** (protects your savings from hospital bills). Buy insurance "
     "for protection — mixing it with investment usually means low returns."),
    (("stock", "share", "equity", "invest"),
     "Investing basics: keep an emergency fund first, then invest for goals at least 5 years away. **Diversify** across "
     "many companies (a mutual fund or index fund does this for you), invest regularly, and avoid reacting to short-term "
     "swings. Risk and return go together — higher potential returns come with bigger ups and downs. I can explain "
     "concepts, but I don't recommend specific stocks or funds."),
    (("diversif",),
     "**Diversification** means not putting all your eggs in one basket — spreading money across many companies, sectors "
     "and asset types (equity, debt, gold) so one bad investment can't sink everything."),
    (("scam", "fraud", "otp", "phishing", "kyc"),
     "Common money scams: fake KYC-update calls, 'you've won a prize' messages, requests to scan a QR code to *receive* "
     "money, and urgent calls pretending to be the bank or police. Never share an OTP, PIN or CVV with anyone. If you've "
     "been targeted, call **1930** or report at **cybercrime.gov.in**. The **Scam safety** page has more."),
    (("upi",),
     "With **UPI**, you only ever enter your PIN to *send* money — never to receive it. Check the payee name before "
     "paying, and treat any request to 'approve' a collect request from a stranger as a red flag."),
    (("save money", "saving tips", "cut spending", "reduce spending", "spend less"),
     "Practical ways to spend less: set a monthly limit for your two biggest flexible categories, pay yourself first by "
     "moving savings out on payday, review subscriptions you don't use, wait 48 hours before non-essential purchases, "
     "and cook more meals at home. The **What-if** simulator shows how much a cut would save you."),
    (("budget", "budgeting"),
     "A budget is simply a plan for your money: list your income, cover needs first, set limits for wants, and save a "
     "fixed amount up front. The 50/30/20 rule is a simple starting point. You can set per-category limits on the "
     "**Budgets** page and I'll tell you when you're close."),
]

# How-to questions about the app itself, answered from the screen list.
_HOW_TO = [
    (("screenshot doesn", "doesn't scan", "won't scan", "didn't scan", "can't read", "not scanning", "scan fail"),
     "If a screenshot won't scan: use a clear, uncropped PNG or JPG of the payment or statement screen (not a photo of "
     "another screen), make sure the amount and date are visible, and keep it under the size limit. If it still fails, "
     "add the transaction by hand with **Add transaction**, or upload a CSV statement instead."),
    (("recommendation", "advice", "advisor"),
     "Each recommendation on the **Advice** page is built from your own numbers — the evidence under it shows the metric "
     "it's based on (for example a category trend or your savings rate). Ask me about that number, like \"how much on "
     "food?\" or \"what's my savings rate?\", and I'll walk you through it."),
    (("miscategor", "wrong category", "change category", "change the category", "recategor", "fix a category", "edit a transaction", "edit transaction"),
     "Open **Transactions**, find the transaction (search or filter helps), and change its category or edit it there. "
     "FinPilot uses your corrections, so it gets better at categorising similar transactions."),
    (("delete my account", "delete account", "close my account", "remove my account", "delete my data"),
     "Go to your **Profile** (bottom of the sidebar) and choose **Delete account**. It's permanent and removes all your "
     "data, so export anything you want from **Reports** first."),
    (("what can you", "what do you do", "who are you", "how does finpilot", "what is finpilot", "how does this app", "how does this work"),
     "FinPilot reads your transactions (from a CSV statement or payment screenshots), sorts them into categories, "
     "forecasts next month's spending and flags anything unusual. I'm Fino: ask me about your spending, savings rate, "
     "forecast, budgets and goals, or about money topics like SIPs, emergency funds and credit scores."),
    (("import", "upload", "csv", "statement", "screenshot", "add transaction", "add expense"),
     "To add transactions, open **Import**: upload a bank-statement CSV (FinPilot maps the columns for you) or scan a "
     "UPI/bank screenshot. To add one by hand, use **Add transaction** on the dashboard."),
    (("what-if", "what if", "simulat"),
     "The **What-if** page lets you drag sliders to cut or raise spending in each category and instantly see the effect "
     "on your savings rate and how soon you'd reach your goals."),
    (("export", "report", "pdf", "download"),
     "The **Reports** page has a monthly summary, plus CSV export of your transactions and a PDF of the monthly report."),
    (("delete account", "sign out", "log out", "logout", "profile"),
     "Account settings live on your **Profile** page (bottom of the sidebar): retake the onboarding quiz, sign out, or "
     "permanently delete your account and data."),
]

_FD_VS_MF = (
    "**FD vs mutual fund:** an FD gives a guaranteed, fixed return and your capital is safe, but interest is taxed at "
    "your slab rate and often only just beats inflation. A mutual fund has no guaranteed return — equity funds can grow "
    "much more over 5+ years but can also fall in the short term, while debt funds sit in between. Rough rule: FDs for "
    "money you need within 1–3 years or for emergencies; equity mutual funds (often via a SIP) for goals 5+ years away."
)

_GREETING = (
    "Hi! I'm Fino, FinPilot's money assistant. I can answer questions about your own numbers and explain money basics. "
    "Try asking:\n"
    "- How much have I spent this month?\n"
    "- What's my biggest expense?\n"
    "- What's my savings rate?\n"
    "- What will I spend next month?\n"
    "- How big should my emergency fund be?\n"
    "- What is a SIP?"
)

_DONT_KNOW = (
    "I'm not sure about that one. I can help with your spending, biggest categories, savings rate, income, "
    "next month's forecast, budgets, goals and unusual transactions — or explain topics like SIPs, mutual funds, "
    "emergency funds, credit scores, tax saving, inflation and avoiding scams. What would you like to know?"
)

DISCLAIMER = "\n\n_Educational information only, not investment advice._"

# Order matters: the first matching intent answers. Data questions come before
# general-knowledge ones so "my savings" is about the user, not a definition.
_DATA_INTENTS: list[tuple[tuple[str, ...], Callable[[dict, str], str]]] = [
    (("low-confidence", "low confidence", "confidence"), answer_low_confidence),
    (("focus", "priorit", "what should i do", "what should i work on", "improve"), answer_focus),
    (("how am i doing", "how am i", "overview", "summary", "doing this month", "health check"), answer_overview),
    (("reduce", "cut down", "cut back", "cut my", "spend less", "save more", "lower my", "saving tips", "save money"),
     answer_spend_less),
    (("unusual", "anomal", "strange", "suspicious", "weird", "flagged", "odd"), answer_anomalies),
    (("emergency fund", "emergency"), answer_emergency_fund),
    (("50/30/20", "50 30 20", "503020"), answer_50_30_20),
    (("forecast", "predict", "next month", "projected", "will i spend", "going to spend"), answer_forecast),
    (("savings rate", "saving rate", "how much did i save", "how much have i saved", "am i saving", "my savings"),
     answer_savings),
    (("income", "salary", "earn", "earned"), answer_income),
    (("my budget", "over budget", "budgets", "within budget", "budget status", "set a budget", "my limit"), answer_budget),
    (("goal",), answer_goals),
    (("biggest", "largest", "most money", "top categor", "top expense", "where does my money", "where is my money", "spend the most"),
     answer_top_category),
    (("trend", "increas", "rising", "going up", "went up", "decreas", "falling", "compared", "changed"), answer_trends),
    (("spent", "spend", "spending", "expenses", "this month", "how much"), answer_spending),
]

_EDUCATIONAL_HINTS = ("what is", "what's a", "what are", "explain", "how does", "how do", "meaning", "define", "tell me about", "should i")


def reply(message: str, context: dict) -> str:
    """Answer one user message from the user's data context and built-in knowledge."""
    text = " ".join(message.lower().split())
    if not text:
        return _GREETING

    if re.fullmatch(r"(hi|hello|hey|hii+|namaste|yo|good (morning|afternoon|evening)|help|start)[!. ]*", text):
        return _GREETING
    if re.fullmatch(r"(thanks|thank you|thx|ok|okay|cool|great|nice)[!. ]*", text):
        return "Happy to help! Ask me anything else about your money."

    if _has_any(text, ("fd", "fixed deposit")) and _has_any(text, ("mutual fund", "mf", "sip")):
        return _FD_VS_MF + DISCLAIMER

    # "What is a SIP" should be a definition even though it doesn't mention the user's data.
    asks_definition = any(h in text for h in _EDUCATIONAL_HINTS)
    mentions_self = re.search(r"\b(my|me|mine|i|i'm|i've|am i)\b", text) is not None

    if asks_definition and not mentions_self:
        for keywords, answer in _KNOWLEDGE:
            if _has_any(text, keywords):
                return answer + DISCLAIMER

    for keywords, handler in _DATA_INTENTS:
        if _has_any(text, keywords):
            # "how much on food" names a category — answer about that category.
            if handler is answer_spending and (by_cat := answer_category(context, text)):
                return by_cat
            return handler(context, text)

    if (by_cat := answer_category(context, text)) is not None:
        return by_cat

    for keywords, answer in _HOW_TO:
        if _has_any(text, keywords):
            return answer

    for keywords, answer in _KNOWLEDGE:
        if _has_any(text, keywords):
            return answer + DISCLAIMER

    return _DONT_KNOW
