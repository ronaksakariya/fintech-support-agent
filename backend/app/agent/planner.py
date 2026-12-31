"""Translate a bounded language-model plan into typed, account-free tool arguments."""
import logging
import re
from datetime import UTC, date, datetime
from typing import Literal
from uuid import UUID, uuid4

from langchain_core.utils.function_calling import convert_to_json_schema
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.agent.context import planner_messages
from app.agent.financials import Filters, Grouping, Order, clean, match_key, resolve_period
from app.agent.investigation import InvestigationKind
from app.agent.memory import PAGES, Clarify, case_args, resolve_subject, transaction_target
from app.agent.privacy import PAYMENT_CODE, RECORD_ID, mask_sensitive_text
from app.agent.prompts import SYSTEM_PROMPT
from app.agent.provider import RetryBudget, request_plan
from app.agent.state import AgentState
from app.agent.tools_read import ComplaintStatus, TicketStatus
from app.agent.tools_write import WRITE_TOOL_NAMES
from app.agent.write_intent import allowed_writes
from app.demo_bank import MERCHANTS

log = logging.getLogger(__name__)
Task = Literal["investigate_transactions", "list_tickets", "summarize_transactions", "get_case_status", "list_transactions", "list_complaints", "get_transaction", "get_account_balance", "list_cards",
               "get_financial_summary", "analyze_spending", "compare_periods", "search_policies",
               "block_card", "raise_complaint", "create_ticket", "help", "clarify", "refuse"]

CATEGORIES = [*MERCHANTS, "Rent", "Subscriptions", "Cash", "Income", "Transfers"]
ALIASES = {name.casefold(): name for name in CATEGORIES}
ALIASES.update({"food": "Food & Dining", "dining": "Food & Dining",
                "entertainment": "Entertainment & Cinema", "cinema": "Entertainment & Cinema",
                "movies": "Entertainment & Cinema",
                "health": "Healthcare", "transport": "Transportation", "subscription": "Subscriptions"})
DIRECT = {
    "refuse": "I can only help with your own Meridian account and Meridian policies.",
    "clarify": "Could you specify which payment, account detail or policy you want to check?",
    "help": "I can check your balance, compare spending, find payments, explain policies, show your complaints and tickets and help with cards.",
}

DATE_MENTION = re.compile(
    r"\b(?:today|yesterday|overnight|last night|this morning|"
    r"(?:last|past|previous|this|current)\s+(?:\w+\s+){0,2}(?:days?|weeks?|weekend|months?|years?|quarters?)|"
    r"(?:days?|weeks?|months?|years?) ago|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    r"jan(?:uary)?|feb(?:ruary)?|march|apr(?:il)?|(?:in|on|from|since) may|may \d{1,2}|"
    r"june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b"
    r"|\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2})\b"
)

CARD_BLOCKING_HOW_TO = re.compile(
    r"(?:please )?(?:how (?:(?:do|can|should) i|to)|what are the steps to|(?:show|tell) me how to) "
    r"block (?:(?:my|a|the) )?(?:(?:debit|credit|visa|mastercard|lost|stolen) ){0,2}card"
    r"(?: in (?:the app|(?:the )?(?:meridian|demopay)(?: app)?))?[.!?]*"
)


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tasks: list[Task] = Field(min_length=1, max_length=10)
    filters: Filters = Field(default_factory=Filters)
    reference: Literal["report", "merchant", "categories", "transaction", "page", "complaint", "ticket", "card"] | None = None
    detail: Literal["merchant", "amount", "date", "status", "category", "payment_method", "reference"] | None = None
    period: str = "all"
    investigation_kind: InvestigationKind | None = None
    baseline: str | None = None
    cash_flow: bool = False
    income_share: bool = False
    group_by: Grouping | None = None
    top: int | None = Field(default=None, ge=1, le=500)
    order: Order = "newest"
    page: int = Field(default=1, ge=1, le=10000)
    limit: int = Field(default=10, ge=1, le=10)
    policy_query: str | None = None
    transaction_id: UUID | None = None
    transaction_number: int | None = None
    card_selector: str | None = None
    complaint_status: ComplaintStatus | None = None
    ticket_status: TicketStatus | None = None


