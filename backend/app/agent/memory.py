"""Checkpoint references. Only verified reads and committed or existing actions populate them."""
import re

from app.agent.privacy import PAYMENT_CODE, RECORD_ID
from app.agent.state import AgentState


class Clarify(ValueError):
    pass


PAGES = {"list_transactions": "page", "list_tickets": "ticket_page", "list_complaints": "complaint_page"}
PAYMENT_FIELDS = ("merchant", "amount_minor", "created_at", "category", "payment_method", "status", "debited")
CHOOSE = "Which transaction do you mean? Please give its row number, merchant and date, or ID."


def remember_read(name: str, data: dict, args: dict) -> dict:
    update = {}
    if name == "list_cards":
        return dict(focus="card", cards=data["cards"])
    if name in PAGES:
        cases = name != "list_transactions"
        count = data["count"] if cases else data["stats"]["count"]
        start = (args["page"] - 1) * args["limit"]
        update["last_list"] = name
        update[PAGES[name]] = {"args": args, "count": count}
        update["offered_next"] = start + args["limit"] < count
        if name == "list_tickets":
            single = data["tickets"][0] if count == 1 and data["tickets"] else {}
            update.update(focus="ticket", ticket=single.get("reference"),
                          ticket_transaction_id=single.get("transaction_id"))
            return update
        if cases:
            items = [dict(reference=c["reference"], transaction_id=c["transaction_id"], merchant=c["merchant"])
                     for c in data["complaints"]]
            update.update(complaints=items, complaint_count=count, focus="complaint")
            if count == 1 and items:
                update["merchant"] = items[0]["merchant"]
            return update
        update["page"]["stats"] = data["stats"]
        rows = data["transactions"]
        # A ranked single result is a useful read reference. Writes still check total matches.
        ranked = len(rows) == 1 and start == 0 and args["limit"] == 1 and args["order"] in ("highest", "lowest")
    elif name == "investigate_transactions":
        rows = data["transactions"]
        start, count, ranked = 0, len(rows), False
        update["offered_next"] = False
    elif name == "get_transaction":
        rows = [data["transaction"]] if data["found"] else []
        start, count, ranked = 0, len(rows), False
    elif name in ("analyze_spending", "compare_periods"):
        merchants = (args.get("filters") or {}).get("merchants") or []
        merchant = merchants[0] if len(merchants) == 1 else None
        if args["group_by"] == "merchant" and data.get("groups"):
            merchant = data["groups"][0]["name"]
        return dict(report={**args, "merchant": merchant}, focus="report", merchant=merchant)
    elif name == "get_case_status":
        if data["kind"] == "ticket":
            return dict(focus="ticket", ticket=data.get("reference"), ticket_transaction_id=data.get("transaction_id"))
        cases = [{key: data[key] for key in ("reference", "transaction_id", "merchant")}] if data["found"] else []
        return dict(focus="complaint", complaints=cases, complaint_count=len(cases))
    else:
        return update

    items = [dict(id=r["transaction_id"], number=i, **{k: r[k] for k in PAYMENT_FIELDS})
             for i, r in enumerate(rows, start + 1)]
    merchants = {r["merchant"] for r in rows}
    requested = (args.get("filters") or {}).get("merchants", [])
    unique = len(merchants) == 1 and (ranked or count == len(rows) or len(requested) == 1)
    return dict(**update, investigation_rows=name == "investigate_transactions",
                selection=items, selection_count=count, focus="transaction",
                merchant=items[0]["merchant"] if unique else None)


def remember_action(call, result) -> dict:
    if result.code not in ("APPLIED", "OPEN_COMPLAINT_EXISTS", "OPEN_TICKET_EXISTS"):
        return {}
    name = call["name"]
    reference = str(result.record_id)
    action = dict(name=name, reference=reference)
    if name == "raise_complaint":
        case = dict(reference=reference, transaction_id=call["args"]["transaction_id"])
        return dict(last_action=action, complaints=[case], complaint_count=1, focus="complaint",
                    complaint_page=None, offered_next=False)
    if name == "create_ticket":
        return dict(last_action=action, ticket=reference, focus="ticket", offered_next=False, ticket_page=None,
                    ticket_transaction_id=call["args"].get("transaction_id") if result.ok else None)
    return dict(last_action=action, focus="card")


