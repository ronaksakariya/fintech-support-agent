from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.scripts.seed import clear_bank_data


@pytest.mark.asyncio
async def test_reset_preserves_policy_tables_unless_flag_is_set() -> None:
    session = AsyncMock(spec=AsyncSession)

    await clear_bank_data(session)

    assert session.execute.await_count == 1
    assert "users" in str(session.execute.await_args_list[0].args[0])
    assert "policy" not in str(session.execute.await_args_list[0].args[0])

    session.reset_mock()
    await clear_bank_data(session, include_policies=True)

    assert session.execute.await_count == 2
    assert "policy_chunks" in str(session.execute.await_args_list[1].args[0])
    assert "policy_documents" in str(session.execute.await_args_list[1].args[0])