def planner_schema() -> dict:
    # Strict Groq schemas require all properties, even nullable values. Keep the
    # local bounds in Pydantic so the wire schema uses only supported keywords.
    schema = convert_to_json_schema(Plan, strict=True)

    def strict(node):
        for key in ("default", "minimum", "maximum", "minItems", "maxItems", "format"):
            node.pop(key, None)
        if "properties" in node:
            node["required"] = list(node["properties"])
            node["additionalProperties"] = False
            for prop in node["properties"].values():
                strict(prop)
        for option in node.get("anyOf", []):
            strict(option)

    strict(schema)
    return schema


def tool_call(name: str, **args) -> dict:
    return {"name": name, "args": args, "id": uuid4().hex}


def page_request(text: str, state: AgentState) -> dict | None:
    """Only an explicit navigation command or an immediate page offer can reuse a cursor."""
    text = clean(text).casefold().strip(" .!?")
    explicit = re.fullmatch(
        r"(?:(?:can|could|would) you )?(?:please )?(?:(?:show|give|list|load)(?: me)? )?(?:the )?"
        r"(next|previous|prev)(?: (?:ten|\d+))?(?: page of)?"
        r"(?: (transactions?|trans|txns?|payments?|complaints?|tickets?|items?|page))?(?:,? please)?",
        text,
    )
    if not explicit and not (state.get("offered_next") and text in {"yes", "y", "sure"}):
        return None
    subject = explicit[2] if explicit else None
    task = state.get("last_list", "list_transactions")
    if subject and subject.startswith("complaint"):
        task = "list_complaints"
    elif subject and subject.startswith("ticket"):
        task = "list_tickets"
    elif subject and subject.startswith(("trans", "txn", "payment")):
        task = "list_transactions"
    return continuation(state, -1 if explicit and explicit[1] != "next" else 1, task)


def finding_request(text: str, state: AgentState) -> dict | None:
    """Opening a numbered finding is navigation within a verified, read-only result."""
    if state.get("focus") != "transaction" or not state.get("investigation_rows"):
        return None
    match = re.fullmatch(
        r"(?:please )?(?:show(?: me)?|open|view)(?: details (?:of|for))? (?:the )?"
        r"(?:row (\d{1,4})|(first|second|third|fourth|fifth) (?:one|row|payment|transaction))[.!?]*",
        clean(text).casefold(),
    )
    if not match:
        return None
    number = int(match[1]) if match[1] else ("first", "second", "third", "fourth", "fifth").index(match[2]) + 1
    row = next((row for row in state.get("selection", []) if row["number"] == number), None)
    if row is None:
        raise Clarify("Please choose a row from the investigation results.")
    return {"reads": [tool_call("get_transaction", transaction_id=row["id"])], "writes": []}


def continuation(state: AgentState, step: int, task: str) -> dict:
    noun = task.removeprefix("list_")
    page = state.get(PAGES[task])
    if not page:
        if task != "list_transactions":
            raise Clarify(f"Ask to see your {noun} first.")
        raise Clarify("Which transactions should I list first?")
    args = page["args"].copy()
    args["page"] += step
    if args["page"] < 1:
        raise Clarify("You’re already on the first page.")
    if (args["page"] - 1) * args["limit"] >= page["count"]:
        raise Clarify(f"There are no more matching {noun}.")
    return {"reads": [tool_call(task, **args)], "writes": []}


def canonical(names: list[str]) -> list[str]:
    try:
        return list(dict.fromkeys(ALIASES[clean(name).casefold()] for name in names))
    except KeyError as exc:
        raise Clarify("I couldn’t match that category. Please use a category from your transactions.") from exc


def named_categories(text: str) -> tuple[list[str], list[str]]:
    included, excluded = [], []
    for key, name in ALIASES.items():
        if name in ("Other", "Income", "Transfers", "Cash"):
            continue
        if re.search(rf"\b(?:exclude|excluding|without|except)\s+{re.escape(key)}\b", text):
            excluded.append(name)
        elif re.search(rf"\b{re.escape(key)}\b", text):
            included.append(name)
    return list(dict.fromkeys(c for c in included if c not in excluded)), list(dict.fromkeys(excluded))


