"""Private copies of the ten scenarios, each with its own JWT subject."""

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.rate_limit import prune_idle_buckets
from app.api.schemas import TokenResponse
from app.api.security import create_access_token
from app.config import settings
from app.db import SessionLocal
from app.demo_bank import TEMPLATES, build_account
from app.models import User

logger = logging.getLogger(__name__)


async def start_demo(session: AsyncSession, template_id: UUID, *, anchor: datetime | None = None) -> TokenResponse:
    case = TEMPLATES.get(template_id)
    if case is None or await session.get(User, template_id) is None:
        raise HTTPException(status_code=401, detail="Unknown demo customer.")
    now = datetime.now(UTC)
    visitor_id = uuid4()
    token = create_access_token(visitor_id)
    user, cards, rows, complaints = build_account(
        case, anchor or now, visitor_id=visitor_id,
        expires_at=now + timedelta(minutes=settings.jwt_expire_minutes),
    )
    session.add(user)
    await session.flush()
    session.add_all(cards)
    await session.flush()
    session.add_all(rows)
    await session.flush()
    session.add_all(complaints)
    await session.commit()
    return TokenResponse(access_token=token, expires_in=settings.jwt_expire_minutes * 60)


async def _delete_visitors(session: AsyncSession, ids: list[UUID]) -> None:
    if not ids:
        return
    # LangGraph owns these tables and creates them lazily. Only the API uses
    # <visitor uuid>:<thread uuid>. Leave CLI threads and unrelated namespaces alone.
    prefixes = [f"{visitor_id}:" for visitor_id in ids]
    for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
        if await session.scalar(text("SELECT to_regclass(:table) IS NOT NULL"), {"table": table}):
            await session.execute(
                text(f"DELETE FROM {table} WHERE left(thread_id, 37) = ANY(:prefixes)"),
                {"prefixes": prefixes},
            )
    # FK cascades remove just these visitors' bank records, tickets and audit rows.
    await session.execute(delete(User).where(User.id.in_(ids), User.demo_template_id.is_not(None)))


async def reset_demo(session: AsyncSession, visitor_id: UUID) -> TokenResponse:
    visitor = await session.scalar(select(User).where(User.id == visitor_id).with_for_update())
    if visitor is None or visitor.demo_template_id is None:
        raise HTTPException(status_code=401, detail="Demo session expired.")
    template_id, anchor = visitor.demo_template_id, visitor.demo_anchor
    await _delete_visitors(session, [visitor_id])
    # The deletion and replacement commit together, invalidating old tokens and threads.
    return await start_demo(session, template_id, anchor=anchor)


async def purge_expired(session: AsyncSession) -> int:
    ids = await session.scalars(
        select(User.id).where(User.demo_template_id.is_not(None), User.expires_at <= datetime.now(UTC))
        .order_by(User.expires_at).limit(100).with_for_update(skip_locked=True)
    )
    visitors = list(ids)
    await _delete_visitors(session, visitors)
    await session.commit()
    return len(visitors)


async def cleanup_loop() -> None:
    while True:
        try:
            await prune_idle_buckets()
            async with SessionLocal() as session:
                if await purge_expired(session) == 100:
                    continue
        except Exception:
            logger.exception("Expired demo session cleanup failed")
        await asyncio.sleep(300)
