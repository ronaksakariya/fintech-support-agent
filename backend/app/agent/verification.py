"""Reject missing, mismatched or incomplete tool results before rendering or confirmation."""
import json
from datetime import datetime, timedelta
from uuid import UUID

from app.agent.investigation import MIN_HISTORY, MAX_FINDINGS_PER_KIND
from app.agent.financials import match_key, percentage, summary


def require(condition):
    if not condition:
        raise ValueError("Invalid tool result")


def verified_result(call, message) -> dict:
    name, args = call["name"], call["args"]
    require(message and message.name == name and message.status == "success")
    data = json.loads(message.content)
    require(isinstance(data, dict))
    if name in ("get_transaction", "get_case_status"):
        require(isinstance(data["found"], bool))
        if name == "get_case_status":
            require(data["kind"] == args["kind"])
            if data["found"]:
                require(data["reference"] == args["record_id"])
        elif data["found"]:
            key = "reference_code" if args["transaction_id"].startswith("TX-") else "transaction_id"
            require(data["transaction"][key] == args["transaction_id"])
    elif name == "investigate_transactions":
        rows = data["transactions"]
        require(data["kind"] == args["kind"] and 0 <= data["insufficient"] <= data["checked"])
        require(len({UUID(row["transaction_id"]) for row in rows}) == len(rows))
        indices = set(range(1, len(rows) + 1))
        for a, b in data["pairs"]:
            require(a in indices and b in indices and a != b)
            left, right = rows[a - 1], rows[b - 1]
            require(match_key(left["merchant"]) == match_key(right["merchant"]))
            require(left["amount_minor"] == right["amount_minor"] and left["currency"] == right["currency"])
            gap = datetime.fromisoformat(right["created_at"]) - datetime.fromisoformat(left["created_at"])
            require(timedelta(0) <= gap <= timedelta(minutes=10))
        require(all(item["row"] in indices and item["prior"] >= MIN_HISTORY and
                    0 <= item["low"] <= item["high"] < rows[item["row"] - 1]["amount_minor"] for item in data["unusual"]))
        require(len(data["pairs"]) == min(data["pair_count"], MAX_FINDINGS_PER_KIND))
        require(len(data["unusual"]) == min(data["unusual_count"], MAX_FINDINGS_PER_KIND))
    elif name in ("list_transactions", "list_complaints", "list_tickets"):
        payments = name == "list_transactions"
        rows = data[name.removeprefix("list_")]
        count = data["stats"]["count"] if payments else data["count"]
        require(type(count) is int and count >= 0)
        remaining = count - (args["page"] - 1) * args["limit"]
        require(isinstance(rows, list) and len(rows) == max(0, min(args["limit"], remaining)))
        require(len({UUID(row["transaction_id" if payments else "reference"]) for row in rows}) == len(rows))
        if payments:
            require(data["page"] == args["page"] and data["limit"] == args["limit"])
            stats = data["stats"]
            total = stats["total"]
            require(type(total) is int and total >= 0)
            if count:
                require(stats["average"] == (2 * total + count) // (2 * count))
                require(stats["lowest"] * count <= total <= stats["highest"] * count)
            if len(rows) == count:
                require(total == sum(r["amount_minor"] for r in rows))
        else:
            for row in rows:
                if name == "list_complaints" or row.get("transaction_id"):
                    UUID(row["transaction_id"])
                if args.get("transaction_id"):
                    require(args["transaction_id"] in (row["transaction_id"], row["payment_reference"]))
                if args.get("merchants"):
                    require(match_key(row["merchant"]) in {match_key(m) for m in args["merchants"]})
                if args.get("date_from"):
                    require(row["raised_at"][:10] >= str(args["date_from"]))
                if args.get("date_to"):
                    require(row["raised_at"][:10] <= str(args["date_to"]))
                require(not args["status"] or row["status"] == args["status"])
    elif name == "get_financial_summary":
        require(data.keys() == summary([], (None, None)).keys())
        require(all(type(value) is int for value in data.values()))
    elif name in ("analyze_spending", "compare_periods"):
        comparing = name == "compare_periods"
        groups = data["changes" if comparing else "groups"]
        field = {"category": "categories", "payment_method": "methods", "merchant": "merchants"}.get(args["group_by"])
        requested = (args.get("filters") or {}).get(field, [])
        if field and not args.get("top"):
            require({match_key(k) for k in requested} <= {match_key(g["name"]) for g in groups})
        if comparing:
            for item in groups:
                require(item["change"] == item["later"] - item["earlier"])
                require(item["percent"] == percentage(item["change"], item["earlier"]))
        else:
            require(data["group_by"] == args["group_by"])
            require(len(groups) == min(data["group_count"], args["top"] or data["group_count"]))
            if args["income_share"]:
                require(data["income_share"] == percentage(data["total"]["total"], data["income"]))
    elif name == "search_policies":
        require(isinstance(data["results"], list))
        for result in data["results"]:
            require(all(result[k] for k in ("document_title", "section_title", "chunk_id", "content")))
            if args.get("section_title"):
                require(result["section_title"] == args["section_title"])
    elif name == "list_cards":
        require(isinstance(data["cards"], list))
        for card in data["cards"]:
            UUID(card["card_id"])
    elif name == "get_account_balance":
        require(type(data["balance_minor"]) is int)
    else:
        raise ValueError("Unexpected lookup")
    return data
