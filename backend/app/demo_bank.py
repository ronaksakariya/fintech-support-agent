"""Reproducible, fictional INR histories for the CLI and private browser demos."""

from calendar import monthrange
from dataclasses import dataclass
from datetime import datetime, timedelta
from random import Random
from uuid import NAMESPACE_URL, UUID, uuid5

from app.models import Card, Complaint, Transaction, User


@dataclass(frozen=True)
class Profile:
    title: str
    scenario: str
    income: int  # Monthly rupees
    purchases: int  # Per month
    favourite: str
    income_type: str = "salary"


PROFILES = {
    "failed_debited": Profile("Salaried employee", "Failed payment", 75000, 24, "Food & Dining"),
    "pending": Profile("College student", "Pending payment", 24000, 15, "Education", "transfer"),
    "duplicate_charge": Profile("Frequent shopper", "Duplicate charge", 92000, 33, "Shopping"),
    "already_reversed": Profile("Frequent traveller", "Payment reversal", 150000, 29, "Travel"),
    "blocked_card": Profile("Business owner", "Blocked card", 180000, 30, "Fuel", "business_income"),
    "two_active_cards": Profile("Working professional", "Multiple active cards", 110000, 27, "Groceries"),
    "open_complaint": Profile("Freelancer", "Existing complaint", 80000, 22, "Personal Care", "freelance"),
    "empty_history": Profile("New customer", "Empty transaction history", 0, 0, "Other"),
    "same_amount": Profile("Regular commuter", "Matching amounts", 60000, 25, "Transportation"),
    "general": Profile("High-income professional", "Unusual spending", 240000, 31, "Entertainment & Cinema"),
}
USER_CASES = tuple(PROFILES)

# Category -> merchant names, min/max purchase in whole rupees.
MERCHANTS = {
    "Food & Dining": (("Spice Kitchen", "Lime Café", "Cedar Bistro"), 120, 900),
    "Groceries": (("Fresh Basket", "Pantry Lane"), 350, 2100),
    "Entertainment & Cinema": (("Reel House", "Moonlight Cinema"), 180, 850),
    "Healthcare": (("Lotus Clinic", "Carewell Pharmacy"), 150, 1700),
    "Transportation": (("CityRide", "Metro Transit"), 40, 480),
    "Shopping": (("Urban Loom", "Maple Mall"), 350, 3500),
    "Fuel": (("City Fuel", "Green Highway"), 500, 2200),
    "Utilities": (("Lakeview Power", "City Water"), 300, 1900),
    "Mobile & Internet": (("Orbit Mobile", "Pine Fibre"), 199, 999),
    "Education": (("Paper Trail", "Study Grove"), 120, 1500),
    "Personal Care": (("Fern Salon", "Glow Studio"), 200, 1400),
    "Travel": (("Blue Sky Rail", "Sunrise Stays"), 900, 4800),
    "Other": (("Elm Services", "Local Market"), 90, 650),
}
INCOME_SOURCES = {
    "salary": "Cedar Payroll", "transfer": "Family allowance",
    "business_income": "Harbour Trading", "freelance": "Studio invoice",
}


def stable_id(label: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"fintech-support-agent:{label}")


TEMPLATES = {stable_id(f"user:{case}"): case for case in USER_CASES}


def balance_effect(row: Transaction) -> int:
    """An unreversed failed debit affects cash even though it isn't a completed purchase."""
    if row.status == "reversed":
        return 0
    if row.direction == "credit":
        return row.amount_minor if row.status == "success" else 0
    return -row.amount_minor if row.debited else 0


def _months_before(anchor: datetime, months: int) -> datetime:
    year, month = divmod(anchor.year * 12 + anchor.month - 1 - months, 12)
    return anchor.replace(year=year, month=month + 1, day=min(anchor.day, monthrange(year, month + 1)[1]))


