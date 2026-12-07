#!/usr/bin/env python3
"""Repeated all-pairs numbered-overlay probes, retaining failures and raw output."""

import argparse
import concurrent.futures
import ipaddress
import json
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab_fabric.plan import compile_topology
from lab_fabric.remote import command


def main():
    """Run concurrent 100-packet all-pairs checks for the supplied topology.

    Reads sys.argv and writes reports or diagnostics; accepts no Python arguments.

    Returns:
        None: Results are written to stdout and/or the requested report files.
    """
    p = argparse.ArgumentParser()
    p.add_argument("topology")
    p.add_argument("--output", required=True)
    a = p.parse_args()
    t = yaml.safe_load(Path(a.topology).read_text())
    plan = compile_topology(t)
    script = r"""import subprocess, json, sys

out = []
for case in json.load(sys.stdin):
    p = subprocess.run(
        [
            "ping",
            "-n",
            "-I",
            case["source"],
            "-c",
            "100",
            "-i",
            ".1",
            "-W",
            "2",
            "-M",
            "do",
            "-s",
            str(case["payload"]),
            case["target"],
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )
    out.append(
        dict(
            case,
            stdout=p.stdout,
            stderr=p.stderr,
            returncode=p.returncode,
            zero_loss=" 0% packet loss" in p.stdout,
        )
    )
print(json.dumps(out))
"""

    def probe(name):
        """Probe every numbered VXLAN peer from one source host.

        Args:
            name (str): Source host name in the topology loaded by main.

        Returns:
            list[dict]: Per-peer raw ping output, exit status and zero-loss flag for 100 probes.
        """
        cases = []
        for net, n in plan["hosts"][name]["networks"].items():
            if n["type"] != "vxlan" or not n["address"]:
                continue
            for peer, host in plan["hosts"].items():
                other = host["networks"].get(net)
                if peer != name and other and other["address"]:
                    cases.append(
                        {
                            "network": net,
                            "peer": peer,
                            "source": n["address"],
                            "target": other["address"],
                            "payload": n["mtu"]
                            - (
                                28
                                if ipaddress.ip_address(n["address"]).version == 4
                                else 48
                            ),
                        }
                    )
        return json.loads(
            command(
                t["hosts"][name],
                ["python3", "-c", script],
                data=json.dumps(cases),
                timeout=30 + 20 * len(cases),
            )
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=len(t["hosts"])) as pool:
        pending = {n: pool.submit(probe, n) for n in t["hosts"]}
        result = {}
        for n, f in pending.items():
            result[n] = f.result()
            Path(a.output).write_text(json.dumps(result, indent=2))
            print(
                n,
                [(r["network"], r["peer"], r["zero_loss"]) for r in result[n]],
                flush=True,
            )


if __name__ == "__main__":
    main()
