#!/usr/bin/env python3
"""Two-host Ethernet forwarding probes with a simultaneous isolation listener."""

import concurrent.futures
import json
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab_fabric.remote import command

LISTEN = r"""import socket, struct, time, json, sys

interface, token = sys.argv[1:]
s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(3))
s.bind((interface, 0))
s.setsockopt(263, 1, struct.pack("IHH8s", socket.if_nametoindex(interface), 1, 0, b""))
s.settimeout(0.5)
end = time.monotonic() + 8
packets = []
while time.monotonic() < end:
    try:
        packet = s.recv(65535)
        if token.encode() in packet:
            packets.append(
                {
                    "destination": packet[:6].hex(":"),
                    "source": packet[6:12].hex(":"),
                    "length": len(packet),
                }
            )
    except socket.timeout:
        pass
print(json.dumps(packets))
"""
SEND = r"""import socket, sys, json, time

interface, token = sys.argv[1:]
s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW)
s.bind((interface, 0))
source = s.getsockname()[4]
for destination in ["ff:ff:ff:ff:ff:ff", "01:00:5e:00:00:7b", "02:12:34:56:78:99"]:
    frame = (
        bytes.fromhex(destination.replace(":", ""))
        + source
        + bytes.fromhex("88b5")
        + token.encode()
    )
    s.send(frame.ljust(64, b"\0"))
    time.sleep(0.2)
print(json.dumps({"sent": 3}))
"""


def main():
    """Send tagged broadcast, multicast and unknown-unicast frames across two fixed hosts.

    Reads sys.argv and writes reports or diagnostics; accepts no Python arguments.

    Returns:
        None: Results are written to stdout and/or the requested report files.
    """
    source = {"underlay_address": "10.241.26.11"}
    destination = {"underlay_address": "10.241.1.34"}
    result = {}
    for network, interface, other in [
        ("management", "lfb607fb3959", "lfv51979a724"),
        ("external", "lfv51979a724", "lfb607fb3959"),
    ]:
        token = uuid.uuid4().hex
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            receiving = pool.submit(
                command,
                destination,
                ["sudo", "-n", "python3", "-c", LISTEN, interface, token],
                timeout=15,
            )
            isolated = pool.submit(
                command,
                destination,
                ["sudo", "-n", "python3", "-c", LISTEN, other, token],
                timeout=15,
            )
            time.sleep(2)
            sent = json.loads(
                command(source, ["sudo", "-n", "python3", "-c", SEND, interface, token])
            )
            result[network] = {
                "sent": sent,
                "received": json.loads(receiving.result()),
                "other_network": json.loads(isolated.result()),
            }
    Path("evidence/baseline-l2-probes.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))
    expected = {"ff:ff:ff:ff:ff:ff", "01:00:5e:00:00:7b", "02:12:34:56:78:99"}
    if not all(
        {p["destination"] for p in r["received"]} == expected and not r["other_network"]
        for r in result.values()
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
