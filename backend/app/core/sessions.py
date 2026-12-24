"""Opaque server-side sessions (spec §5.3 decision 1, §14.4).

The browser holds only a random 256-bit token in the `__Host-ds_session` cookie
(HttpOnly, Secure, SameSite=Lax, Path=/, no Domain). The server stores its SHA-256:
in Redis for speed and in the `sessions` table for listing, revocation and
recovery after a Redis restart.

Timing rules:
- the token is rotated on the first request after it is 15 minutes old; the old
  token keeps working for a 30-second grace window so in-flight requests succeed;
- idle timeout 30 minutes (15 for admins); absolute lifetime 7 days;
- rotation also happens on login, privilege change and step-up.

While Redis is unreachable (D478, `core/redis_health.py`) sessions load from the database, which
refuses revoked, expired and suspended ones as always; rotation waits; activity is written to the
database once a minute. A revoke still writes the database and skips the cache; when Redis
answers again the session middleware drops every cached session (`purge_cached`), so a copy
written before the outage can't outlive a revoke made during it. As a backstop the minute write
of activity matches only a live row, and a revoked session ends there.
"""

from __future__ import annotations

import base64
import json
import secrets
import uuid
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError
from sqlalchemy import column, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import redis_health
from app.core.config import Settings
from app.core.logging import get_logger
from app.core.netutil import valid_ip
from app.core.security import generate_token, token_digest
from app.models.identity import Session as SessionRow

log = get_logger(__name__)
REDIS_DOWN = (RedisConnectionError, RedisTimeoutError)
PURGE_BATCH = 500

SESSION_COOKIE = "__Host-ds_session"
ROTATION_GRACE_SECONDS = 30
ADMIN_IDLE_MINUTES = 15
LAST_SEEN_DB_WRITE_SECONDS = 60
REDIS_PREFIX = "sess:"
USER_INDEX_PREFIX = "usersess:"
# Every token of one session (the current one and any still in its rotation grace), so ending
# the session ends all of them.
SESSION_TOKENS_PREFIX = "sesstok:"
# One rotation per token: parallel requests carrying the same old token must not each mint a
# new token (the extras would outlive "sign out of every device").
ROTATION_LOCK_PREFIX = "sessrot:"


@dataclass(frozen=True)
class SessionData:
    """Everything the server knows about one session (never sent to the browser)."""

    session_id: uuid.UUID
    user_id: uuid.UUID
    role: str
    status: str
    csrf_secret: bytes
    created_at: datetime
    last_seen_at: datetime
    rotated_at: datetime
    expires_at: datetime
    step_up_until: datetime | None
    totp_verified: bool
    last_db_write: datetime

    def to_json(self) -> str:
        """Serialize for Redis."""
        data: dict[str, Any] = asdict(self)
        data["session_id"] = str(self.session_id)
        data["user_id"] = str(self.user_id)
        data["csrf_secret"] = base64.b64encode(self.csrf_secret).decode()
        for key in ("created_at", "last_seen_at", "rotated_at", "expires_at", "last_db_write"):
            data[key] = getattr(self, key).isoformat()
        data["step_up_until"] = self.step_up_until.isoformat() if self.step_up_until else None
        return json.dumps(data)

    @classmethod
    def from_json(cls, raw: str | bytes) -> SessionData:
        """Inverse of :meth:`to_json`."""
        d = json.loads(raw)
        return cls(
            session_id=uuid.UUID(d["session_id"]),
            user_id=uuid.UUID(d["user_id"]),
            role=d["role"],
            status=d["status"],
            csrf_secret=base64.b64decode(d["csrf_secret"]),
            created_at=datetime.fromisoformat(d["created_at"]),
            last_seen_at=datetime.fromisoformat(d["last_seen_at"]),
            rotated_at=datetime.fromisoformat(d["rotated_at"]),
            expires_at=datetime.fromisoformat(d["expires_at"]),
            step_up_until=(
                datetime.fromisoformat(d["step_up_until"]) if d["step_up_until"] else None
            ),
            totp_verified=bool(d["totp_verified"]),
            last_db_write=datetime.fromisoformat(d["last_db_write"]),
        )


