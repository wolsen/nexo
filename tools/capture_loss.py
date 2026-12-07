#!/usr/bin/env python3
"""Capture the initial baseline loss investigation on both tunnel endpoints."""

import concurrent.futures
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab_fabric.remote import command

CAPTURE = r"""import subprocess, signal, json

p = subprocess.Popen(
    ["tcpdump", "-i", "any", "-nn", "-tt", "-l", "-vv", "udp port 4789 or icmp"],
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
    text=True,
)
try:
    out, err = p.communicate(timeout=20)
except subprocess.TimeoutExpired:
    p.send_signal(signal.SIGINT)
    out, err = p.communicate(timeout=5)
print(json.dumps({"stdout": out, "stderr": err, "returncode": p.returncode}))
"""


def main():
    """Capture VXLAN/ICMP headers and probe loss on the fixed blades/gadomski pair.

    Reads sys.argv and writes reports or diagnostics; accepts no Python arguments.

    Returns:
        None: Results are written to stdout and/or the requested report files.
    """
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futures = {
            name: pool.submit(
                command,
                {"underlay_address": address},
                ["sudo", "-n", "python3", "-c", CAPTURE],
                timeout=30,
            )
            for name, address in [
                ("blades", "10.241.26.11"),
                ("gadomski", "10.241.1.34"),
            ]
        }
        time.sleep(2)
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
        "10.231.100.11",
    ],
    capture_output=True,
    text=True,
    timeout=18,
)
print(json.dumps({"stdout": p.stdout, "stderr": p.stderr, "returncode": p.returncode}))
"""
        result = json.loads(
            command(
                {"underlay_address": "10.241.1.34"},
                ["python3", "-c", probe],
                timeout=25,
            )
        )
        Path("evidence/captured-loss-ping.json").write_text(
            json.dumps(result, indent=2)
        )
        for name, future in futures.items():
            captured = json.loads(future.result())
            Path(f"evidence/{name}-loss-capture.json").write_text(
                json.dumps(captured, indent=2)
            )
            print(name, captured["stderr"])
        print(result["stdout"][-350:])


if __name__ == "__main__":
    main()
