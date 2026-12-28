from datetime import UTC, date, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.agent.financials import Filters, compare, percentage, resolve_period, spending, stats, summary
from app.demo_bank import PROFILES, build_account

ANCHOR = datetime(2026, 12, 27, 11, 45, 17, tzinfo=UTC)
ALL = (None, None)


@pytest.mark.parametrize("profile", PROFILES)
def test_posted_cash_reconciles_to_balance(profile):
    user, _, rows, _ = build_account(profile, ANCHOR)
    data = summary(rows, ALL)
    assert data["net_cash_flow"] == user.balance_minor - user.opening_balance_minor
    assert data["purchases"] == spending(rows, ALL, None, Filters())["total"]["total"]
    if profile == "pending":
        assert data["income"] == 0 and data["transfers_in"] == 24_000_00 * 12
    if profile == "already_reversed":
        row = next(r for r in rows if r.reversed_at)
        debit = row.created_at.date()
        credit = row.reversed_at.date()
        assert summary([row], (debit, debit))["net_cash_flow"] == -63000
        assert summary([row], (credit, credit))["net_cash_flow"] == 63000
    if profile == "empty_history":
        assert not any(data.values())
        assert stats(rows)["average"] is None


def test_calendar_boundaries_rounding_filters_and_zero_baseline():
    today = date(2024, 3, 1)
    assert resolve_period("last_month", today) == (date(2024, 2, 1), date(2024, 2, 29))
    assert resolve_period("last_3_months", today) == (date(2023, 12, 1), date(2024, 2, 29))
    assert resolve_period("last_7_days", today) == (date(2024, 2, 24), today)
    assert resolve_period("last_week", today) == (date(2024, 2, 19), date(2024, 2, 25))
    assert resolve_period("2024-02-29..", today) == (date(2024, 2, 29), None)
    assert percentage(1, -32) == "3.13"
    assert percentage(100, 0) is None
    with pytest.raises(ValueError):
        resolve_period("2024-02-29..2024-01-01", today)
    with pytest.raises(ValidationError):
        Filters(min_minor=301, max_minor=300)


def test_group_totals_and_zero_activity_period():
    _, _, rows, _ = build_account("failed_debited", ANCHOR)
    for group in ("merchant", "category", "payment_method", "day", "week", "month", "year"):
        data = spending(rows, ALL, group, Filters())
        assert sum(item["total"] for item in data["groups"]) == 48077400
        assert sum(item["count"] for item in data["groups"]) == 312
    empty = (ANCHOR.date() + timedelta(days=1), None)
    changes = compare(rows, empty, ALL, None, None)
    assert all(c["percent"] is None for c in changes)
    assert next(c for c in changes if c["name"] == "net_cash_flow")["change"] == 40059800