class SessionPolicy:
    """Timeouts derived from settings (§6.1)."""

    def __init__(self, settings: Settings) -> None:
        self.rotate = timedelta(minutes=settings.SESSION_ROTATE_MINUTES)
        self.idle = timedelta(minutes=settings.SESSION_IDLE_MINUTES)
        self.admin_idle = timedelta(minutes=min(ADMIN_IDLE_MINUTES, settings.SESSION_IDLE_MINUTES))
        self.absolute = timedelta(hours=settings.SESSION_ABSOLUTE_HOURS)

    def idle_for(self, role: str) -> timedelta:
        """Idle timeout for a role (admins get the shorter one, §14.17)."""
        return self.admin_idle if role == "ADMIN" else self.idle

    def is_expired(self, data: SessionData, now: datetime) -> bool:
        """Absolute or idle expiry reached."""
        return now >= data.expires_at or now - data.last_seen_at >= self.idle_for(data.role)

    def needs_rotation(self, data: SessionData, now: datetime) -> bool:
        """Token older than the rotation interval."""
        return now - data.rotated_at >= self.rotate

    def redis_ttl(self, data: SessionData, now: datetime) -> int:
        """Seconds until the Redis copy should vanish (idle or absolute, whichever first)."""
        remaining = min(data.expires_at - now, self.idle_for(data.role))
        return max(1, int(remaining.total_seconds()))


def _key(token_hash: bytes) -> str:
    return REDIS_PREFIX + token_hash.hex()


def _tokens_key(session_id: uuid.UUID) -> str:
    return SESSION_TOKENS_PREFIX + str(session_id)


