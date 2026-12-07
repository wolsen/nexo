"""Basic live validation; reports exact coverage, never full acceptance."""

import ipaddress
import json

from .remote import agent, command

SCRIPT = r"""import json, subprocess, sys

checks = json.load(sys.stdin)
results = []
for check in checks:
    p = subprocess.run(check["command"], capture_output=True, text=True, timeout=20)
    success = p.returncode == 0 and " 0% packet loss" in p.stdout
    if check["expect"] == "too-large":
        success = p.returncode != 0 and (
            "message too long" in (p.stdout + p.stderr).lower()
            or "local error" in (p.stdout + p.stderr).lower()
        )
    results.append(
        dict(
            check,
            passed=success,
            returncode=p.returncode,
            stdout=p.stdout,
            stderr=p.stderr,
        )
    )
print(
    json.dumps(
        {
            "checks": results,
            "neighbors": json.loads(
                subprocess.check_output(["ip", "-j", "neigh"], text=True)
            ),
            "fdb": json.loads(
                subprocess.check_output(["bridge", "-j", "fdb", "show"], text=True)
            ),
        }
    )
)
"""


def validate(topology, plan):
    """Check numbered overlay forwarding, MTU boundaries and recorded drift.

    Unnumbered provider ports are skipped. This is not full Sunbeam acceptance.
    Drift is compared to installed state; run status first to confirm installation.

    Args:
        topology (dict[str, object]): Parsed version-1 topology; see docs/command-reference.md for fields.
        plan (dict[str, object]): Compiled fabric plan from compile_topology, with per-host networks and files.

    Returns:
        dict[str, object]: Coverage list, per-host checks and an aggregate passed boolean.
    """
    result = {
        "coverage": [
            "numbered-network all-pairs unicast",
            "interface MTU boundary",
            "neighbor and FDB snapshots",
            "owned configuration drift",
        ],
        "hosts": {},
    }
    for name, host in topology["hosts"].items():
        checks = []
        for network_name, network in plan["hosts"][name]["networks"].items():
            if network["type"] != "vxlan" or not network["address"]:
                continue
            family = ipaddress.ip_address(network["address"]).version
            header = 28 if family == 4 else 48
            for peer_name, peer in plan["hosts"].items():
                other = peer["networks"].get(network_name)
                if peer_name == name or not other or not other["address"]:
                    continue
                for oversized in (False, True):
                    size = network["mtu"] - header + int(oversized)
                    checks.append(
                        {
                            "network": network_name,
                            "peer": peer_name,
                            "expect": "too-large" if oversized else "reply",
                            "command": [
                                "ping",
                                "-" + str(family),
                                "-n",
                                "-I",
                                network["address"],
                                "-c",
                                "1" if oversized else "3",
                                "-i",
                                "0.2",
                                "-W",
                                "2",
                                "-w",
                                "2" if oversized else "8",
                                "-M",
                                "do",
                                "-s",
                                str(size),
                                other["address"],
                            ],
                        }
                    )
        result["hosts"][name] = json.loads(
            command(
                host,
                ["python3", "-c", SCRIPT],
                data=json.dumps(checks),
                timeout=max(60, 20 * len(checks)),
            )
        )
        status = agent(host, {"name": topology["name"], "operation": "status"})
        result["hosts"][name]["drift"] = status["drift"]
    result["passed"] = all(
        not r["drift"] and all(c["passed"] for c in r["checks"])
        for r in result["hosts"].values()
    )
    return result