def forget_failed(name: str) -> dict:
    if name == "list_cards":
        return dict(cards=[], focus="card")
    if name in ("list_transactions", "get_transaction", "investigate_transactions"):
        return dict(selection=[], selection_count=0, merchant=None, focus="transaction", page=None)
    if name == "list_tickets":
        return dict(ticket=None, ticket_transaction_id=None, ticket_page=None, focus="ticket")
    if name == "list_complaints":
        return dict(complaints=[], complaint_count=0, complaint_page=None, focus="complaint")
    if name in ("analyze_spending", "compare_periods"):
        return dict(report=None, merchant=None, focus="report")
    return {}


def single_complaint(state):
    cases = state.get("complaints", [])
    if state.get("complaint_count") != 1 or len(cases) != 1:
        raise Clarify("Which complaint do you mean? Please show or narrow your complaint history first.")
    return cases[0]


def incomplete_reference(text):
    # Leave a marker so "ticket ID <valid UUID> please" cannot be parsed as
    # "ticket ID please" after removing the valid identifier.
    remaining = RECORD_ID.sub("@", PAYMENT_CODE.sub("@", text))
    return re.search(
        r"\b[\da-f]{8}(?:-|…|\.{2}|\b)|\btx-|\b(?:ticket|complaint)\s+\d|"
        r"\b(?:ticket|complaint|payment|transaction)\s+"
        r"(?:(?:id|reference|ref)\s*[:#]?\s+|#)\w+", remaining,
    )


def case_args(reference, state, text):
    kind = reference or state.get("focus")
    supplied = RECORD_ID.findall(text)
    if len(supplied) > 1 or PAYMENT_CODE.search(text):
        raise Clarify("Please give one full complaint or ticket reference.")
    if incomplete_reference(text):
        raise Clarify("Please copy the full case reference and try again.")
    if supplied and kind in ("ticket", "complaint"):
        return dict(kind=kind, record_id=supplied[0].lower())
    if kind == "ticket":
        if not state.get("ticket"):
            raise Clarify("Please give one ticket reference or ask to list your tickets.")
        return dict(kind=kind, record_id=state["ticket"])
    if kind == "complaint":
        return dict(kind=kind, record_id=single_complaint(state)["reference"])
    raise Clarify("Do you mean a complaint or a support ticket?")


def transaction_target(plan, text, state, *, needs_target):
    codes = PAYMENT_CODE.findall(text)
    if incomplete_reference(text):
        raise Clarify("Please copy the full TX reference or transaction ID from your transaction.")
    supplied = RECORD_ID.findall(text) + [code.upper() for code in codes]
    if len(supplied) > 1:
        raise Clarify(CHOOSE)
    if plan.transaction_id:
        if str(plan.transaction_id) not in text:
            raise Clarify("Please provide the transaction ID or choose a row from your last list.")
        return str(plan.transaction_id)
    if supplied:
        return supplied[0]
    rows = state.get("selection", [])
    ordinals = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5}
    ordinal = re.search(r"\b(first|second|third|fourth|fifth) (?:one|payment|transaction|charge|row)\b", text)
    if ordinal and rows and {"get_transaction", "raise_complaint", "create_ticket"}.intersection(plan.tasks):
        number = ordinals[ordinal[1]]
        if plan.transaction_number not in (None, number):
            raise Clarify(CHOOSE)
        plan.transaction_number = number
    elif not re.search(r"\d|\b(?:first|second|third|fourth|fifth|last)\b", text):
        # A demonstrative refers to the focused object. A row number echoed
        # from an old investigation table cannot override that focus.
        if (state.get("focus") in ("transaction", "complaint")
                and {"get_transaction", "raise_complaint", "create_ticket"}.intersection(plan.tasks)
                and re.search(r"\b(?:that|this) (?:(?:failed|pending|debited) )?(?:payment|transaction|charge)\b", text)):
            plan.transaction_number = None
            plan.reference = "transaction"
        elif (state.get("focus") == "complaint" and "raise_complaint" in plan.tasks
              and re.search(r"\b(?:that|this) complaint\b", text)):
            plan.transaction_number = None
            plan.reference = "complaint"
    if plan.transaction_number is not None:
        # A provider may echo the sole visible row even for a pronoun.
        unique = len(rows) == 1 and state.get("selection_count") == 1
        if not unique and not ordinal and not re.search(rf"\b{plan.transaction_number}\b", text):
            raise Clarify(CHOOSE)
        for row in rows:
            if row["number"] == plan.transaction_number:
                return row["id"]
        raise Clarify("Please choose a row number from the displayed transactions.")
    if plan.reference == "ticket":
        if not state.get("ticket_transaction_id"):
            raise Clarify(CHOOSE)
        return state["ticket_transaction_id"]
    if plan.reference == "complaint" or (state.get("focus") == "complaint" and
            state.get("complaints") and (needs_target or plan.reference == "transaction")):
        return single_complaint(state)["transaction_id"]
    if needs_target or plan.reference == "transaction":
        if len(rows) != 1 or state.get("selection_count", len(rows)) != 1:
            page = (state.get("page") or {}).get("args", {})
            ranked_read = (len(rows) == 1 and page.get("order") in ("highest", "lowest")
                           and page.get("page") == page.get("limit") == 1 and not {"raise_complaint", "create_ticket"}.intersection(plan.tasks))
            if not ranked_read:
                raise Clarify(CHOOSE)
        return rows[0]["id"]
    return None