class SessionStore:
    """Create, load, rotate and revoke sessions (Redis + database)."""

    def __init__(self, redis: Redis, policy: SessionPolicy) -> None:
        self.redis = redis
        self.policy = policy

    async def _cache(self, token_hash: bytes, data: SessionData, now: datetime) -> None:
        await self.redis.set(_key(token_hash), data.to_json(), ex=self.policy.redis_ttl(data, now))
        await self.redis.sadd(USER_INDEX_PREFIX + str(data.user_id), token_hash.hex())
        tokens = _tokens_key(data.session_id)
        await self.redis.sadd(tokens, token_hash.hex())
        await self.redis.expire(tokens, max(1, int((data.expires_at - now).total_seconds())))

    async def _cache_quietly(self, token_hash: bytes, data: SessionData, now: datetime) -> None:
        """Cache unless Redis is down (the database copy is the truth)."""
        if not redis_health.available():
            return
        try:
            await self._cache(token_hash, data, now)
        except REDIS_DOWN:
            log.warning("session_cache_skipped")

    async def _forget_tokens(
        self, user_id: uuid.UUID, session_id: uuid.UUID, current: bytes | None
    ) -> None:
        """Drop every cached token of a session: the current one and any in rotation grace.
        With Redis down this is skipped: the revoke is in the database, and the cache is purged
        when Redis answers again (D478)."""
        try:
            await self._forget_tokens_now(user_id, session_id, current)
        except REDIS_DOWN:
            log.warning("session_forget_deferred")

    async def _forget_tokens_now(
        self, user_id: uuid.UUID, session_id: uuid.UUID, current: bytes | None
    ) -> None:
        tokens = _tokens_key(session_id)
        hexes = {
            h.decode() if isinstance(h, bytes) else h for h in await self.redis.smembers(tokens)
        }
        if current is not None:
            hexes.add(current.hex())
        for hx in hexes:
            await self.redis.delete(REDIS_PREFIX + hx)
            await self.redis.srem(USER_INDEX_PREFIX + str(user_id), hx)
        await self.redis.delete(tokens)

    async def create(
        self,
        db: AsyncSession,
        *,
        user_id: uuid.UUID,
        role: str,
        status: str,
        now: datetime,
        ip: str | None,
        user_agent: str | None,
        totp_verified: bool = False,
    ) -> tuple[str, SessionData]:
        """New session (caller has set the DB context to `user_id`). Returns (token, data)."""
        token = generate_token(32)
        token_hash = token_digest(token)
        csrf_secret = secrets.token_bytes(32)
        expires_at = now + self.policy.absolute
        row = SessionRow(
            user_id=user_id,
            token_hash=token_hash,
            csrf_secret=csrf_secret,
            ip=valid_ip(ip),
            user_agent=(user_agent or "")[:256] or None,
            created_at=now,
            last_seen_at=now,
            rotated_at=now,
            expires_at=expires_at,
            totp_verified=totp_verified,
        )
        db.add(row)
        await db.flush()
        data = SessionData(
            session_id=row.id,
            user_id=user_id,
            role=role,
            status=status,
            csrf_secret=csrf_secret,
            created_at=now,
            last_seen_at=now,
            rotated_at=now,
            expires_at=expires_at,
            step_up_until=None,
            totp_verified=totp_verified,
            last_db_write=now,
        )
        await self._cache(token_hash, data, now)
        return token, data

    async def load(self, db: AsyncSession, token: str, now: datetime) -> SessionData | None:
        """Look up a token: Redis first, then the database (Redis restarted, wiped or down).
        None if invalid."""
        token_hash = token_digest(token)
        raw = None
        if redis_health.available():
            try:
                raw = await self.redis.get(_key(token_hash))
            except REDIS_DOWN:
                raw = None
        if raw is not None:
            data = SessionData.from_json(raw)
        else:
            restored = await self._restore_from_db(db, token_hash)
            if restored is None:
                return None
            data = restored
            if not self.policy.is_expired(data, now):
                await self._cache_quietly(token_hash, data, now)
        if self.policy.is_expired(data, now):
            await self._delete_quietly(_key(token_hash))
            return None
        return data

    async def _delete_quietly(self, key: str) -> None:
        if not redis_health.available():
            return
        try:
            await self.redis.delete(key)
        except REDIS_DOWN:
            log.warning("session_cache_delete_skipped")

    async def purge_cached(self) -> int:
        """Drop every cached session (after a Redis outage, D478). Nobody is signed out: each
        session is restored from the database on its next request. Returns keys deleted."""
        deleted = 0
        try:
            for prefix in (REDIS_PREFIX, SESSION_TOKENS_PREFIX, USER_INDEX_PREFIX):
                batch: list[bytes | str] = []
                async for key in self.redis.scan_iter(match=prefix + "*", count=PURGE_BATCH):
                    batch.append(key)
                    if len(batch) >= PURGE_BATCH:
                        deleted += int(await self.redis.delete(*batch))
                        batch = []
                if batch:
                    deleted += int(await self.redis.delete(*batch))
        except REDIS_DOWN:  # down again: the next recovery purges once more
            log.warning("session_purge_interrupted", deleted=deleted)
            return deleted
        log.info("session_cache_purged", deleted=deleted)
        return deleted

    async def _restore_from_db(self, db: AsyncSession, token_hash: bytes) -> SessionData | None:
        fields = (
            "session_id", "user_id", "csrf_secret", "created_at", "last_seen_at", "rotated_at",
            "expires_at", "step_up_until", "totp_verified", "role", "status",
        )  # fmt: skip
        stmt: Any = select(*(column(f) for f in fields)).select_from(
            func.auth_session_restore(token_hash)
        )
        row = (await db.execute(stmt)).mappings().first()
        if row is None:
            return None
        return SessionData(
            session_id=row["session_id"],
            user_id=row["user_id"],
            role=str(row["role"]),
            status=str(row["status"]),
            csrf_secret=bytes(row["csrf_secret"]),
            created_at=row["created_at"],
            last_seen_at=row["last_seen_at"],
            rotated_at=row["rotated_at"],
            expires_at=row["expires_at"],
            step_up_until=row["step_up_until"],
            totp_verified=bool(row["totp_verified"]),
            last_db_write=row["last_seen_at"],
        )

    async def touch(
        self, db: AsyncSession, token: str, data: SessionData, now: datetime
    ) -> SessionData | None:
        """Record activity; writes `last_seen_at` to the DB at most once a minute. A token in
        its rotation grace (just replaced, at most 30 s left) is not extended. None if the
        database says the session was revoked meanwhile (D478's backstop)."""
        token_hash = token_digest(token)
        if (now - data.rotated_at).total_seconds() < ROTATION_GRACE_SECONDS:
            try:
                ttl = await self.redis.ttl(_key(token_hash)) if redis_health.available() else -2
            except REDIS_DOWN:
                ttl = -2
            if 0 <= ttl <= ROTATION_GRACE_SECONDS:
                return data
        updated = replace(data, last_seen_at=now)
        if (now - data.last_db_write).total_seconds() >= LAST_SEEN_DB_WRITE_SECONDS:
            live = await db.scalar(
                update(SessionRow)
                .where(SessionRow.id == data.session_id, SessionRow.revoked_at.is_(None))
                .values(last_seen_at=now)
                .returning(SessionRow.id)
            )
            if live is None:
                await self._forget_tokens(data.user_id, data.session_id, token_hash)
                return None
            updated = replace(updated, last_db_write=now)
        await self._cache_quietly(token_hash, updated, now)
        return updated

    async def rotate(
        self, db: AsyncSession, old_token: str, data: SessionData, now: datetime, **changes: Any
    ) -> tuple[str, SessionData]:
        """Issue a new token for the same session; the old one lives 30 s more (grace)."""
        old_hash = token_digest(old_token)
        new_token = generate_token(32)
        new_hash = token_digest(new_token)
        new_data = replace(data, rotated_at=now, last_seen_at=now, last_db_write=now, **changes)
        db_changes: dict[str, Any] = {
            "token_hash": new_hash,
            "rotated_at": now,
            "last_seen_at": now,
        }
        for key in ("step_up_until", "totp_verified"):
            if key in changes:
                db_changes[key] = changes[key]
        await db.execute(
            update(SessionRow).where(SessionRow.id == data.session_id).values(**db_changes)
        )
        await self._cache(new_hash, new_data, now)
        # The old token stays usable for the grace period, marked as just rotated so a late
        # request carrying it doesn't rotate the session again.
        await self.redis.set(
            _key(old_hash), replace(data, rotated_at=now).to_json(), ex=ROTATION_GRACE_SECONDS
        )
        await self.redis.srem(USER_INDEX_PREFIX + str(data.user_id), old_hash.hex())
        return new_token, new_data

    async def try_rotate(
        self, db: AsyncSession, old_token: str, data: SessionData, now: datetime
    ) -> tuple[str, SessionData] | None:
        """Routine rotation (middleware): only the first of several parallel requests with the
        same token rotates; the others carry on with the old token during its grace."""
        if not redis_health.available():
            return None  # rotation needs the lock; the token stays valid until Redis is back
        lock = ROTATION_LOCK_PREFIX + token_digest(old_token).hex()
        try:
            if not await self.redis.set(lock, b"1", nx=True, ex=ROTATION_GRACE_SECONDS):
                return None
        except REDIS_DOWN:
            return None
        return await self.rotate(db, old_token, data, now)

    async def revoke(self, db: AsyncSession, token: str, data: SessionData, now: datetime) -> None:
        """End one session everywhere."""
        await self.revoke_by_id(db, data.user_id, data.session_id, now)
        await self._delete_quietly(_key(token_digest(token)))

    async def revoke_by_id(
        self, db: AsyncSession, user_id: uuid.UUID, session_id: uuid.UUID, now: datetime
    ) -> bool:
        """Revoke a session by id (device list). True if a live session was revoked."""
        result = await db.execute(
            update(SessionRow)
            .where(
                SessionRow.id == session_id,
                SessionRow.user_id == user_id,
                SessionRow.revoked_at.is_(None),
            )
            .values(revoked_at=now)
            .returning(SessionRow.token_hash)
        )
        token_hash = result.scalar_one_or_none()
        if token_hash is None:
            return False
        await self._forget_tokens(user_id, session_id, bytes(token_hash))
        return True

    async def refresh_status(self, user_id: uuid.UUID, status: str) -> int:
        """Update the cached account status in every live session of a user (e.g. after
        verification activates the account, or a suspension). Returns sessions updated. With
        Redis down nothing is cached to update: sessions load the status from the database, and
        the cache is purged when Redis is back (D478)."""
        try:
            return await self._refresh_status_now(user_id, status)
        except REDIS_DOWN:
            log.warning("session_status_refresh_deferred")
            return 0

    async def _refresh_status_now(self, user_id: uuid.UUID, status: str) -> int:
        updated = 0
        for raw_hash in await self.redis.smembers(USER_INDEX_PREFIX + str(user_id)):
            key = REDIS_PREFIX + (raw_hash.decode() if isinstance(raw_hash, bytes) else raw_hash)
            raw = await self.redis.get(key)
            if raw is None:
                continue
            ttl = await self.redis.ttl(key)
            data = replace(SessionData.from_json(raw), status=status)
            await self.redis.set(key, data.to_json(), ex=max(1, ttl))
            updated += 1
        return updated

    async def end_step_up(self, db: AsyncSession, user_id: uuid.UUID) -> int:
        """End every step-up window of a user now, in the database and the cache (a suspended
        admin; the E2E "step-up expired" path, D275, D288). Returns cached sessions updated."""
        await db.execute(
            update(SessionRow)
            .where(SessionRow.user_id == user_id, SessionRow.step_up_until.is_not(None))
            .values(step_up_until=None)
        )
        try:
            return await self._end_step_up_cached(user_id)
        except REDIS_DOWN:
            log.warning("session_step_up_end_deferred")
            return 0

    async def _end_step_up_cached(self, user_id: uuid.UUID) -> int:
        updated = 0
        for raw_hash in await self.redis.smembers(USER_INDEX_PREFIX + str(user_id)):
            key = REDIS_PREFIX + (raw_hash.decode() if isinstance(raw_hash, bytes) else raw_hash)
            raw = await self.redis.get(key)
            if raw is None:
                continue
            ttl = await self.redis.ttl(key)
            data = replace(SessionData.from_json(raw), step_up_until=None)
            await self.redis.set(key, data.to_json(), ex=max(1, ttl))
            updated += 1
        return updated

    async def revoke_all(
        self,
        db: AsyncSession,
        user_id: uuid.UUID,
        now: datetime,
        *,
        except_id: uuid.UUID | None = None,
    ) -> int:
        """Revoke every live session of a user (logout-all, password reset). Returns count."""
        stmt = (
            update(SessionRow)
            .where(SessionRow.user_id == user_id, SessionRow.revoked_at.is_(None))
            .values(revoked_at=now)
            .returning(SessionRow.id, SessionRow.token_hash)
        )
        if except_id is not None:
            stmt = stmt.where(SessionRow.id != except_id)
        rows = (await db.execute(stmt)).all()
        for session_id, token_hash in rows:
            await self._forget_tokens(user_id, session_id, bytes(token_hash))
        return len(rows)
