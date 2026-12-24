"""Database pool metrics (D458): connections in use, and a wait that hits `pool_timeout`."""

from __future__ import annotations

import os

import pytest
from prometheus_client import REGISTRY
from sqlalchemy import exc as sa_exc
from sqlalchemy import text

from app.db.session import make_engine
from tests.helpers import stack_available

pytestmark = pytest.mark.integration


def _value(name: str, engine: str) -> float:
    return REGISTRY.get_sample_value(name, {"engine": engine}) or 0.0


async def test_pool_use_and_timeouts_are_counted(migrated: str) -> None:
    if not stack_available():
        pytest.skip("needs the test compose stack")
    engine = make_engine(os.environ["WORKER_DATABASE_URL"], 5000, 1, 0, pooled=True, label="job")
    timeouts = _value("devsync_db_pool_timeouts_total", "job")
    in_use = _value("devsync_db_pool_checked_out", "job")
    try:
        async with engine.connect() as first:
            await first.execute(text("SELECT 1"))
            assert _value("devsync_db_pool_checked_out", "job") == in_use + 1
            with pytest.raises(sa_exc.TimeoutError):  # the only connection is taken: 3 s wait
                async with engine.connect():
                    pass
        assert _value("devsync_db_pool_timeouts_total", "job") == timeouts + 1
        assert _value("devsync_db_pool_checked_out", "job") == in_use
    finally:
        await engine.dispose()
