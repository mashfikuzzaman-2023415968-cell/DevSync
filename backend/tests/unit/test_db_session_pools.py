"""Test-environment engines (D307): shared NullPool by default, a pooled set per app loop."""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy.pool import NullPool

from app.core.config import Environment, get_settings
from app.db import session as db_session

pytestmark = pytest.mark.unit


def test_only_a_registered_loop_gets_pooled_engines() -> None:
    assert get_settings().DEVSYNC_ENV is Environment.TEST
    shared = db_session.get_engine()
    assert isinstance(shared.pool, NullPool)
    assert db_session.get_engine() is shared  # cached

    async def unregistered() -> None:
        assert db_session.get_engine() is shared

    async def app_loop() -> None:
        db_session.pool_this_loop()
        own = db_session.get_engine()
        assert own is not shared
        assert not isinstance(own.pool, NullPool)
        assert db_session.get_engine() is own
        assert db_session.get_sessionmaker().kw["bind"] is own
        assert not isinstance(db_session.get_job_engine().pool, NullPool)
        await db_session.dispose_engines()  # the lifespan's shutdown
        assert db_session.get_engine() is shared  # the loop is no longer registered

    asyncio.run(unregistered())
    asyncio.run(app_loop())
    assert db_session.get_engine() is shared  # the shared set was left alone
