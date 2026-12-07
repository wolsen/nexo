#!/usr/bin/env python3
"""Disposable direct-VXLAN UDP-port comparison; no physical configuration changes."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab_fabric.remote import command


def main():
    """Compare a disposable VXLAN port with optional virtual-interface offload changes.

    Reads sys.argv and writes reports or diagnostics; accepts no Python arguments.
    Temporary owned network resources are removed in a finally block.

    Returns:
        None: Results are written to stdout and/or the requested report files.
    """
    checksum = "--checksum" in sys.argv
    software = "--software" in sys.argv
    hosts = [
        ("blades", "10.241.26.11", "10.241.1.34", "10.231.200.11"),
        ("gadomski", "10.241.1.34", "10.241.26.11", "10.231.200.14"),
    ]
    created = []
    try:
        for name, local, peer, overlay in hosts:
            command(
                {"underlay_address": local},
                [
                    "sudo",
                    "-n",
                    "ip",
                    "link",
                    "add",
                    "lf-port-test",
                    "type",
                    "vxlan",
                    "id",
                    "4100200",
                    "local",
                    local,
                    "dstport",
                    "14789",
                ]
                + (["udpcsum"] if checksum else []),
            )
            created.append(local)
            if software:
                command(
                    {"underlay_address": local},
                    [
                        "sudo",
                        "-n",
                        "ethtool",
                        "-K",
                        "lf-port-test",
                        "tx",
                        "off",
                        "tso",
                        "off",
                        "gso",
                        "off",
                        "gro",
                        "off",
                    ],
                )
            command(
                {"underlay_address": local},
                [
                    "sudo",
                    "-n",
                    "sh",
                    "-c",
                    f"ip link set lf-port-test mtu 1450 up && ip address add {overlay}/24 dev lf-port-test && bridge fdb append 00:00:00:00:00:00 dev lf-port-test dst {peer} self permanent",
                ],
            )
        result = {}
        probe = r"""import subprocess, json

p = subprocess.run(
    [
        "ping",
        "-n",
        "-c",
        "100",
        "-i",
        "0.1",
        "-W",
        "2",
        "-M",
        "do",
        "-s",
        "1422",
        "10.231.200.11",
    ],
    capture_output=True,
    text=True,
    timeout=20,
)
print(json.dumps({"stdout": p.stdout, "stderr": p.stderr, "returncode": p.returncode}))
"""
        for i in range(3):
            result[str(i)] = json.loads(
                command(
                    {"underlay_address": "10.241.1.34"},
                    ["python3", "-c", probe],
                    timeout=30,
                )
            )
            print(result[str(i)]["stdout"][-300:], flush=True)
        Path(
            "evidence/udp14789-software-comparison.json"
            if software
            else (
                "evidence/udp14789-checksum-comparison.json"
                if checksum
                else "evidence/udp14789-comparison.json"
            )
        ).write_text(json.dumps(result, indent=2))
    finally:
        for address in created:
            command(
                {"underlay_address": address},
                ["sudo", "-n", "ip", "link", "del", "lf-port-test"],
            )


if __name__ == "__main__":
    main()