def complete_scope(plan: Plan, text: str, state: AgentState) -> Filters:
    f = plan.filters.model_copy(deep=True)
    report = state.get("report") or {}
    previous = report.get("filters") or {}
    analytics = {"analyze_spending", "compare_periods"}.intersection(plan.tasks)
    if analytics and plan.reference == "report":
        if not report:
            raise Clarify("Which spending report should I use?")
        f = Filters.model_validate({**previous, **f.model_dump(exclude_defaults=True)})
        plan.group_by = plan.group_by or report.get("group_by")
        plan.top = plan.top or report.get("top")
        plan.income_share |= bool(report.get("income_share"))
    if analytics and (plan.reference == "merchant" or re.search(r"\b(?:spend|spent|pay|paid) there\b", text)):
        merchant = state.get("merchant", report.get("merchant"))
        if not merchant:
            raise Clarify("Which merchant do you mean?")
        f.merchants = [merchant]
    f.merchants = list(dict.fromkeys(clean(m) for m in f.merchants))
    if {"analyze_spending", "compare_periods"}.intersection(plan.tasks):
        named, excluded = named_categories(text)
        # "Both categories" can refer to names in the current question. Only
        # consult the checkpoint when the customer actually left names out.
        if named and not f.merchants:
            f.categories = named
            f.exclude_categories = [c for c in canonical(f.exclude_categories) if c not in named]
        elif not named and not excluded and (plan.reference == "categories" or
                (re.search(r"\bboth\b", text) and not f.methods and not f.merchants)):
            f.categories = previous.get("categories") or f.categories
            if not f.categories and plan.reference == "categories":
                raise Clarify("Which categories would you like me to compare?")
        if excluded:
            f.categories = [name for name in canonical(f.categories) if name not in excluded]
            f.exclude_categories = [*f.exclude_categories, *excluded]
        if re.search(r"\bupi\b", text) and re.search(r"\bcards?\b", text):
            f.methods = list(dict.fromkeys([*f.methods, "UPI", "card"]))
        if len(f.categories) >= 2:
            plan.group_by, plan.top = "category", None
        elif len(f.methods) >= 2:
            plan.group_by, plan.top = "payment_method", None
        if f.direction == "credit" or f.status not in (None, "success") or f.transaction_type not in (None, "purchase"):
            raise Clarify("Spending covers completed purchases. Should I list the other transactions instead?")
    f.categories = canonical(f.categories)
    f.exclude_categories = canonical(f.exclude_categories)
    return Filters.model_validate(f.model_dump())


def transaction_summary(plan: Plan, state: AgentState, text: str, today: date) -> dict | None:
    """Re-run the scoped read for full-match statistics, without advancing its cursor."""
    requested = "summarize_transactions" in plan.tasks
    page = state.get("page")
    if not requested:
        # Some models label a plural amount question as a single payment detail.
        if not (page and state.get("focus") == "transaction" and state.get("selection_count", 0) > 1
                and plan.tasks == ["get_transaction"] and plan.detail == "amount"
                and re.search(r"\b(amount|total|average|sum)\b", text)
                and not re.search(r"\b(that|one|it|payment|transaction|row|first|last)\b|\d", text)):
            return None
    if not page or len(plan.tasks) != 1 or plan.transaction_number is not None or plan.transaction_id:
        raise Clarify("Which transaction list would you like me to summarize?")
    args = page["args"].copy()
    if plan.period != "all":
        requested_dates = resolve_period(plan.period, today)
        if requested_dates != (args.get("date_from"), args.get("date_to")):
            raise Clarify("That period differs from your search. Please list the transactions for that period first.")
    prior = args.get("filters") or {}
    for key, value in plan.filters.model_dump(exclude_defaults=True).items():
        match = value == prior.get(key)
        if key == "merchants":
            match = {match_key(m) for m in value} == {match_key(m) for m in prior.get(key, [])}
        if not match:
            raise Clarify("Please list the new matching transactions first so I can total the right set.")
    return dict(reads=[tool_call("list_transactions", **args)], writes=[], summary_only=True,
                detail="statistics")


def resolve_case_intent(plan: Plan, text: str) -> None:
    """Keep list requests read-only and distinguish explicitly named case types."""
    kinds = [kind for kind in ("ticket", "complaint") if re.search(rf"\b{kind}s?\b", text)]
    if len(kinds) != 1:
        return
    kind = kinds[0]
    if "get_case_status" in plan.tasks or (RECORD_ID.search(text) and
            not re.search(r"\b(?:transaction|payment)\b", text) and
            set(plan.tasks) <= {"list_tickets", "list_complaints", "get_transaction"}):
        plan.reference = kind
        if len(plan.tasks) == 1:
            plan.tasks = ["get_case_status"]
    elif {"list_tickets", "list_complaints"}.intersection(plan.tasks):
        plan.tasks = [f"list_{kind}s" if t in ("list_tickets", "list_complaints") else t
                      for t in plan.tasks if t not in ("create_ticket", "raise_complaint")]


