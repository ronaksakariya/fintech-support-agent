import asyncio
from collections import defaultdict, deque
from time import monotonic
from uuid import UUID

from fastapi import Depends, HTTPException, status

from app.api.security import get_current_user
from app.config import settings
from app.models import User

_requests: dict[UUID, deque[float]] = defaultdict(deque)
_lock = asyncio.Lock()
_WINDOW_SECONDS = 60.0


async def enforce_chat_rate_limit(user: User = Depends(get_current_user)) -> None:
    now = monotonic()
    async with _lock:
        recent = _requests[user.id]
        while recent and now - recent[0] >= _WINDOW_SECONDS:
            recent.popleft()
        if len(recent) >= settings.api_rate_limit_per_minute:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many chat requests. Please wait and try again.",
                headers={"Retry-After": str(max(1, int(_WINDOW_SECONDS - (now - recent[0]))))},
            )
        recent.append(now)


async def prune_idle_buckets() -> None:
    cutoff = monotonic() - _WINDOW_SECONDS
    async with _lock:
        for user_id in list(_requests):
            recent = _requests[user_id]
            if not recent or recent[-1] <= cutoff:
                del _requests[user_id]


async def clear_rate_limit_state() -> None:
    async with _lock:
        _requests.clear()
