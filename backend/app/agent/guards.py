import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.privacy import mask_sensitive_text
from app.agent.replies import money
from app.db import SessionLocal
from app.models import AuditLog, Card, Complaint, ConfirmationReceipt, Ticket, Transaction

MAX_REASON_LENGTH = 500
NOT_FOUND_MESSAGE = "That record was not found for this account."


@dataclass(frozen=True)
class ActionCheck:
    ok: bool
    code: str
    message: str
    confirmation_text: str | None = None
    record_id: UUID | None = None


@dataclass(frozen=True)
class ActionResult:
    ok: bool
    code: str
    message: str
    record_id: UUID | None = None


def _parse_id(raw: Any) -> UUID | None:
    try:
        return UUID(str(raw))
    except (TypeError, ValueError, AttributeError):
        return None


def scoped_ticket_thread(user_id: UUID, thread_id: str) -> str:
    """Namespace ticket thread IDs so the global unique index is user-scoped."""
    prefix = f"{user_id}:"
    return thread_id if thread_id.startswith(prefix) else f"{prefix}{thread_id}"


def _safe_args(args: Any) -> dict[str, Any]:
    if not isinstance(args, dict):
        return {"invalid_args": True}
    safe = {
        key: mask_sensitive_text(value) if isinstance(value, str) else value
        for key, value in args.items() if isinstance(value, (str, int, float, bool, type(None)))
    }
    reason = safe.get("reason")
    if isinstance(reason, str) and len(reason) > MAX_REASON_LENGTH:
        safe["reason_length"] = len(reason)
        safe["reason"] = reason[:MAX_REASON_LENGTH]
    return safe


async def _audit(
    session: AsyncSession,
    *,
    user_id: UUID,
    thread_id: str,
    action: str,
    args: dict[str, Any],
    result: str,
) -> None:
    session.add(
        AuditLog(
            id=uuid4(),
            user_id=user_id,
            thread_id=thread_id,
            action=action,
            args=_safe_args(args),
            result=result[:500],
        )
    )


def _invalid_reason(reason: Any) -> ActionCheck | None:
    if not isinstance(reason, str) or not reason.strip():
        return ActionCheck(False, "INVALID_REASON", "Please provide a reason for this request.")
    if len(reason) > MAX_REASON_LENGTH:
        return ActionCheck(
            False,
            "REASON_TOO_LONG",
            f"Reason must be at most {MAX_REASON_LENGTH} characters.",
        )
    return None


async def _inspect_action(
    session: AsyncSession,
    *,
    action: str,
    args: dict[str, Any],
    user_id: UUID,
    thread_id: str,
    lock: bool,
) -> ActionCheck:
    if action == "block_card":
        card_id = _parse_id(args.get("card_id"))
        if card_id is None:
            return ActionCheck(False, "NOT_FOUND", NOT_FOUND_MESSAGE)
        statement = select(Card).where(Card.id == card_id, Card.user_id == user_id)
        if lock:
            statement = statement.with_for_update()
        card = await session.scalar(statement)
        if card is None:
            return ActionCheck(False, "NOT_FOUND", NOT_FOUND_MESSAGE)
        if card.status == "blocked":
            return ActionCheck(False, "ALREADY_BLOCKED", "That card is already blocked.", record_id=card.id)
        return ActionCheck(
            True,
            "READY",
            "Card is eligible to be blocked.",
            f"Block your {card.network} card ending {card.last4}?",
            card.id,
        )

    if action == "raise_complaint":
        transaction_id = _parse_id(args.get("transaction_id"))
        if transaction_id is None:
            return ActionCheck(False, "NOT_FOUND", NOT_FOUND_MESSAGE)
        statement = select(Transaction).where(
            Transaction.id == transaction_id,
            Transaction.user_id == user_id,
        )
        if lock:
            statement = statement.with_for_update()
        transaction = await session.scalar(statement)
        if transaction is None:
            return ActionCheck(False, "NOT_FOUND", NOT_FOUND_MESSAGE)
        if transaction.status == "pending":
            return ActionCheck(False, "PENDING", "This payment is still pending. Please wait for it to settle before raising a complaint.", record_id=transaction.id)
        if transaction.status == "reversed":
            return ActionCheck(
                False,
                "ALREADY_REVERSED",
                "A complaint cannot be raised for a transaction that is already reversed.",
                record_id=transaction.id,
            )
        existing = await session.scalar(
            select(Complaint).where(
                Complaint.transaction_id == transaction.id,
                Complaint.status == "open",
            )
        )
        if existing is not None:
            return ActionCheck(
                False,
                "OPEN_COMPLAINT_EXISTS",
                "An open complaint already exists for this transaction.",
                record_id=existing.id,
            )
        reason_check = _invalid_reason(args.get("reason"))
        if reason_check is not None:
            return reason_check
        amount_rupees = transaction.amount_minor / 100
        day = transaction.created_at.strftime("%d %b %Y")
        return ActionCheck(
            True,
            "READY",
            "Transaction is eligible for a complaint.",
            f"Raise a complaint about your {transaction.merchant} payment of Rs {amount_rupees:.2f} on {day}? Payment reference {transaction.reference_code}",
            transaction.id,
        )

    if action == "create_ticket":
        ticket_thread_id = scoped_ticket_thread(user_id, thread_id)
        if len(ticket_thread_id) > 128:
            return ActionCheck(False, "INVALID_THREAD_ID", "This conversation ID is too long for a ticket.")
        existing = await session.scalar(
            select(Ticket).where(
                Ticket.user_id == user_id,
                Ticket.thread_id == ticket_thread_id,
                Ticket.status == "open",
            )
        )
        if existing is not None:
            return ActionCheck(
                False,
                "OPEN_TICKET_EXISTS",
                "An open support ticket already exists for this conversation.",
                record_id=existing.id,
            )
        reason_check = _invalid_reason(args.get("reason"))
        if reason_check is not None:
            return reason_check
        payment_id = None
        confirmation = "Create a support ticket for this conversation?"
        if args.get("transaction_id") is not None:
            payment_id = _parse_id(args["transaction_id"])
            if payment_id is None:
                return ActionCheck(False, "NOT_FOUND", NOT_FOUND_MESSAGE)
            lookup = select(Transaction).where(Transaction.id == payment_id, Transaction.user_id == user_id)
            payment = await session.scalar(lookup.with_for_update() if lock else lookup)
            if payment is None:
                return ActionCheck(False, "NOT_FOUND", NOT_FOUND_MESSAGE)
            status = payment.status + (" (debited)" if payment.status == "failed" and payment.debited else "")
            day = payment.created_at.astimezone(UTC).date()
            confirmation = (f"Create a support ticket for {payment.merchant}, {money(payment.amount_minor)} "
                            f"on {day} UTC, {status}? Payment reference {payment.reference_code}")
        return ActionCheck(True, "READY", "Ticket is ready to be created.", confirmation, payment_id)

    return ActionCheck(False, "INVALID_ACTION", "This action is not available.")