def build_account(case: str, anchor: datetime, *, visitor_id: UUID | None = None,
                  expires_at: datetime | None = None) -> tuple[User, list[Card], list[Transaction], list[Complaint]]:
    if anchor.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if (visitor_id is None) != (expires_at is None):
        raise ValueError("Visitor accounts require both an ID and an expiry")
    profile = PROFILES[case]
    index = USER_CASES.index(case) + 1
    template_id = stable_id(f"user:{case}")
    owner = visitor_id or template_id
    rng = Random(f"demopay-v1:{case}")
    opening = (profile.income or 1000) * 100
    email_name = str(visitor_id) if visitor_id else f"demo{index:02d}"
    user = User(
        id=owner, name=f"Demo Customer {index:02d}",
        email=f"{email_name}@example.test",
        opening_balance_minor=opening, balance_minor=opening,
        created_at=_months_before(anchor, 12) if profile.purchases else anchor,
        demo_template_id=template_id if visitor_id else None,
        demo_anchor=anchor if visitor_id else None, expires_at=expires_at,
    )

    def record_id(label: str) -> UUID:
        return uuid5(owner, label) if visitor_id else stable_id(label)

    cards: list[Card] = []
    for n in range(1, 3 if case in {"blocked_card", "two_active_cards"} else 2):
        blocked = case == "blocked_card" and n == 1
        cards.append(Card(
            id=record_id(f"card:{case}:{n}"), user_id=owner, last4=str(4100 + index * 10 + n),
            network="Visa" if n == 1 else "Mastercard", status="blocked" if blocked else "active",
            blocked_at=anchor - timedelta(days=3) if blocked else None,
        ))
    rows: list[Transaction] = []
    complaints: list[Complaint] = []

    def add(code: str, when: datetime, merchant: str, rupees: int, category: str, *,
            method: str = "card", kind: str = "purchase", credit: bool = False,
            status: str = "success", reversed_at: datetime | None = None) -> Transaction:
        tid = record_id(f"transaction:{case}:{code}")
        card_id = None
        if method in ("card", "ATM"):
            eligible = [c for c in cards if c.blocked_at is None or when < c.blocked_at]
            card_id = eligible[len(rows) % len(eligible)].id
        row = Transaction(
            id=tid, user_id=owner, card_id=card_id, reference_code=f"TX-{tid.hex[:24].upper()}",
            merchant=merchant, amount_minor=rupees * 100, currency="INR", category=category,
            direction="credit" if credit else "debit", payment_method=method, transaction_type=kind,
            description=f"{merchant} · {kind.replace('_', ' ').capitalize()}",
            status=status, debited=not credit and status != "pending",
            created_at=when, reversed_at=reversed_at,
        )
        rows.append(row)
        user.balance_minor += balance_effect(row)
        return row

    if not profile.purchases:
        return user, cards, rows, complaints

    # Keep the highlighted transactions visible in the ten most recent results.
    reserved_days = {
        "failed_debited": 3, "pending": 2, "duplicate_charge": 5, "already_reversed": 9,
        "open_complaint": 4, "same_amount": 7, "general": 2,
    }.get(case, 0)
    for month in range(12):
        start = _months_before(anchor, month + 1)
        end = _months_before(anchor, month) - timedelta(days=reserved_days if month == 0 else 0)
        income = profile.income
        if profile.income_type in ("freelance", "business_income"):
            income = rng.randint(income * 8 // 10, income * 12 // 10)
        add(f"income-{month}", start, INCOME_SOURCES[profile.income_type], income, "Income",
            method="bank_transfer", kind=profile.income_type, credit=True)
        add(f"rent-{month}", start + timedelta(days=1), "Maple Residences",
            profile.income // 4, "Rent", method="bank_transfer")
        add(f"subscription-{month}", start + timedelta(days=3), "StreamLeaf", 399, "Subscriptions")
        add(f"atm-{month}", start + timedelta(days=7), "Market Road ATM", 1000,
            "Cash", method="ATM", kind="withdrawal")
        if month % 3 == 1:
            add(f"transfer-{month}", start + timedelta(days=11), "A. Rao", 1500,
                "Transfers", method="UPI", kind="transfer")
        for n in range(profile.purchases):
            # One purchase per time slot avoids accidental duplicates.
            when = start + (end - start) * (n + rng.uniform(0.1, 0.9)) / profile.purchases
            category = profile.favourite if rng.random() < 0.35 else rng.choice(tuple(MERCHANTS))
            names, low, high = MERCHANTS[category]
            amount = rng.randint(low, high)
            if case == "pending":
                amount = min(amount, 600)
            merchant = rng.choice(names)
            method = rng.choice(("card", "UPI", "UPI"))
            add(f"buy-{month}-{n}", when, merchant, amount, category, method=method)
            if month in (2, 7) and n == 0:
                add(f"refund-{month}", when + timedelta(days=3), merchant, amount,
                    category, method=method, kind="refund", credit=True)

    def ago(days: int, minutes: int = 0) -> datetime:
        return anchor - timedelta(days=days, minutes=minutes)

    if case == "failed_debited":
        add("failed", ago(2), "Metro Foods", 1299, "Food & Dining", status="failed")
    elif case == "pending":
        add("pending", ago(1), "City Books", 849, "Education", status="pending")
    elif case == "duplicate_charge":
        add("duplicate-a", ago(4, 8), "Northwind Market", 2750, "Shopping")
        add("duplicate-b", ago(4, 10), "Northwind Market", 2750, "Shopping")
    elif case == "already_reversed":
        add("reversed", ago(8), "Green Cab", 630, "Transportation", status="reversed", reversed_at=ago(7))
    elif case == "open_complaint":
        disputed = add("disputed", ago(3), "Indigo Home", 3250, "Shopping")
        complaints.append(Complaint(
            id=record_id("complaint:open_complaint"), user_id=owner, transaction_id=disputed.id,
            reason="Customer reports an unrecognized purchase.", status="open", created_at=ago(1),
        ))
    elif case == "same_amount":
        for n in range(5):
            add(f"repeat-{n}", ago(n + 2), "Corner Store", 500, "Groceries", method="UPI")
    elif case == "general":
        add("unusual", ago(1), "Summit Electronics", 82000, "Shopping")
    return user, cards, rows, complaints
