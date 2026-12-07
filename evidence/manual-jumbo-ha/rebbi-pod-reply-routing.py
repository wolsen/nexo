#!/usr/bin/env python3
"""Historical first attempt at reservation-scoped Ceph reply routing.

Superseded by 80-nexojumbo-policy.conf because network reconciliation removed
these foreign rules while the oneshot service still appeared active.

Rebbi's provisioned source policies otherwise bypass the main routing table for
replies from 10.241.56.11 to Kubernetes pods. These three specific rules precede
those policies without changing physical addresses, routes, or MTUs. The owned
systemd unit reapplies them after reboot. Run with ``apply`` or ``remove`` as root.
"""

import ipaddress
import json
import subprocess
import sys

SOURCE = "10.241.56.11/32"
RULES = [(900, "10.1.0.0/24"), (901, "10.1.1.0/24"), (902, "10.1.2.0/24")]


def prefix(rule: dict, field: str) -> str:
    """Normalize a rule's address and separately reported prefix length.

    Args:
        rule (dict): One decoded entry from ip -j rule.
        field (str): Address key, either src or dst.

    Returns:
        str: Canonical network prefix, or the original non-address selector.
    """
    address = rule.get(field, "all")
    if address == "all":
        return address
    if "/" not in address:
        address += "/" + str(rule.get(field + "len", 32))
    return str(ipaddress.ip_network(address, strict=False))


def update(action: str) -> None:
    """Add or remove only the exact owned rules, refusing priority conflicts.

    Args:
        action (str): apply adds missing rules; remove deletes owned rules.

    Returns:
        None: Raises before mutation if an occupied priority differs.
    """
    assert action in ("apply", "remove")
    current = json.loads(subprocess.check_output(["ip", "-j", "rule"], text=True))
    present = {}
    for priority, destination in RULES:
        matches = [r for r in current if r.get("priority") == priority]
        assert len(matches) <= 1, f"Duplicate priority {priority}"
        if matches:
            rule = matches[0]
            assert (
                prefix(rule, "src") == SOURCE
                and prefix(rule, "dst") == destination
                and str(rule.get("table")) in ("main", "254")
                and not any(k in rule for k in ("fwmark", "iif", "oif", "not"))
            ), f"Unowned rule occupies priority {priority}"
        present[priority] = bool(matches)
    for priority, destination in RULES:
        if (action == "apply" and not present[priority]) or (
            action == "remove" and present[priority]
        ):
            subprocess.run(
                [
                    "ip",
                    "rule",
                    "add" if action == "apply" else "del",
                    "pref",
                    str(priority),
                    "from",
                    SOURCE,
                    "to",
                    destination,
                    "lookup",
                    "main",
                ],
                check=True,
            )


if __name__ == "__main__":
    update(sys.argv[1])