async def preflight_action(
    action: str, args: dict[str, Any], *, user_id: UUID, thread_id: str
) -> ActionCheck:
    async with SessionLocal() as session:
        async with session.begin():
            check = await _inspect_action(
                session,
                action=action,
                args=args,
                user_id=user_id,
                thread_id=thread_id,
                lock=False,
            )
            if not check.ok:
                await _audit(
                    session,
                    user_id=user_id,
                    thread_id=thread_id,
                    action=action,
                    args=args,
                    result=check.code,
                )
            return check


async def record_extra_write_rejections(
    calls: list[dict[str, Any]], *, user_id: UUID, thread_id: str
) -> None:
    async with SessionLocal() as session:
        async with session.begin():
            for call in calls:
                await _audit(
                    session,
                    user_id=user_id,
                    thread_id=thread_id,
                    action=str(call.get("name", "unknown")),
                    args=call.get("args", {}),
                    result="TOO_MANY_WRITES",
                )


async def _apply_action(
    session: AsyncSession,
    *,
    action: str,
    args: dict[str, Any],
    user_id: UUID,
    thread_id: str,
) -> ActionResult:
    check = await _inspect_action(
        session,
        action=action,
        args=args,
        user_id=user_id,
        thread_id=thread_id,
        lock=True,
    )
    if not check.ok:
        await _audit(
            session,
            user_id=user_id,
            thread_id=thread_id,
            action=action,
            args=args,
            result=check.code,
        )
        return ActionResult(False, check.code, check.message, check.record_id)

    if action == "block_card":
        card = await session.scalar(
            select(Card).where(Card.id == check.record_id, Card.user_id == user_id).with_for_update()
        )
        if card is None:
            result = ActionResult(False, "NOT_FOUND", NOT_FOUND_MESSAGE)
        else:
            card.status = "blocked"
            card.blocked_at = datetime.now(UTC)
            result = ActionResult(True, "APPLIED", "Card blocked.", card.id)
    elif action == "raise_complaint":
        transaction_id = check.record_id
        complaint = Complaint(
            id=uuid4(),
            user_id=user_id,
            transaction_id=transaction_id,
            reason=args["reason"].strip(),
            status="open",
        )
        session.add(complaint)
        await session.flush()
        result = ActionResult(True, "APPLIED", "Complaint raised.", complaint.id)
    else:
        ticket = Ticket(
            id=uuid4(),
            transaction_id=check.record_id,
            user_id=user_id,
            thread_id=scoped_ticket_thread(user_id, thread_id),
            reason=args["reason"].strip(),
            status="open",
        )
        session.add(ticket)
        await session.flush()
        result = ActionResult(True, "APPLIED", "Support ticket created.", ticket.id)

    await _audit(
        session,
        user_id=user_id,
        thread_id=thread_id,
        action=action,
        args=args,
        result=f"{result.code}:{result.record_id or ''}",
    )
    return result


