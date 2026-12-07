#!/usr/bin/env python3
"""Historical native UDP echo experiment with fixed lab endpoints; run explicitly only."""

import concurrent.futures
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab_fabric.remote import command

SERVER = r"""import socket, time, json

s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.bind(("10.241.26.11", 25001))
s.settimeout(1)
count = 0
end = time.monotonic() + 30
while time.monotonic() < end:
    try:
        data, peer = s.recvfrom(65535)
        s.sendto(data, peer)
        count += 1
    except socket.timeout:
        pass
print(json.dumps({"received": count}))
"""
CLIENT = r"""import socket, time, json

s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.settimeout(0.08)
missing = []
rtts = []
for i in range(200):
    data = i.to_bytes(4, "big") + b"x" * 1468
    start = time.monotonic()
    s.sendto(data, ("10.241.26.11", 25001))
    try:
        response, _ = s.recvfrom(65535)
        if response != data:
            missing.append(i)
        else:
            rtts.append((time.monotonic() - start) * 1000)
    except socket.timeout:
        missing.append(i)
    time.sleep(max(0, 0.1 - (time.monotonic() - start)))
print(json.dumps({"sent": 200, "missing": missing, "rtt_ms": rtts}))
"""


def main():
    """Measure native UDP echoes between the fixed historical endpoint addresses.

    Reads sys.argv and writes reports or diagnostics; accepts no Python arguments.

    Returns:
        None: Results are written to stdout and/or the requested report files.
    """
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        server = pool.submit(
            command,
            {"underlay_address": "10.241.26.11"},
            ["python3", "-c", SERVER],
            timeout=40,
        )
        time.sleep(2)
        result = {
            "client": json.loads(
                command(
                    {"underlay_address": "10.241.1.34"},
                    ["python3", "-c", CLIENT],
                    timeout=30,
                )
            ),
            "server": json.loads(server.result()),
        }
        Path("evidence/native-udp-echo.json").write_text(json.dumps(result, indent=2))
        print("received", result["server"], "missing", result["client"]["missing"])


if __name__ == "__main__":
    main()
