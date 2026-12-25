"""Invalidate shared caches after every commit that wrote their tables (D454, D493).

- Every statement on every engine is scanned (`before_cursor_execute`) for the tables it writes:
  `INSERT INTO t`, `UPDATE t`, `DELETE FROM t`, also inside CTEs, plus calls of the SQL functions
  listed in `cache_scopes.FUNCTION_WRITES`. Over-matching (`FOR UPDATE`, `DO UPDATE SET`) only
  names words that are no table, so it never bumps more than it should.
- Per transaction: the connection's `begin` gives it a fresh set the scan fills; a rollback drops
  it. After the commit, the scopes depending on those tables are bumped
  (`cache_scopes.scopes_for`):
  - **ORM sessions** (every application write): in `after_commit`, i.e. inside `commit()`, after
    the database committed and before the caller goes on (SQLAlchemy's greenlet bridge,
    `await_only`). So a user's next read, and a hidden or suspended item, never waits for a TTL.
  - **Raw connections** (`engine.begin()`: test helpers, seeds; the application only reads that
    way): when the connection goes back to its pool, which is after its commit.
- Never before the commit: a reader could then cache the old rows under the new generation.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Coroutine
from typing import Any

from sqlalchemy import event
from sqlalchemy import exc as sa_exc
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session, SessionTransaction
from sqlalchemy.pool import Pool
from sqlalchemy.util import await_only

from app.core import cache
from app.core.cache_scopes import FUNCTION_WRITES, ROW_SCOPES, USERS_BOOKKEEPING, scopes_for
from app.core.logging import get_logger
from app.core.redis import get_cache_redis

log = get_logger(__name__)
WRITES_KEY = "devsync_cache_writes"
SESSION_KEY = "devsync_cache_session"  # this transaction belongs to an ORM session
PENDING_KEY = "devsync_cache_pending"  # raw connection: committed writes, bumped at check-in
ROWS_KEY = "devsync_cache_rows"  # per-row scopes from ORM flushes (`cache_scopes.ROW_SCOPES`)
_tasks: set[asyncio.Task[None]] = set()

_WRITE = re.compile(r"\b(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+\"?([A-Za-z_][A-Za-z0-9_]*)", re.I)
_CALL = re.compile(r"\b(" + "|".join(sorted(FUNCTION_WRITES)) + r")\s*\(", re.I)
_USERS_SET = re.compile(
    r"\bUPDATE\s+\"?users\"?\s+SET\s+(.*?)\s+(?:WHERE|RETURNING)\b", re.I | re.S
)
_SET_COLUMN = re.compile(r"(?:^|,)\s*\"?([a-z_][a-z0-9_]*)\"?\s*=", re.I)


def tables_written(statement: str) -> set[str]:
    """The tables a statement may write (lower case)."""
    tables = {t.lower() for t in _WRITE.findall(statement)}
    for name in _CALL.findall(statement):
        tables |= FUNCTION_WRITES[name.lower()]
    if "users" in tables and _only_bookkeeping(statement):
        tables.discard("users")
    return tables


def _only_bookkeeping(statement: str) -> bool:
    """An UPDATE of `users` that sets only sign-in bookkeeping columns (and nothing else writes
    `users` in this statement)."""
    match = _USERS_SET.search(statement)
    if match is None or len(_WRITE.findall(statement)) != 1 or _CALL.search(statement):
        return False
    columns = {c.lower() for c in _SET_COLUMN.findall(match.group(1))}
    return bool(columns) and columns <= USERS_BOOKKEEPING


def _info(conn: Connection) -> dict[Any, Any] | None:
    """The connection's info, or None when the connection is invalidated (the database went
    away): asking for it then raises, and that error would hide the real one, which the app
    turns into a 503 (D470). A chaos run found this (D496)."""
    if conn.invalidated:
        return None
    try:
        return conn.info
    except sa_exc.SQLAlchemyError:
        return None


def _scan(
    conn: Connection, _cursor: Any, statement: str, _params: Any, _context: Any, _many: bool
) -> None:
    info = _info(conn)
    writes = info.get(WRITES_KEY) if info is not None else None
    if writes is not None:
        writes |= tables_written(statement)


def _conn_begin(conn: Connection) -> None:
    info = _info(conn)
    if info is not None:
        info[WRITES_KEY] = set()
        info.pop(SESSION_KEY, None)


def _conn_commit(conn: Connection) -> None:
    info = _info(conn)
    if info is None:
        return
    writes = info.pop(WRITES_KEY, None)
    if info.pop(SESSION_KEY, False) or not writes:
        return  # a session bumps in its own after_commit
    info.setdefault(PENDING_KEY, set()).update(writes)


def _conn_rollback(conn: Connection) -> None:
    info = _info(conn)
    if info is not None:
        info.pop(WRITES_KEY, None)
        info.pop(SESSION_KEY, None)


def _checkin(_dbapi: Any, record: Any) -> None:
    pending = record.info.pop(PENDING_KEY, None) if record is not None else None
    if pending:
        scopes = scopes_for(pending)
        if scopes:
            bump(scopes)


def _begin(session: Session, _tx: SessionTransaction, connection: Connection) -> None:
    info = _info(connection)
    if info is None:
        return
    writes = info.get(WRITES_KEY)
    if writes is None:
        writes = info[WRITES_KEY] = set()
    info[SESSION_KEY] = True
    session.info[WRITES_KEY] = writes


def _flushed(session: Session, _flush_context: Any) -> None:
    """Per-row scopes of the rows this flush wrote (still listed as new, dirty or deleted)."""
    rows: set[str] | None = None
    for obj in (*session.new, *session.dirty, *session.deleted):
        spec = ROW_SCOPES.get(getattr(obj, "__tablename__", ""))
        if spec is None:
            continue
        key = getattr(obj, spec[0], None)
        if key is not None:
            rows = rows if rows is not None else session.info.setdefault(ROWS_KEY, set())
            rows.add(spec[1].format(key))


def _committed(session: Session) -> None:
    writes = session.info.pop(WRITES_KEY, None) or set()
    scopes = scopes_for(writes) | session.info.pop(ROWS_KEY, set())
    if scopes:
        bump(scopes)


def _rolled_back(session: Session, *_args: Any) -> None:
    session.info.pop(WRITES_KEY, None)
    session.info.pop(ROWS_KEY, None)


async def _invalidate(scopes: set[str]) -> None:
    await cache.invalidate_many(get_cache_redis(), scopes)


def bump(scopes: set[str]) -> None:
    """Bump `scopes` now: through the async bridge inside an async session's commit; else on a
    fresh event loop when none runs in this thread; else (sync code inside a running loop) as a
    task on that loop."""
    coro: Coroutine[Any, Any, None] = _invalidate(scopes)
    try:
        await_only(coro)
        return
    except sa_exc.MissingGreenlet:
        coro.close()
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        asyncio.run(_invalidate(scopes))
        return
    task = loop.create_task(_invalidate(scopes))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


def install() -> None:
    """Register the listeners once per process (idempotent)."""
    if event.contains(Engine, "before_cursor_execute", _scan):
        return
    event.listen(Engine, "before_cursor_execute", _scan)
    event.listen(Engine, "begin", _conn_begin)
    event.listen(Engine, "commit", _conn_commit)
    event.listen(Engine, "rollback", _conn_rollback)
    event.listen(Pool, "checkin", _checkin)
    event.listen(Session, "after_begin", _begin)
    event.listen(Session, "after_flush", _flushed)
    event.listen(Session, "after_commit", _committed)
    event.listen(Session, "after_rollback", _rolled_back)
    event.listen(Session, "after_soft_rollback", _rolled_back)


install()