def card_filter(plan: Plan, text: str) -> str | None:
    """Only allow a card selector provided by the visitor for a transaction search."""
    if "list_transactions" not in plan.tasks or "block_card" in plan.tasks:
        return None
    masked = PAYMENT_CODE.sub("", RECORD_ID.sub("", text))
    explicit = re.findall(r"\b(?:card|visa|mastercard)\s+(?:ending\s+(?:in\s+)?)?(?:in\s+)?[•*]*\s*(\d{4})\b",
                          masked)
    if explicit:
        if len(set(explicit)) != 1:
            raise Clarify("Please choose one card by its last four digits.")
        return explicit[0]
    if plan.card_selector:
        selector = plan.card_selector.strip().casefold()
        if not (re.fullmatch(r"\d{4}|visa|mastercard", selector) and
                re.search(rf"\b{selector}\b", masked)):
            raise Clarify("Please specify the last four digits of the card to search.")
        return selector
    return None


def card_choice(state: AgentState, text: str) -> dict | None:
    if not state.get("awaiting_card_choice"):
        return None
    number = text.strip(" .!?")
    if not re.fullmatch(r"\d{4}", number):
        return None
    matches = [card for card in state.get("cards", []) if card["last4"] == number]
    return matches[0] if len(matches) == 1 else None


