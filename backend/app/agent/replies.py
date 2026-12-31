"""Public chat text comes from verified tool results. Never send planner JSON to the UI."""
import re

LABELS = {"UPI": "UPI", "ATM": "ATM", "card": "Card", "bank_transfer": "Bank transfer",
          "success": "Completed", "income": "Earned income"}


def label(value: str) -> str:
    return LABELS.get(value, value.replace("_", " ").capitalize() if value.islower() else value)


def money(value: int | None) -> str:
    if value is None:
        return "—"
    whole, fraction = divmod(abs(value), 100)
    return f"{'−' if value < 0 else ''}₹{whole:,}.{fraction:02d}"


def percent(value: str | None) -> str:
    return f"{value}%" if value is not None else "N/A"


def window(start, end) -> str:
    if not start and not end:
        return "All available history (UTC)"
    return f"{start or 'Start'} to {end or 'present'} (UTC)"


def heading(args: dict) -> str:
    f = args.get("filters") or {}
    parts = [*f.get("categories", []), *f.get("merchants", []), *map(label, f.get("methods", []))]
    if f.get("exclude_categories"):
        parts.append("Excluding " + ", ".join(f["exclude_categories"]))
    if args.get("card_selector"):
        parts.append(f"Card {args['card_selector']}")
    if "date_from" in args:
        parts.append(window(args["date_from"], args["date_to"]))
    return " · ".join(parts)


def table(headers, rows):
    # A bare '#' at the start of the transaction header parses as a Markdown heading.
    return "\n".join("| " + " | ".join(map(str, row)) + " |"
                     for row in [headers, ["---"] * len(headers), *rows])


def policy_excerpt(content: str, query: str) -> str:
    """Quote a short passage from the cited chunk without rewriting terms or numbers."""
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", content) if p.strip()]
    if len(paragraphs) > 1 and paragraphs[0].startswith("This is a fictional demo policy"):
        paragraphs.pop(0)
    if not paragraphs:
        return ""

    def keywords(text):
        return set(re.findall(r"\b\w{4,}\b", text.casefold())) - {
            "with", "what", "will", "this", "that", "from", "when", "which", "does",
            "policy", "policies", "meridian", "demopay", "please", "have", "should", "about",
        }

    terms = keywords(query)
    timing = re.search(r"\b(when|how long|how soon|window|timeline)\b", query.casefold())
    duration = re.compile(r"\b\d+\s+(?:business\s+)?(?:days?|hours?|minutes?)\b", re.I)
    paragraph = max(paragraphs, key=lambda p: (
        bool(timing and duration.search(p)), len(terms & keywords(p))
    ))
    # Split only at sentence boundaries, preserving amounts such as Rs. 10,000.
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z])", paragraph)
    if timing:
        focus = next((i for i, s in enumerate(sentences) if duration.search(s)), 0)
    else:
        focus = max(range(len(sentences)), key=lambda i: len(terms & keywords(sentences[i])))
    start = max(0, focus - 1)
    return " ".join(sentences[start:start + 3])


def case_history(kind: str, data: dict, args: dict, more: bool) -> str:
    noun = f"{kind}s"
    status = f"{args['status']} " if args["status"] else ""
    count = data["count"]
    if not count:
        if args.get("merchants") or any(args.get(k) for k in ("transaction_id", "date_from", "date_to")):
            return f"You have no matching {status}{noun}."
        return f"You have no {status}{noun} on this account."
    if not data[noun]:
        return f"That page is empty. You have {count} {status}{noun}."
    start = (args["page"] - 1) * args["limit"]
    rows = [[c["raised_at"][:10], c.get("merchant", "—"), money(c.get("amount_minor")),
             label(c["status"]), c["reference"]] for c in data[noun]]
    title = f"**{(status + noun).capitalize()} {start + 1}–{start + len(rows)} of {count}**"
    body = table(["Raised (UTC)", "Merchant", "Payment", "Status", f"{kind.title()} reference"], rows)
    return title + "\n\n" + body + (f"\n\nReply **next** for more {noun}." if more else "")


