"""The load stack refuses to start over another Docker network (D476).

That the ranges match docker-compose.load.yml, and that it publishes no port, is checked on the
host by phase15_checks (the test container sees only backend/)."""

from __future__ import annotations

import pytest

from scripts.load_networks import clashes

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "subnet",
    ["172.28.0.0/16", "172.28.2.0/24", "172.28.4.128/25", "172.16.0.0/12", "172.28.3.255/32"],
)
def test_overlapping_networks_are_reported(subnet: str) -> None:
    assert clashes([("other", subnet)]) != []


@pytest.mark.parametrize(
    "subnet", ["172.17.0.0/16", "172.23.0.0/16", "172.28.5.0/24", "10.0.0.0/8", "fd00::/64", "junk"]
)
def test_separate_or_unreadable_networks_are_not_reported(subnet: str) -> None:
    assert clashes([("other", subnet)]) == []