def prepare(plan: Plan, question: str, state: AgentState, today: date) -> dict:
    text = clean(question).casefold()
    if "refuse" in plan.tasks:
        raise Clarify(DIRECT["refuse"])
    supported = allowed_writes(question, (state.get("last_action") or {}).get("name"), state.get("focus"))
    selected_card = card_choice(state, text)
    if selected_card:
        supported.add("block_card")
        plan.card_selector = selected_card["last4"]
    plan.tasks = [task for task in plan.tasks if task not in WRITE_TOOL_NAMES or task in supported]
    if not plan.tasks:
        raise Clarify("I couldn’t verify an action request. Tell me what you’d like to check or change.")
    if any(task in DIRECT for task in plan.tasks):
        raise Clarify(DIRECT["help" if plan.tasks == ["help"] else "clarify"])
    if summary := transaction_summary(plan, state, text, today):
        return summary
    resolve_case_intent(plan, text)
    resolve_subject(plan, state, text)
    # Navigation was handled by page_request before planning. A model can
    # misread a repeated list request as the next page, even after a write.
    page = plan.page if re.search(r"\bpage\b", text) else 1
    if {"compare_periods", "analyze_spending"}.intersection(plan.tasks):
        if "last month" in text and "this month" in text and not plan.baseline:
            plan.baseline, plan.period = "last_month", "this_month"
    f = complete_scope(plan, text, state)
    period = resolve_period(plan.period, today)
    dates = dict(date_from=period[0], date_to=period[1])
    report = state.get("report") or {}
    if (plan.reference == "report" and plan.period == "all" and "date_from" in report
            and "analyze_spending" in plan.tasks and not re.search(r"\b(all|ever|lifetime)\b", text)):
        dates = {key: report[key] for key in dates}
    tasks = list(dict.fromkeys(plan.tasks))
    # Do not let the previous policy turn attach an unrelated lookup to the
    # current account request. Standalone policy questions still use retrieval.
    guidance = re.search(
        r"\b(polic(?:y|ies)|sources?|citations?|cite|rules?|guidance|explain|how (?:long|soon|do|can)|"
        r"when (?:will|can|should|do)|what (?:if|should)|timeline|timeframe|wait|business days?|"
        r"limits?|fees?|deadline|charged twice|duplicate charges?)\b", text,
    )
    if "search_policies" in tasks and len(tasks) > 1 and not guidance:
        tasks.remove("search_policies")
    if "list_complaints" in tasks and "raise_complaint" in tasks:
        tasks.remove("raise_complaint")
    if "investigate_transactions" in tasks:
        # A request to investigate and optionally dispute first displays the evidence.
        # Choose one of the verified payments on a subsequent turn.
        tasks = [t for t in tasks if t not in WRITE_TOOL_NAMES and t not in ("get_transaction", "list_transactions")]
        if re.search(r"\b(polic(?:y|ies)|sources?|citations?|dispute rules?)\b", text) and "search_policies" not in tasks:
            tasks.append("search_policies")
        # Keep flagged rows as the active selection after a combined spending report.
        tasks.remove("investigate_transactions")
        tasks.append("investigate_transactions")
        if "search_policies" in tasks and plan.investigation_kind != "unusual":
            plan.policy_query = "Suspected duplicate payments same merchant same amount within 10 minutes dispute"
    writes = [tool_call(t) for t in tasks if t in WRITE_TOOL_NAMES]
    if "block_card" in tasks and "list_cards" not in tasks:
        tasks.append("list_cards")
    if "compare_periods" in tasks and not plan.baseline:
        if plan.period == "this_month":
            plan.baseline = "last_month"
        else:
            raise Clarify("Which two periods should I compare?")
    if "analyze_spending" in tasks and plan.baseline:
        tasks.remove("analyze_spending")
        if "compare_periods" not in tasks:
            tasks.append("compare_periods")
    failed_debit = "failed" in text and re.search(r"deduct|debit|taken", text)
    if failed_debit and "search_policies" in tasks and re.search(r"\b(find|show|list|check)\b", text):
        if "list_transactions" not in tasks:
            tasks.append("list_transactions")
    payment_reference = bool(PAYMENT_CODE.search(text) or RECORD_ID.search(text) or re.search(r"\btx-", text))
    linked = (plan.reference == "transaction" or plan.transaction_number is not None
              or plan.transaction_id is not None or payment_reference)
    ticket_payment = "create_ticket" in tasks and (
        linked or plan.reference == "complaint" or "get_transaction" in tasks or
        bool(re.search(r"\b(?:payment|transaction|charge|debit)\b(?! (?:policy|policies|limits?|rules?))", text))
    )
    needs_tx = ticket_payment or {"get_transaction", "list_transactions", "raise_complaint"}.intersection(tasks)
    if needs_tx and re.search(r"\b(polic(?:y|ies)|sources?|citations?|when will|how long)\b", text):
        if "search_policies" not in tasks:
            tasks.append("search_policies")
    if needs_tx and failed_debit:
        f.status, f.debited = "failed", True
        # Asking when a refund will arrive does not date the original charge.
        if not DATE_MENTION.search(text):
            period = (None, None)
            dates = dict(date_from=None, date_to=None)
    tx_id = None
    if needs_tx:
        detail = "get_transaction" in tasks and "list_transactions" not in tasks
        if detail and plan.reference == "merchant":
            plan.detail = plan.detail or "merchant"
        if (detail and plan.detail == "merchant" and state.get("focus") == "transaction"
                and len(state.get("selection", [])) > 1 and state.get("merchant")
                and not writes and len(tasks) == 1 and not plan.transaction_id and not plan.transaction_number):
            # Every row in the complete verified result has the same merchant.
            raise Clarify(f"The merchant was **{state['merchant']}**.")
        missing_target = (detail or ticket_payment or "raise_complaint" in tasks) and f == Filters() and not any(period)
        tx_id = transaction_target(plan, text, state, needs_target=missing_target)
    if needs_tx and tx_id and ("raise_complaint" in tasks or ticket_payment):
        expected_status = re.search(r"\b(failed|pending|reversed)\b", text)
        if expected_status:
            f.status = expected_status[1]
    if needs_tx and tx_id:
        tasks = [t for t in tasks if t != "list_transactions"]
        if "get_transaction" not in tasks:
            tasks.append("get_transaction")
    elif needs_tx:
        tasks = [t for t in tasks if t != "get_transaction"]
        if "list_transactions" not in tasks:
            tasks.append("list_transactions")
    if "search_policies" in tasks and f.status == "failed" and f.debited:
        plan.policy_query = "Failed payments that were debited, reversal window and when the money is returned"
    reads = []
    for task in tasks:
        if task in WRITE_TOOL_NAMES:
            continue
        args = {}
        if task == "investigate_transactions":
            args = dict(kind=plan.investigation_kind or "both", filters=f.model_dump(), **dates)
        elif task == "get_transaction":
            args = {"transaction_id": str(tx_id)}
        elif task == "get_case_status":
            args = case_args(plan.reference, state, text)
        elif task == "list_transactions":
            args = dict(**dates, filters=f.model_dump(), order=plan.order, page=page, limit=plan.limit)
            if selector := card_filter(plan, text):
                args["card_selector"] = selector
        elif task == "list_complaints":
            args = dict(status=plan.complaint_status, page=page, limit=plan.limit, merchants=f.merchants, **dates)
            if linked:
                args["transaction_id"] = transaction_target(plan, text, state, needs_target=True)
        elif task == "list_tickets":
            args = dict(status=plan.ticket_status, page=page, limit=plan.limit)
        elif task == "get_financial_summary":
            args = dates
        elif task == "analyze_spending":
            args = dict(**dates, filters=f.model_dump(), group_by=plan.group_by, top=plan.top,
                        income_share=plan.income_share)
        elif task == "compare_periods":
            baseline = resolve_period(plan.baseline, today)
            if not all(baseline + period) or baseline[1] >= period[0]:
                raise Clarify("Please specify two distinct, non-overlapping periods to compare.")
            args = dict(earlier=baseline, later=period, group_by=plan.group_by,
                        filters=None if plan.cash_flow and f == Filters() and not plan.group_by else f.model_dump())
        elif task == "search_policies":
            args = {"query": (plan.policy_query or question)[:400]}
        reads.append(tool_call(task, **args))
    result = {"reads": reads, "writes": writes, "selector": plan.card_selector, "detail": plan.detail,
              "target_filters": f.model_dump(exclude_defaults=True), "ticket_payment": ticket_payment,
              "question": question}
    if selected_card and "block_card" in tasks:
        result["expected_card_id"] = selected_card["card_id"]
    if "block_card" in tasks and (plan.reference == "card" or state.get("focus") == "card"):
        if not re.search(r"\b(?:\d{4}|visa|mastercard)\b", text) and "cards" in state:
            result["shown_cards"] = state["cards"]
    return result


