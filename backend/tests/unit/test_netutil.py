"""B1's keyed network hash (spec §9.15, §14.12; D252). Module: `app.core.netutil`."""

from __future__ import annotations

import pytest

from app.core.netutil import network_hash

pytestmark = pytest.mark.unit
KEY = "k" * 64


def test_network_hash_groups_a_24_or_48_and_never_holds_the_address() -> None:
    same = network_hash("203.0.113.7", KEY)
    assert same == network_hash("203.0.113.250", KEY)
    assert same != network_hash("203.0.114.7", KEY)
    assert same is not None
    assert b"203.0.113" not in same
    assert network_hash("2001:db8:1:2::1", KEY) == network_hash("2001:db8:1:ffff::9", KEY)
    assert network_hash("2001:db8:1:2::1", KEY) != network_hash("2001:db8:2:2::1", KEY)


def test_network_hash_is_keyed_and_refuses_junk() -> None:
    assert network_hash("203.0.113.7", "x" * 64) != network_hash("203.0.113.7", KEY)
    assert network_hash("unknown", KEY) is None
    assert network_hash(None, KEY) is None
