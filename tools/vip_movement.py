#!/usr/bin/env python3
"""Move a temporary VIP between two fabric hosts and retain GARP evidence."""

import argparse
import concurrent.futures
import ipaddress
import json
import sys
import time
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab_fabric.plan import compile_topology
from lab_fabric.remote import command


def main():
    """Move a temporary VIP between two hosts and record GARP and neighbor evidence.

    Reads sys.argv and writes reports or diagnostics; accepts no Python arguments.
    Temporary owned network resources are removed in a finally block.

    Returns:
        None: Results are written to stdout and/or the requested report files.
    """
    p = argparse.ArgumentParser()
    p.add_argument("topology")
    p.add_argument("--network", required=True)
    p.add_argument("--owners", nargs=2, required=True)
    p.add_argument("--observer", required=True)
    p.add_argument("--vip", required=True)
    p.add_argument("--output", required=True)
    a = p.parse_args()
    top = yaml.safe_load(Path(a.topology).read_text())
    plan = compile_topology(top)
    net = top["networks"][a.network]
    subnet = ipaddress.ip_network(net["cidr"])
    vip = ipaddress.ip_address(a.vip)
    if vip not in subnet or vip in (subnet.network_address, subnet.broadcast_address):
        p.error("VIP must be a usable network address")
    if len(set(a.owners + [a.observer])) != 3:
        p.error("three distinct hosts required")
    for n, h in plan["hosts"].items():
        if a.network not in h["networks"]:
            continue
        if h["networks"][a.network]["address"] == a.vip:
            p.error("VIP is a planned host address")
        existing = json.loads(command(top["hosts"][n], ["ip", "-j", "address"]))
        if any(
            x.get("local") == a.vip
            for link in existing
            for x in link.get("addr_info", [])
        ):
            p.error("VIP already assigned")
    observer = top["hosts"][a.observer]
    iface = plan["hosts"][a.observer]["networks"][a.network]["interface"]
    result = {"vip": a.vip, "network": a.network, "steps": []}
    active = None
    try:
        for owner in a.owners:
            host = top["hosts"][owner]
            dev = plan["hosts"][owner]["networks"][a.network]["interface"]
            if active:
                command(
                    top["hosts"][active[0]],
                    [
                        "sudo",
                        "-n",
                        "ip",
                        "address",
                        "del",
                        a.vip + "/" + str(subnet.prefixlen),
                        "dev",
                        active[1],
                    ],
                )
                active = None
            capture = (
                """import subprocess,json
p=subprocess.run(['sudo','-n','timeout','8','tcpdump','-l','-nn','-e','-i',%r,'arp'],capture_output=True,text=True)
print(json.dumps({'stdout':p.stdout,'stderr':p.stderr,'returncode':p.returncode}))"""
                % iface
            )
            with concurrent.futures.ThreadPoolExecutor() as pool:
                captured = pool.submit(
                    command, observer, ["python3", "-c", capture], timeout=15
                )
                time.sleep(1)
                command(
                    host,
                    [
                        "sudo",
                        "-n",
                        "ip",
                        "address",
                        "add",
                        a.vip + "/" + str(subnet.prefixlen),
                        "dev",
                        dev,
                    ],
                )
                active = (owner, dev)
                garp = command(
                    host,
                    ["sudo", "-n", "arping", "-U", "-c", "3", "-I", dev, a.vip],
                    timeout=10,
                )
                probe = (
                    """import subprocess,json
p=subprocess.run(['ping','-n','-c','5','-W','2',%r],capture_output=True,text=True)
print(json.dumps({'stdout':p.stdout,'stderr':p.stderr,'returncode':p.returncode}))"""
                    % a.vip
                )
                ping = json.loads(
                    command(observer, ["python3", "-c", probe], timeout=15)
                )
                result["steps"].append(
                    {
                        "owner": owner,
                        "garp": garp,
                        "ping": ping,
                        "capture": json.loads(captured.result()),
                        "neighbor": json.loads(
                            command(observer, ["ip", "-j", "neigh", "show", a.vip])
                        ),
                        "owner_link": json.loads(
                            command(host, ["ip", "-j", "link", "show", dev])
                        ),
                    }
                )
            Path(a.output).write_text(json.dumps(result, indent=2))
            print(owner, ping["stdout"][-200:], flush=True)
    finally:
        if active:
            command(
                top["hosts"][active[0]],
                [
                    "sudo",
                    "-n",
                    "ip",
                    "address",
                    "del",
                    a.vip + "/" + str(subnet.prefixlen),
                    "dev",
                    active[1],
                ],
            )


if __name__ == "__main__":
    main()