def model_context(state: AgentState) -> dict:
    """A small allowlist. No database identifiers, tool transcripts or raw account lists."""
    rows = state.get("selection", [])
    report = state.get("report") or {}
    context = dict(focus=state.get("focus"), merchant=state.get("merchant"),
                   transaction_rows=[r["number"] for r in rows], matches=state.get("selection_count"),
                   complaints=state.get("complaint_count"), ticket=bool(state.get("ticket")),
                   last_action=(state.get("last_action") or {}).get("name"))
    if state.get("focus") in ("complaint", "ticket"):
        context.pop("transaction_rows")
        context.pop("matches")
    elif len(rows) == 1 and state.get("selection_count") == 1:
        context["payment"] = {k: rows[0].get(k) for k in PAYMENT_FIELDS}
    if state.get("focus") == "card":
        context["cards"] = [{key: card[key] for key in ("network", "last4", "status")}
                            for card in state.get("cards", [])]
    page = state.get("page")
    if page:
        args = page["args"]
        scope = {k: v for k, v in (args.get("filters") or {}).items() if v is not None and v != []}
        scope.update({k: args[k] for k in ("date_from", "date_to") if args.get(k)})
        if args.get("card_selector"):
            scope["card"] = args["card_selector"]
        context["transaction_search"] = dict(filters=scope, count=page["count"], page=args["page"])
    if report:
        context["last_report"] = {k: v for k, v in report.items() if k != "filters" and v is not None}
        context["last_report"]["filters"] = {k: v for k, v in (report.get("filters") or {}).items()
                                             if v is not None and v != []}
    return {k: v for k, v in context.items() if v is not None and v != []}


def resolve_subject(plan, state, text):
    """Ground an implicit status/reference in the active object, preserving explicit subjects."""
    if "create_ticket" in plan.tasks:
        # The ticket is the output. Resolve "for it" against the current subject
        # even when the planner labels the reference with the output type.
        if state.get("focus") == "transaction" and re.search(
                r"\b(?:for|about|on|regarding) (?:it|this|that)(?:[.!?, ]*$| please\b| "
                r"(?:(?:failed|pending|debited) )?(?:transaction|payment|charge|debit)\b)", text):
            plan.reference = "transaction"
        return
    if "raise_complaint" in plan.tasks:
        # A new complaint targets a payment. An existing complaint is useful
        # only for its link to a payment, never as the payment itself.
        if plan.reference == "complaint" and (not state.get("complaints") or state.get("focus") == "transaction"):
            plan.reference = "transaction"
        return
    if plan.tasks not in (["get_transaction"], ["get_case_status"]):
        return
    if plan.detail not in ("status", "reference") and "get_case_status" not in plan.tasks:
        return
    if plan.transaction_id or re.search(r"\b(?:row|payment|transaction|charge|debit|purchase)s?\b|\d", text):
        return
    focus = state.get("focus")
    if re.search(r"\b(?:complaint|dispute)s?\b", text):
        focus = "complaint"
    elif re.search(r"\btickets?\b", text):
        focus = "ticket"
    if focus in ("complaint", "ticket"):
        plan.tasks, plan.reference = ["get_case_status"], focus
        plan.transaction_number = None
