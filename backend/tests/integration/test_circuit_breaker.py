"""The shared circuit breaker against the real Redis (spec §15; D319), on a clock we move."""

from __future__ import annotations

import asyncio
import uuid

import pytest
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core.circuit_breaker import OPEN_SECONDS, THRESHOLD, BreakerOpen, CircuitBreaker
from app.core.redis import get_redis
from tests.helpers import stack_available

pytestmark = pytest.mark.integration


class Down(Exception):  # noqa: N818
    pass


class Clock:
    now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    if not stack_available():
        pytest.skip("needs the test compose stack")
    return Clock()


def breaker(name: str, clock: Clock, redis: Redis | None = None) -> CircuitBreaker:
    return CircuitBreaker(name, redis or get_redis(), counts=(Down,), clock=clock)


async def call(b: CircuitBreaker, error: BaseException | None = None) -> None:
    async with b.guard():
        if error is not None:
            raise error


async def fail(b: CircuitBreaker, times: int = 1) -> None:
    for _ in range(times):
        with pytest.raises(Down):
            await call(b, Down())


async def test_it_opens_after_five_failures_in_a_row_for_sixty_seconds(clock: Clock) -> None:
    assert (THRESHOLD, OPEN_SECONDS) == (5, 60)
    b = breaker(uuid.uuid4().hex, clock)
    await fail(b, 4)
    await call(b)  # a success starts the count again
    await fail(b, 5)
    with pytest.raises(BreakerOpen) as caught:
        await call(b)
    assert caught.value.retry_after == 60
    clock.now += 59.9
    with pytest.raises(BreakerOpen):
        await call(b)


async def test_every_worker_shares_it_and_services_do_not(clock: Clock) -> None:
    name = uuid.uuid4().hex
    await fail(breaker(name, clock), 3)
    await fail(breaker(name, clock), 2)
    with pytest.raises(BreakerOpen):
        await call(breaker(name, clock))
    await call(breaker(f"{name}-other", clock))


async def test_half_open_lets_one_trial_through_and_its_success_closes(clock: Clock) -> None:
    b = breaker(uuid.uuid4().hex, clock)
    await fail(b, 5)
    clock.now += 60
    async with b.guard():
        with pytest.raises(BreakerOpen):  # a second caller waits for the trial
            await call(b)
    await fail(b, 4)  # closed again: four failures don't open it
    await call(b)


async def test_a_failed_trial_opens_it_again_at_once(clock: Clock) -> None:
    b = breaker(uuid.uuid4().hex, clock)
    await fail(b, 5)
    clock.now += 60
    await fail(b)
    with pytest.raises(BreakerOpen):
        await call(b)
    clock.now += 60
    await call(b)


async def test_a_trial_whose_worker_died_is_given_up(clock: Clock) -> None:
    b = breaker(uuid.uuid4().hex, clock)
    await fail(b, 5)
    clock.now += 60
    await b.guard().__aenter__()  # never finishes
    with pytest.raises(BreakerOpen):
        await call(b)
    clock.now += 60
    await call(b)


async def test_late_answers_do_not_change_an_open_breaker(clock: Clock) -> None:
    b = breaker(uuid.uuid4().hex, clock)
    async with b.guard():
        await fail(b, 5)
    with pytest.raises(BreakerOpen):  # the slow success above didn't close it
        await call(b)


async def test_an_unwelcome_answer_is_not_an_outage(clock: Clock) -> None:
    b = breaker(uuid.uuid4().hex, clock)
    await fail(b, 4)
    with pytest.raises(ValueError, match="404"):
        await call(b, ValueError("404"))
    await fail(b, 4)
    await call(b)


async def test_running_out_of_time_counts_as_a_failure(clock: Clock) -> None:
    b = breaker(uuid.uuid4().hex, clock)
    await fail(b, 4)
    with pytest.raises(asyncio.CancelledError):
        await call(b, asyncio.CancelledError())
    with pytest.raises(BreakerOpen):
        await call(b)


async def test_without_redis_calls_go_through() -> None:
    class NoRedis:
        async def eval(self, *_args: object) -> int:
            raise RedisConnectionError("down")

    b = breaker("any", Clock(), NoRedis())  # type: ignore[arg-type]
    await fail(b, 10)
    await call(b)
