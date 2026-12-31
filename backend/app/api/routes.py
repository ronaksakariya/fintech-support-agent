from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.tools_read import cards_for_user, transactions_for_user
from app.api.demo_sessions import reset_demo, start_demo
from app.api.dependencies import get_session
from app.api.rate_limit import enforce_chat_rate_limit
from app.api.schemas import (
    CardResponse,
    ChatRequest,
    ConfirmationRequest,
    ConfirmationStatus,
    DemoLoginRequest,
    DemoUser,
    MeResponse,
    ResumeRequest,
    TokenResponse,
    TransactionResponse,
)
from app.api.security import get_current_user
from app.api.streaming import encode_sse, get_confirmation_status, stream_agent_events
from app.config import settings
from app.demo_bank import PROFILES, TEMPLATES
from app.models import User

router = APIRouter()


def _thread_for_user(user_id: UUID, thread_id: str | None) -> str:
    if thread_id is None:
        return f"{user_id}:{uuid4()}"
    prefix = f"{user_id}:"
    if not thread_id.startswith(prefix) or len(thread_id) > 128:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Thread access denied.")
    try:
        UUID(thread_id[len(prefix) :])
    except ValueError:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Thread access denied.") from None
    return thread_id


def _sse_response(events: AsyncGenerator[tuple[str, object], None]) -> StreamingResponse:
    async def body() -> AsyncIterator[bytes]:
        async with aclosing(events):
            async for event, data in events:
                yield encode_sse(event, data)

    return StreamingResponse(
        body(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/demo-users", response_model=list[DemoUser], tags=["auth"])
async def list_demo_users(session: AsyncSession = Depends(get_session)) -> list[DemoUser]:
    users = await session.scalars(select(User).where(User.id.in_(list(TEMPLATES))).order_by(User.name, User.id))
    result = []
    for user in users:
        profile = PROFILES[TEMPLATES[user.id]]
        result.append(DemoUser(id=user.id, name=user.name, profile=profile.title, scenario=profile.scenario))
    return result


@router.post("/auth/demo-login", response_model=TokenResponse, tags=["auth"])
async def demo_login(
    request: DemoLoginRequest, session: AsyncSession = Depends(get_session)
) -> TokenResponse:
    return await start_demo(session, request.user_id)


@router.post("/auth/demo-reset", response_model=TokenResponse, tags=["auth"])
async def demo_reset(
    user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session, scope="function")
) -> TokenResponse:
    return await reset_demo(session, user.id)


@router.get("/me", response_model=MeResponse, tags=["account"])
async def me(user: User = Depends(get_current_user)) -> MeResponse:
    cards = await cards_for_user(user.id)
    transactions = await transactions_for_user(user.id, limit=10)
    profile = PROFILES[TEMPLATES[user.demo_template_id]]
    return MeResponse(
        id=user.id,
        name=user.name,
        profile=profile.title,
        scenario=profile.scenario,
        balance_minor=user.balance_minor,
        cards=[
            CardResponse(id=card.id, last4=card.last4, network=card.network, status=card.status)
            for card in cards
        ],
        recent_transactions=[
            TransactionResponse(
                id=transaction.id,
                reference_code=transaction.reference_code,
                merchant=transaction.merchant,
                category=transaction.category,
                direction=transaction.direction,
                payment_method=transaction.payment_method,
                transaction_type=transaction.transaction_type,
                description=transaction.description,
                amount_minor=transaction.amount_minor,
                currency=transaction.currency,
                status=transaction.status,
                debited=transaction.debited,
                created_at=transaction.created_at.isoformat(),
            )
            for transaction in transactions
        ],
    )


@router.post(
    "/chat/stream",
    tags=["chat"],
    dependencies=[Depends(enforce_chat_rate_limit)],
)
async def chat_stream(
    request: ChatRequest,
    user: User = Depends(get_current_user),
) -> StreamingResponse:
    if len(request.message) > settings.api_message_max_chars:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"Messages must be at most {settings.api_message_max_chars} characters.",
        )
    # A first reply may disconnect before the browser receives its thread ID.
    initial_thread = f"{user.id}:{request.turn_id}" if request.turn_id else None
    thread_id = _thread_for_user(user.id, request.thread_id or initial_thread)
    return _sse_response(
        stream_agent_events(user_id=user.id, thread_id=thread_id, message=request.message, turn_id=request.turn_id)
    )


@router.post(
    "/chat/resume",
    tags=["chat"],
    dependencies=[Depends(enforce_chat_rate_limit)],
)
async def chat_resume(
    request: ResumeRequest,
    user: User = Depends(get_current_user),
) -> StreamingResponse:
    thread_id = _thread_for_user(user.id, request.thread_id)
    return _sse_response(
        stream_agent_events(user_id=user.id, thread_id=thread_id, approved=request.approved,
                            confirmation_id=request.confirmation_id)
    )


@router.post(
    "/chat/confirmation-status",
    response_model=ConfirmationStatus,
    tags=["chat"],
    dependencies=[Depends(enforce_chat_rate_limit)],
)
async def chat_confirmation_status(request: ConfirmationRequest, user: User = Depends(get_current_user)):
    thread_id = _thread_for_user(user.id, request.thread_id)
    return await get_confirmation_status(user_id=user.id, thread_id=thread_id, confirmation_id=request.confirmation_id)
