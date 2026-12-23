"""Running code through the judge (D311, D314), for the coding jobs only.

The one place that turns a judge failure into a result: an attempt never fails because of us, it
ends as ERROR with a code. The source is never logged.
"""

from __future__ import annotations

from collections.abc import Sequence

from app.core.coding_rules import (
    JUDGE_INVALID,
    JUDGE_UNAVAILABLE,
    MEMORY_LIMIT_KB,
    JudgeCase,
    Judged,
    judge_outcome,
)
from app.core.coding_types import CodingStatus
from app.core.config import get_settings
from app.core.logging import get_logger
from app.integrations.judge0 import JudgeInvalid, JudgeUnavailable, get_judge

log = get_logger(__name__)


async def judge(
    *,
    subject: str,
    source: str,
    language_id: int,
    cases: Sequence[JudgeCase],
    time_limit_ms: int,
    memory_limit_kb: int,
) -> Judged:
    """Judge `source` against `cases`. `subject` (an id) is all that a failure logs."""
    try:
        results = await get_judge(get_settings()).run(
            source=source, language_id=language_id, cases=cases,
            time_limit_ms=time_limit_ms, memory_limit_kb=memory_limit_kb,
        )  # fmt: skip
    except JudgeUnavailable as exc:
        log.warning("judge_unavailable", subject=subject, reason=str(exc))
        return Judged(CodingStatus.ERROR, error_code=JUDGE_UNAVAILABLE)
    except JudgeInvalid as exc:
        log.error("judge_invalid_result", subject=subject, reason=str(exc))
        return Judged(CodingStatus.ERROR, error_code=JUDGE_INVALID)
    return judge_outcome(cases, results, min(memory_limit_kb, MEMORY_LIMIT_KB))
