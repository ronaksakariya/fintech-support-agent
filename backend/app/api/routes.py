from collections.abc import AsyncIterator
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.tools_read import cards_for_user, transactions_for_user
from app.api.dependencies import get_session
from app.api.rate_limit import enforce_chat_rate_limit
from app.api.schemas import (
    CardResponse,
    ChatRequest,
    DemoLoginRequest,
    DemoUser,
    MeResponse,
    ResumeRequest,
    TokenResponse,
    TransactionResponse,
)
from app.api.security import create_access_token, get_current_user
from app.api.streaming import encode_sse, stream_agent_events
from app.config import settings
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


def _sse_response(events: AsyncIterator[tuple[str, object]]) -> StreamingResponse:
    async def body() -> AsyncIterator[bytes]:
        async for event, data in events:
            yield encode_sse(event, data)

    return StreamingResponse(
        body(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/demo-users", response_model=list[DemoUser], tags=["auth"])
async def list_demo_users(session: AsyncSession = Depends(get_session)) -> list[DemoUser]:
    users = await session.scalars(select(User).order_by(User.name, User.id))
    return [DemoUser(id=user.id, name=user.name) for user in users]


@router.post("/auth/demo-login", response_model=TokenResponse, tags=["auth"])
async def demo_login(
    request: DemoLoginRequest, session: AsyncSession = Depends(get_session)
) -> TokenResponse:
    user = await session.scalar(select(User).where(User.id == request.user_id))
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unknown demo user.")
    token = create_access_token(user.id)
    return TokenResponse(
        access_token=token,
        expires_in=settings.jwt_expire_minutes * 60,
    )


@router.get("/me", response_model=MeResponse, tags=["account"])
async def me(user: User = Depends(get_current_user)) -> MeResponse:
    cards = await cards_for_user(user.id)
    transactions = await transactions_for_user(user.id, limit=10)
    return MeResponse(
        id=user.id,
        name=user.name,
        cards=[
            CardResponse(id=card.id, last4=card.last4, network=card.network, status=card.status)
            for card in cards
        ],
        recent_transactions=[
            TransactionResponse(
                id=transaction.id,
                reference_code=transaction.reference_code,
                merchant=transaction.merchant,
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
    thread_id = _thread_for_user(user.id, request.thread_id)
    return _sse_response(
        stream_agent_events(user_id=user.id, thread_id=thread_id, message=request.message)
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
        stream_agent_events(user_id=user.id, thread_id=thread_id, approved=request.approved)
    )
