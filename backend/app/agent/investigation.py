"""Explainable investigation rules for the bounded, single-visitor demo ledger."""
from collections import defaultdict, deque
from datetime import timedelta
from itertools import groupby
from statistics import median
from typing import Literal

from app.agent.financials import match_key
from app.models import Transaction

InvestigationKind = Literal["duplicates", "unusual", "both"]
MIN_HISTORY = 5
MAX_FINDINGS_PER_KIND = 5


def investigate(rows: list[Transaction], candidate_ids: set, kind: InvestigationKind) -> dict:
    eligible = sorted((r for r in rows if r.status == "success" and r.direction == "debit"
                       and r.transaction_type == "purchase" and r.debited and not r.reversed_at),
                      key=lambda r: (r.created_at, r.id))
    recent = defaultdict(deque)
    history = defaultdict(list)
    pairs, outliers = [], []
    insufficient = checked = 0
    for when, simultaneous in groupby(eligible, key=lambda r: r.created_at):
        batch = list(simultaneous)
        for row in batch:
            candidate = row.id in candidate_ids
            checked += int(candidate)
            if kind in ("duplicates", "both"):
                nearby = recent[(match_key(row.merchant), row.currency, row.amount_minor)]
                while nearby and when - nearby[0].created_at > timedelta(minutes=10):
                    nearby.popleft()
                if candidate:
                    pairs.extend((other, row) for other in nearby)
                nearby.append(row)
            if candidate and kind in ("unusual", "both"):
                amounts = history[(row.category, row.currency)]
                if len(amounts) < MIN_HISTORY:
                    insufficient += 1
                elif row.amount_minor > max(amounts) and row.amount_minor >= 3 * median(amounts):
                    outliers.append((row, len(amounts), min(amounts), max(amounts)))
        for row in batch:
            history[(row.category, row.currency)].append(row.amount_minor)
    return dict(checked=checked, insufficient=insufficient, pairs=pairs, outliers=outliers)
