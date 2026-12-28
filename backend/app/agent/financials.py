"""Visitor-scoped INR reports. Aggregate the entire bounded demo history before slicing."""
import re
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal
from unicodedata import combining, normalize

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models import Transaction

Status = Literal["success", "failed", "pending", "reversed"]
Method = Literal["UPI", "card", "bank_transfer", "ATM"]
Kind = Literal["purchase", "refund", "transfer", "withdrawal", "salary", "freelance", "business_income"]
Grouping = Literal["category", "merchant", "payment_method", "day", "week", "month", "year"]
Order = Literal["newest", "oldest", "highest", "lowest"]
Period = tuple[date | None, date | None]


def month_start(day: date, offset: int) -> date:
    year, index = divmod(day.year * 12 + day.month - 1 + offset, 12)
    return date(year, index + 1, 1)


def resolve_period(value: str, today: date) -> Period:
    """Calendar months/weeks are complete for 'last', and month/week to date for 'this'."""
    monday = today - timedelta(days=today.weekday())
    periods = {
        "all": (None, None), "today": (today, today),
        "yesterday": (today - timedelta(days=1), today - timedelta(days=1)),
        "this_week": (monday, today),
        "last_week": (monday - timedelta(days=7), monday - timedelta(days=1)),
        "this_month": (month_start(today, 0), today),
        "last_month": (month_start(today, -1), month_start(today, 0) - timedelta(days=1)),
        "this_year": (date(today.year, 1, 1), today),
        "last_year": (date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)),
    }
    if value in periods:
        return periods[value]
    if match := re.fullmatch(r"last_([1-9]\d{0,3})_(days|months|weeks)", value):
        n = int(match[1])
        if match[2] == "days":
            return today - timedelta(days=n - 1), today
        if match[2] == "weeks":
            return monday - timedelta(weeks=n), monday - timedelta(days=1)
        return month_start(today, -n), month_start(today, 0) - timedelta(days=1)
    start, end = value.split("..")
    bounds = (date.fromisoformat(start) if start else None, date.fromisoformat(end) if end else None)
    if not any(bounds) or (all(bounds) and bounds[0] > bounds[1]):
        raise ValueError("Invalid period")
    return bounds


def clean(value: str) -> str:
    return " ".join(normalize("NFKC", value).split())


def match_key(value: str) -> str:
    """Normalize merchant spellings for comparison. Preserve display labels."""
    return "".join(c for c in normalize("NFD", clean(value).casefold()) if not combining(c))


class Filters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    categories: list[str] = Field(default_factory=list)
    exclude_categories: list[str] = Field(default_factory=list)
    merchants: list[str] = Field(default_factory=list)
    methods: list[Method] = Field(default_factory=list)
    direction: Literal["debit", "credit"] | None = None
    transaction_type: Kind | None = None
    status: Status | None = None
    debited: bool | None = None
    min_minor: int | None = Field(default=None, ge=0, le=10**15)
    max_minor: int | None = Field(default=None, ge=0, le=10**15)

    @model_validator(mode="after")
    def valid_range(self):
        if self.min_minor is not None and self.max_minor is not None and self.min_minor > self.max_minor:
            raise ValueError("Invalid amount range")
        if set(self.categories).intersection(self.exclude_categories):
            raise ValueError("Conflicting categories")
        return self


def in_period(when: datetime, period: Period) -> bool:
    day = when.astimezone(UTC).date()
    start, end = period
    return (start is None or day >= start) and (end is None or day <= end)


def percentage(amount: int, base: int) -> str | None:
    if not base:
        return None
    return str((Decimal(amount * 100) / abs(base)).quantize(Decimal(".01"), rounding=ROUND_HALF_UP))


def stats(rows: list[Transaction]) -> dict:
    amounts = [row.amount_minor for row in rows]
    total, count = sum(amounts), len(amounts)
    return dict(count=count, total=total, lowest=min(amounts, default=None),
                highest=max(amounts, default=None),
                average=(2 * total + count) // (2 * count) if count else None)


def summary(rows: list[Transaction], period: Period) -> dict[str, int]:
    totals = dict(income=0, purchases=0, refunds=0, transfers_in=0, transfers_out=0,
                  withdrawals=0, failed_debits=0, reversed_debits=0, reversals=0, net_cash_flow=0)
    for row in rows:
        amount = row.amount_minor
        if row.reversed_at and in_period(row.reversed_at, period):
            totals["reversals"] += amount
            totals["net_cash_flow"] += amount
        if not in_period(row.created_at, period):
            continue
        if row.direction == "credit" and row.status == "success":
            bucket = {"transfer": "transfers_in", "refund": "refunds"}.get(row.transaction_type, "income")
            totals[bucket] += amount
            totals["net_cash_flow"] += amount
        elif row.direction == "debit" and row.debited:
            bucket = {"failed": "failed_debits", "reversed": "reversed_debits"}.get(row.status)
            if bucket is None:
                bucket = {"withdrawal": "withdrawals", "transfer": "transfers_out"}.get(
                    row.transaction_type, "purchases"
                )
            totals[bucket] += amount
            totals["net_cash_flow"] -= amount
    return totals


def group_name(row: Transaction, group: Grouping) -> str:
    if group in ("merchant", "category", "payment_method"):
        return getattr(row, group)
    day = row.created_at.astimezone(UTC).date()
    if group == "week":
        return (day - timedelta(days=day.weekday())).isoformat()
    return day.strftime({"day": "%Y-%m-%d", "month": "%Y-%m", "year": "%Y"}[group])


def spending(rows: list[Transaction], period: Period, group: Grouping | None,
             filters: Filters, top: int | None = None) -> dict:
    purchases = [r for r in rows if r.status == "success" and r.direction == "debit"
                 and r.transaction_type == "purchase" and in_period(r.created_at, period)]
    total = stats(purchases)
    groups = defaultdict(list)
    # Keep requested groups even when there are no purchases in one period.
    requested = {"category": filters.categories, "merchant": filters.merchants,
                 "payment_method": filters.methods}.get(group, [])
    if group:
        for row in purchases:
            groups[group_name(row, group)].append(row)
        for name in requested:
            if all(match_key(k) != match_key(name) for k in groups):
                groups[clean(name)] = []
    records = [{"name": k, **stats(v)} for k, v in groups.items()]
    for item in records:
        item["share"] = percentage(item["total"], total["total"])
    if group in ("day", "week", "month", "year") and not top:
        records.sort(key=lambda item: item["name"])
    else:
        records.sort(key=lambda item: (-item["total"], item["name"]))
    result = dict(total=total, groups=records[:top], group_by=group, group_count=len(records))
    if len(records) == 2:
        result["difference"] = abs(records[0]["total"] - records[1]["total"])
    return result


def compare(rows: list[Transaction], earlier: Period, later: Period,
            filters: Filters | None, group: Grouping | None) -> list[dict]:
    def values(period: Period) -> dict[str, int]:
        if filters is None:
            return summary(rows, period)
        data = spending(rows, period, group, filters)
        if group:
            return {r["name"]: r["total"] for r in data["groups"]}
        return {"purchases": data["total"]["total"]}

    before, after = values(earlier), values(later)
    results = []
    for name in dict.fromkeys([*before, *after]):
        first, second = before.get(name, 0), after.get(name, 0)
        change = second - first
        results.append(dict(name=name, earlier=first, later=second, change=change,
                            percent=percentage(change, first)))
    return results