def transactions(data: dict, args: dict, more: bool) -> str:
    count = data["stats"]["count"]
    start = (args["page"] - 1) * args["limit"]
    if not data["transactions"]:
        return ("There are no matches for those filters." if not count else
                f"That page is empty. There are {count} matches.")
    rows = []
    for i, row in enumerate(data["transactions"], start + 1):
        status = label(row["status"])
        if row["status"] == "failed":
            status += " (debited)" if row["debited"] else " (no debit)"
        amount = ("+" if row["direction"] == "credit" else "") + money(row["amount_minor"])
        rows.append([i, row["created_at"][:10], row["merchant"], row["category"],
                     label(row["payment_method"]), amount, status])
    title = f"**Transactions {start + 1}–{start + len(rows)} of {count}** · {heading(args)}"
    body = table(["#", "Date (UTC)", "Merchant", "Category", "Method", "Amount", "Status"], rows)
    extra = "\n\nShow the next page? Reply **yes** or **next**." if more else ""
    return title + "\n\n" + body + extra


def spending(data: dict, args: dict) -> str:
    total = data["total"]
    lines = [f"**{money(total['total'])}** across {total['count']} completed purchases before refunds · {heading(args)}"]
    if total["count"]:
        lines.append(f"Average {money(total['average'])} · Lowest {money(total['lowest'])} · Highest {money(total['highest'])}")
    if "income" in data:
        lines.append(f"Share of earned income ({money(data['income'])}) **{percent(data['income_share'])}**.")
    elif "spending_share" in data and total["count"]:
        lines.append(f"Share of all purchases in this period **{percent(data['spending_share'])}**.")
    groups = data["groups"]
    if groups:
        lines.append(table([label(data["group_by"]), "Count", "Total", "Share", "Average", "Lowest", "Highest"],
                           [[label(g["name"]), g["count"], money(g["total"]), percent(g["share"]),
                             money(g["average"]), money(g["lowest"]), money(g["highest"])] for g in groups]))
        if len(groups) == 2 and "difference" in data:
            higher = max(groups, key=lambda item: item["total"])
            lines.append((f"{label(higher['name'])} was higher by **{money(data['difference'])}**."
                          if data["difference"] else "Both totals are equal."))
        if len(groups) < data["group_count"]:
            lines.append(f"Showing the top {len(groups)} of {data['group_count']} groups by spend.")
    return "\n\n".join(lines)