async def propose(planner, state: AgentState) -> dict:
    question = mask_sensitive_text(str(state["messages"][-1].content))
    if "[REDACTED]" in question or "[CARD NUMBER REDACTED]" in question:
        raise Clarify("Please never share card numbers, passwords, OTPs, PINs or CVVs. Ask again without those details.")
    if CARD_BLOCKING_HOW_TO.fullmatch(clean(question).casefold()):
        return {
            "reads": [tool_call("search_policies", query="Blocking a card confirm a block request selected card",
                                section_title="Blocking a card")],
            "writes": [],
            "detail": "card_blocking_steps",
        }
    if finding := finding_request(question, state):
        return finding
    if page := page_request(question, state):
        return page
    today = datetime.now(UTC).date()
    prompt = SYSTEM_PROMPT.format(categories=", ".join(CATEGORIES))
    schema = planner_schema()
    budget = RetryBudget()
    permitted_repairs = set()
    for attempt in range(2):
        messages = planner_messages(state, prompt, question, today, schema)
        parsed = await request_plan(planner, messages, budget)
        try:
            plan = Plan.model_validate(parsed)
            if "refuse" in plan.tasks:
                raise Clarify(DIRECT["refuse"])
            actions = WRITE_TOOL_NAMES.intersection(plan.tasks)
            if attempt and actions - permitted_repairs:
                raise Clarify("I couldn’t verify that action. Please retry with an explicit request.")
            card_request = card_choice(state, clean(question)) or (state.get("focus") == "card" and re.fullmatch(
                r"(?:please )?block (?:that|it|this)(?: card)?[.!?]*", clean(question), re.I))
            if "clarify" in plan.tasks and (card_request or state.get("focus") in (
                    "transaction", "ticket", "complaint", "report")):
                if attempt:
                    if card_request:
                        raise Clarify("Which card should I block? Please give only its last four digits.")
                    raise Clarify("Please specify a payment row, a complaint, or the report you mean.")
                if card_request:
                    permitted_repairs.add("block_card")
                last = (state.get("last_action") or {}).get("name")
                if last and re.search(r"\b(again|repeat|retry)\b", question, re.I):
                    permitted_repairs.add(last)
                reason = "Check whether the current focus resolves the question. If ambiguous keep clarify."
            else:
                permitted_repairs = actions
                prepared = prepare(plan, question, state, today)
                log.info("planner_valid tasks=%s repair=%s", ",".join(plan.tasks), bool(attempt))
                return prepared
        except Clarify:
            raise
        except ValidationError as exc:
            if any(e["type"] == "extra_forbidden" for e in exc.errors()):
                log.warning("planner_rejected extra_field")
                raise Clarify(DIRECT["clarify"]) from None
            reason = "Correct the structure and use only valid values and defaults."
        except (ValueError, OverflowError):
            reason = "Correct invalid dates or amounts without changing what was asked."
        if not attempt:
            log.info("planner_repair")
            prompt += "\nOne correction. " + reason
    log.warning("planner_invalid")
    raise Clarify("I couldn’t interpret the request reliably. Please retry with one question.")