async def execute_action(
    action: str, args: dict[str, Any], *, user_id: UUID, thread_id: str
) -> ActionResult:
    try:
        async with SessionLocal() as session:
            async with session.begin():
                return await _apply_action(
                    session,
                    action=action,
                    args=args,
                    user_id=user_id,
                    thread_id=thread_id,
                )
    except IntegrityError:
        if action != "create_ticket":
            raise
        existing = await find_open_ticket(user_id=user_id, thread_id=thread_id)
        async with SessionLocal() as session:
            async with session.begin():
                await _audit(
                    session,
                    user_id=user_id,
                    thread_id=thread_id,
                    action=action,
                    args=args,
                    result="OPEN_TICKET_EXISTS",
                )
        if existing is not None:
            return ActionResult(
                False,
                "OPEN_TICKET_EXISTS",
                "An open support ticket already exists for this conversation.",
                existing.id,
            )
        return ActionResult(False, "WRITE_CONFLICT", "The ticket could not be created safely.")


async def find_open_ticket(*, user_id: UUID, thread_id: str) -> Ticket | None:
    ticket_thread_id = scoped_ticket_thread(user_id, thread_id)
    async with SessionLocal() as session:
        return await session.scalar(
            select(Ticket).where(
                Ticket.user_id == user_id,
                Ticket.thread_id == ticket_thread_id,
                Ticket.status == "open",
            )
        )


async def _apply_decline(
    session: AsyncSession, action: str, args: dict[str, Any], *, user_id: UUID, thread_id: str
) -> ActionResult:
    await _audit(session, user_id=user_id, thread_id=thread_id, action=action, args=args, result="DECLINED")
    return ActionResult(False, "DECLINED", "The customer declined this action.")


async def decline_action(
    action: str, args: dict[str, Any], *, user_id: UUID, thread_id: str
) -> ActionResult:
    async with SessionLocal() as session:
        async with session.begin():
            return await _apply_decline(session, action, args, user_id=user_id, thread_id=thread_id)


def _receipt_query(*, confirmation_id: UUID, user_id: UUID, thread_id: str):
    return select(ConfirmationReceipt).where(
        ConfirmationReceipt.id == confirmation_id, ConfirmationReceipt.user_id == user_id,
        ConfirmationReceipt.thread_id == thread_id,
    )


async def confirmation_receipt(*, confirmation_id: UUID, user_id: UUID, thread_id: str) -> ConfirmationReceipt | None:
    async with SessionLocal() as session:
        return await session.scalar(_receipt_query(
            confirmation_id=confirmation_id, user_id=user_id, thread_id=thread_id))


def receipt_result(receipt: ConfirmationReceipt) -> ActionResult:
    data = receipt.outcome
    return ActionResult(data["ok"], data["code"], data["message"], _parse_id(data["record_id"]))


def action_result_text(action: str, result: ActionResult) -> str:
    if result.code == "DECLINED":
        return "Cancelled. No changes were made."
    if action == "block_card":
        return "Your card is now blocked." if result.ok else result.message
    if result.record_id and result.code in ("APPLIED", "OPEN_COMPLAINT_EXISTS", "OPEN_TICKET_EXISTS"):
        return f"{result.message} Reference {result.record_id}"
    return result.message


async def finalize_confirmation(
    action: str, args: dict[str, Any], *, user_id: UUID, thread_id: str, confirmation_id: UUID, approved: bool,
) -> ActionResult:
    """Persist the outcome and its account effects in the same transaction."""
    scope = dict(confirmation_id=confirmation_id, user_id=user_id, thread_id=thread_id)
    try:
        async with SessionLocal() as session:
            async with session.begin():
                if saved := await session.scalar(_receipt_query(**scope)):
                    return receipt_result(saved)
                if approved:
                    # Keep the existing ticket conflict handling if two independent
                    # confirmations try to create an open ticket in the same thread.
                    try:
                        async with session.begin_nested():
                            result = await _apply_action(session, action=action, args=args,
                                                         user_id=user_id, thread_id=thread_id)
                    except IntegrityError:
                        if action != "create_ticket":
                            raise
                        check = await _inspect_action(session, action=action, args=args,
                                                      user_id=user_id, thread_id=thread_id, lock=True)
                        if check.code != "OPEN_TICKET_EXISTS":
                            raise
                        result = ActionResult(False, check.code, check.message, check.record_id)
                        await _audit(session, user_id=user_id, thread_id=thread_id,
                                     action=action, args=args, result=result.code)
                else:
                    result = await _apply_decline(session, action, args, user_id=user_id, thread_id=thread_id)
                session.add(ConfirmationReceipt(id=confirmation_id, user_id=user_id, thread_id=thread_id,
                                                action=action, approved=approved, outcome=_result_data(result)))
        return result
    except IntegrityError:
        # A concurrent replay can lose the unique ID race. Its transaction
        # rolled back, including any changes to the account and audit log.
        if saved := await confirmation_receipt(**scope):
            return receipt_result(saved)
        raise


def _result_data(result: ActionResult) -> dict[str, Any]:
    return {
        "ok": result.ok,
        "code": result.code,
        "message": result.message,
        "record_id": str(result.record_id) if result.record_id else None,
    }


def tool_result(result: ActionResult) -> str:
    return json.dumps(_result_data(result))
