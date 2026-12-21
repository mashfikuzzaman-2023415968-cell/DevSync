"""One canonical JSON form and its SHA-256, for every stored record that is hashed (D402).

Sorted keys, no spaces, UTF-8, no NaN. Datetimes are written as UTC with microseconds and UUIDs as
text, so a row read back from the database gives the hash it was stored with.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime
from uuid import UUID


def _default(value: object) -> str:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise TypeError("a hashed datetime needs a time zone")
        return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    raise TypeError(f"{type(value).__name__} has no canonical form")


def _no_floats(value: object) -> None:
    """A float has no single text form (1.0 and 1 differ), so none is ever hashed."""
    if isinstance(value, float):
        raise TypeError("a hashed record holds no floats")
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("a hashed record's keys are strings")
            _no_floats(item)
    elif isinstance(value, list | tuple):
        for item in value:
            _no_floats(item)


def canonical_json(value: object) -> bytes:
    _no_floats(value)
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
        default=_default,
    ).encode("utf-8")


def sha256_hex(value: object) -> str:
    return hashlib.sha256(canonical_json(value)).hexdigest()
