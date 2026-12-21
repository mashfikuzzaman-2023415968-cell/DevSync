"""`app/services/people.py`: names for a set of accounts, unknown ids left out."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.core.config import Environment
from app.db.context import DbContext
from app.db.session import open_session
from app.models.identity import User
from app.services.people import display_names
from tests.helpers import stack_available
from tests.integration.test_rls_workspace import _workspace

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def _require_stack(monkeypatch: pytest.MonkeyPatch, migrated: str) -> None:
    if not stack_available():
        pytest.skip("needs the test compose stack")
    monkeypatch.setenv("DEVSYNC_ENV", Environment.TEST.value)


async def test_names_are_read_once_per_person_and_unknown_ids_are_left_out() -> None:
    w = await _workspace()
    async with open_session(DbContext.system(), job=True) as db:
        expected = {
            uid: await db.scalar(select(User.display_name).where(User.id == uid))
            for uid in (w["dev_a"], w["dev_b"])
        }
        found = await display_names(db, [w["dev_a"], w["dev_b"], w["dev_a"], uuid.uuid4()])
        assert found == expected
        assert await display_names(db, []) == {}