def render(name: str, data: dict, args: dict, *, detail=None, inline_citations: bool = True) -> str:
    if name == "investigate_transactions":
        lines = [f"Reviewed **{data['checked']} settled debit purchases** · {heading(args)}."]
        if data["kind"] in ("duplicates", "both"):
            lines.append(f"Suspected duplicate pairs: **{data['pair_count']}** "
                         "(same merchant and amount within 10 minutes).")
            for a, b in data["pairs"]:
                lines.append(f"Rows {a} and {b} match the duplicate rule.")
        if data["kind"] in ("unusual", "both"):
            count = f"Unusual purchases: **{data['unusual_count']}**."
            if data["unusual_count"]:
                count += " These exceed the earlier category maximum and are at least 3× its median."
            lines.append(count)
            for item in data["unusual"]:
                lines.append(f"Row {item['row']}: {item['prior']} earlier purchases in this category "
                             f"ranged from {money(item['low'])} to {money(item['high'])}.")
            if data["insufficient"]:
                lines.append(f"Insufficient history for {data['insufficient']} purchases "
                             "(fewer than five earlier purchases in their category).")
        if data["checked"] == 0:
            lines.append("There are no eligible purchases to assess in this period.")
        if data["transactions"]:
            lines.append(table(["Row", "Time (UTC)", "Merchant", "Category", "Amount", "Payment reference"],
                               [[i, row["created_at"].replace("T", " ")[:19], row["merchant"], row["category"],
                                 money(row["amount_minor"]), row["reference_code"]]
                                for i, row in enumerate(data["transactions"], 1)]))
            lines.append("Showing up to five most recent findings of each kind. Choose a row for details or a complaint.")
        return "\n\n".join(lines)
    if name == "get_account_balance":
        return f"Your current account balance is **{money(data['balance_minor'])}**."
    if name == "list_cards":
        return "\n".join(f"- {c['network']} •••• {c['last4']} · {label(c['status'])}"
                         for c in data["cards"]) or "There are no cards on this account."
    if name == "get_case_status":
        if not data["found"]:
            return f"I couldn’t find that {data['kind']} on this account."
        result = f"{label(data['kind'])} · **{label(data['status'])}** · Reference {data['reference']}"
        if data.get("transaction_id"):
            payment_status = label(data["payment_status"])
            if data["payment_status"] == "failed" and data["debited"]:
                payment_status += " (debited)"
            result += (f"\n\n{data['merchant']} · {money(data['amount_minor'])} · "
                       f"{payment_status} · {data['payment_reference']}")
        return result
    if name == "get_transaction":
        if not data["found"]:
            return data["message"]
        row = data["transaction"]
        if detail:
            values = dict(merchant=row["merchant"], amount=money(row["amount_minor"]),
                          date=row["created_at"][:10] + " UTC", status=label(row["status"]),
                          category=row["category"], payment_method=label(row["payment_method"]),
                          reference=row["transaction_id"])
            return f"{label(detail)} · **{values[detail]}**"
        return (f"**{row['merchant']}** · {money(row['amount_minor'])} · {row['created_at'][:10]} UTC\n\n"
                f"{row['description']} · {row['category']} · {label(row['payment_method'])} · "
                f"{label(row['direction'])} · {label(row['status'])} · Debited {'yes' if row['debited'] else 'no'}"
                f"\n\nTransaction ID {row['transaction_id']} · {row['reference_code']}")
    if name == "list_transactions" and data.get("card_error"):
        return data["card_error"]
    if name == "list_transactions" and detail == "statistics":
        stats = data["stats"]
        if not stats["count"]:
            return "There are no matches for those filters."
        return (f"**{money(stats['total'])}** across {stats['count']} matching transactions · {heading(args)}\n\n"
                f"Average {money(stats['average'])} · Lowest {money(stats['lowest'])} · Highest {money(stats['highest'])}"
                "\n\nThis adds the listed amounts across all matching pages, regardless of direction or status.")
    if name in ("list_tickets", "list_complaints"):
        kind = "ticket" if name == "list_tickets" else "complaint"
        return case_history(kind, data, args, args["page"] * args["limit"] < data["count"])
    if name == "list_transactions":
        return transactions(data, args, args["page"] * args["limit"] < data["stats"]["count"])
    if name == "get_financial_summary":
        return f"**Cash flow** · {heading(args)}\n\n" + table(
            ["Measure", "Amount"], [[label(k), money(v)] for k, v in data.items()])
    if name in ("analyze_spending", "compare_periods"):
        if name == "analyze_spending":
            return spending(data, args)
        rows = data["changes"]
        title = f"{heading(args)}\n\n{window(*args['earlier'])} → {window(*args['later'])}"
        body = table(["Measure", "Earlier", "Later", "Change", "Change %"], [
            [label(r["name"]), money(r["earlier"]), money(r["later"]), money(r["change"]), percent(r["percent"])]
            for r in rows])
        note = "\n\nN/A means the earlier amount was zero." if any(r["percent"] is None for r in rows) else ""
        return title.strip() + "\n\n" + (body if rows else "No matching purchases.") + note
    if name == "search_policies":
        if not data["results"]:
            return "I couldn’t find a supporting policy. I can create a support ticket if you’d like."
        source = data["results"][0]
        # The duplicate section has separate paragraphs for the rule and what
        # to do next. Keep both so the reversal's conditions stay with the advice.
        if source["section_title"] == "Suspected duplicate payments":
            excerpt = source["content"].strip()
        else:
            excerpt = policy_excerpt(source["content"], args["query"])
        if detail == "card_blocking_steps":
            excerpt = (
                '1. In chat, ask “Block my card.”\n'
                '2. If you have multiple cards, choose one using its last four digits.\n'
                '3. Review the selected card and select **Block card** to confirm.\n\n'
                f"{excerpt}"
            )
        if not inline_citations:
            return excerpt
        return f"{excerpt}\n\n*{source['document_title']} · {source['section_title']}*"
    raise ValueError("Unknown read tool")
