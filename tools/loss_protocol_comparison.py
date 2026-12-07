#!/usr/bin/env python3
"""Compare low-rate native and overlay UDP loss without NIC changes."""

import concurrent.futures
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab_fabric.remote import command


def main():
    """Compare native and overlay UDP loss on the fixed historical host pair.

    Reads sys.argv and writes reports or diagnostics; accepts no Python arguments.

    Returns:
        None: Results are written to stdout and/or the requested report files.
    """
    result = {}
    for name, address in [
        ("native", "10.241.26.11"),
        ("direct", "10.231.106.11"),
        ("bridge", "10.231.100.11"),
    ]:
        result[name] = []
        for trial in range(3):
            with concurrent.futures.ThreadPoolExecutor() as pool:
                server = pool.submit(
                    command,
                    {"underlay_address": "10.241.26.11"},
                    ["iperf3", "-s", "-1", "-B", address, "-p", "25002", "-J"],
                    timeout=30,
                )
                time.sleep(1)
                client = json.loads(
                    command(
                        {"underlay_address": "10.241.1.34"},
                        [
                            "iperf3",
                            "-c",
                            address,
                            "-p",
                            "25002",
                            "-u",
                            "-b",
                            "1M",
                            "-l",
                            "1200",
                            "-t",
                            "5",
                            "-J",
                        ],
                        timeout=20,
                    )
                )
                observed = json.loads(server.result())
            result[name].append({"client": client, "server": observed})
            print(name, trial, client.get("end"), flush=True)
        Path("evidence/loss-protocol-comparison.json").write_text(
            json.dumps(result, indent=2)
        )


if __name__ == "__main__":
    main()
