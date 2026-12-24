#!/usr/bin/env python3
"""Refuse to start the load stack if its networks would clash with another Docker network (D476).

`make load-stack-up` runs this first. The load stack's own networks (project `devsync-load`) are
ignored, so a leftover stack is not reported as a clash; `make load-stack-down` removes it.
Standard library only: it runs on the host before any container exists.
"""

from __future__ import annotations

import ipaddress
import json
import subprocess
import sys
from collections.abc import Iterable

LOAD_SUBNETS = (
    ipaddress.ip_network("172.28.0.0/22"),  # edge: Nginx and k6's 400 source addresses
    ipaddress.ip_network("172.28.4.0/24"),  # app
)
LOAD_PROJECT = "devsync-load"
IPNet = ipaddress.IPv4Network | ipaddress.IPv6Network


def clashes(others: Iterable[tuple[str, str]]) -> list[str]:
    """`name: subnet` for every other network that overlaps a load subnet."""
    found = []
    for name, subnet in others:
        try:
            net: IPNet = ipaddress.ip_network(subnet, strict=False)
        except ValueError:
            continue
        for load in LOAD_SUBNETS:
            if net.version == load.version and net.overlaps(load):
                found.append(f"{name}: {subnet} overlaps {load}")
    return found


def _docker_networks() -> list[tuple[str, str]]:
    ids = subprocess.run(
        ["docker", "network", "ls", "-q"], check=True, capture_output=True, text=True
    ).stdout.split()
    if not ids:
        return []
    raw = subprocess.run(
        ["docker", "network", "inspect", *ids], check=True, capture_output=True, text=True
    ).stdout
    result = []
    for net in json.loads(raw):
        labels = net.get("Labels") or {}
        if labels.get("com.docker.compose.project") == LOAD_PROJECT:
            continue
        for cfg in (net.get("IPAM") or {}).get("Config") or []:
            if cfg.get("Subnet"):
                result.append((net.get("Name", "?"), cfg["Subnet"]))
    return result


def main() -> int:
    found = clashes(_docker_networks())
    if found:
        print("The load stack's networks clash with existing Docker networks (D476):")
        for line in found:
            print(f"  - {line}")
        print("Nothing was started. Free the range or change it in docker-compose.load.yml.")
        return 1
    print("load networks: free")
    return 0


if __name__ == "__main__":
    sys.exit(main())
