"""Rank existing underlay paths using negotiated speed, not NIC capability."""

import ipaddress

INVENTORY = r'''import json, subprocess, sys
from pathlib import Path

req = json.load(sys.stdin)
links = json.loads(subprocess.check_output(["ip", "-j", "address"], text=True))
result = []
for link in links:
    name = link["ifname"]
    root = Path("/sys/class/net") / name
    if not (root / "device").exists():
        continue

    def read_int(field):
        """Read an integer attribute from the current sysfs network device.

        Args:
            field (str): Attribute filename relative to the enclosing device root.

        Returns:
            int | None: Parsed value, or None for an unavailable or nonnumeric attribute.
        """
        try:
            return int((root / field).read_text().strip())
        except (OSError, ValueError):
            return None

    speed = read_int("speed")
    item = {
        "interface": name,
        "carrier": read_int("carrier") == 1,
        "speed_mbps": speed if speed and speed > 0 else None,
        "addresses": [],
        "operstate": link.get("operstate"),
    }
    for address in link.get("addr_info", []):
        if address.get("scope") != "global":
            continue
        source = address["local"]
        routes = {}
        for peer in req["peers"]:
            if (":" in peer) != (":" in source):
                continue
            p = subprocess.run(
                ["ip", "-j", "route", "get", peer, "from", source],
                capture_output=True,
                text=True,
            )
            try:
                entries = json.loads(p.stdout) if p.returncode == 0 else []
            except ValueError:
                entries = []
            routes[peer] = {
                "interface": entries[0].get("dev") if entries else None,
                "error": p.stderr.strip() if p.returncode else None,
            }
        item["addresses"].append({"address": source, "peer_routes": routes})
    result.append(item)
print(json.dumps(result))
'''


def assess(inventory, selected_address, peers, minimum_mbps=10000):
    """Rank active, addressed physical NICs by negotiated link speed.

    Unknown-speed or down links are not recommended. A route lookup is neither a
    reachability test nor an end-to-end bandwidth measurement. No state is changed.

    Args:
        inventory (list[dict]): NIC records with interface, carrier, speed_mbps, addresses and peer_routes.
        selected_address (str): Currently configured VTEP address; also selects the address family.
        peers (list[str]): Peer addresses that must all route through each candidate NIC.
        minimum_mbps (int): Positive preferred speed in Mbit/s, not a hard eligibility cutoff.

    Returns:
        dict[str, object]: Selected candidate, recommendation, ranked candidates, warnings and limits.
    """
    if type(minimum_mbps) is not int or minimum_mbps <= 0:
        raise ValueError("preferred_min_speed_mbps must be a positive integer")
    family = ipaddress.ip_address(selected_address).version
    candidates = []
    for nic in inventory:
        for address in nic["addresses"]:
            ip = ipaddress.ip_address(address["address"])
            if ip.version != family or ip.is_link_local:
                continue
            speed = nic["speed_mbps"]
            routes = address["peer_routes"]
            matching = bool(peers) and all(
                routes.get(peer, {}).get("interface") == nic["interface"]
                for peer in peers
            )
            candidates.append(
                dict(
                    address=address["address"],
                    interface=nic["interface"],
                    negotiated_speed_mbps=speed,
                    link_up=nic["carrier"],
                    meets_preference=bool(
                        nic["carrier"] and speed and speed >= minimum_mbps
                    ),
                    routes_use_interface=matching,
                    peer_routes=routes,
                )
            )
    candidates.sort(
        key=lambda c: (
            not c["link_up"],
            -(c["negotiated_speed_mbps"] or 0),
            c["address"] != selected_address,
            c["interface"],
            c["address"],
        )
    )
    eligible = [
        c
        for c in candidates
        if c["link_up"] and c["routes_use_interface"] and c["negotiated_speed_mbps"]
    ]
    recommended = eligible[0] if eligible else None
    selected = next((c for c in candidates if c["address"] == selected_address), None)
    warnings = []
    if not selected:
        warnings.append(
            "Configured underlay address is not on an inventoried physical NIC; speed is unknown."
        )
    elif not selected["meets_preference"]:
        warnings.append(
            "Configured underlay link is down, below the preferred speed, or has unknown speed."
        )
    if selected and not selected["routes_use_interface"]:
        warnings.append(
            "Some configured peer routes leave through a different interface; address-owner speed is not path speed."
        )
    if recommended and recommended["address"] != selected_address:
        warnings.append(
            "A faster existing route-compatible address is available; validate its peer paths and PMTU before selecting it."
        )
    return {
        "preferred_min_speed_mbps": minimum_mbps,
        "selected": selected,
        "recommended_address": recommended["address"] if recommended else None,
        "candidates": candidates,
        "warnings": warnings,
        "limitations": [
            "Negotiated link speed is not measured end-to-end bandwidth.",
            "Route-compatible recommendations still require reachability and PMTU tests.",
            "No physical configuration, default route or existing VTEP is changed.",
        ],
    }
