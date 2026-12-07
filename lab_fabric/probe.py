"""Directed, non-fragmenting ICMP payload probing with raw evidence."""

import json
from concurrent.futures import ThreadPoolExecutor

from .remote import command

# Runs on each source so workstation routing cannot masquerade as VTEP routing.
PROBE = r'''import ipaddress, json, subprocess, sys

request = json.load(sys.stdin)
source = request["source"]
results = {}
for peer in request["peers"]:
    version = ipaddress.ip_address(peer).version
    header = 28 if version == 4 else 48
    route = subprocess.run(
        ["ip", "-j", "route", "get", peer, "from", source],
        capture_output=True,
        text=True,
    )
    entry = {"route": route.stdout, "route_error": route.stderr, "trials": []}
    results[peer] = entry
    if route.returncode:
        entry["error"] = "no route"
        continue
    dev = json.loads(route.stdout)[0]["dev"]
    link = json.loads(
        subprocess.check_output(["ip", "-j", "link", "show", "dev", dev], text=True)
    )[0]
    requested = request.get("size")
    ceiling = requested if requested is not None else link["mtu"]
    if requested is not None and link["mtu"] < requested:
        entry["error"] = "source interface MTU is below requested size"
        continue
    floor = 576 if version == 4 else 1280

    def probe(size):
        """Record a nonfragmenting ICMP size trial for the current source and peer.

        Args:
            size (int): Total IP packet size in bytes, including IP and ICMP headers.

        Returns:
            bool: True only when ping succeeds and reports zero packet loss.
        """
        p = subprocess.run(
            [
                "ping",
                "-" + str(version),
                "-n",
                "-I",
                source,
                "-M",
                "probe" if requested is not None else "do",
                "-c",
                "3",
                "-i",
                "0.2",
                "-w",
                "6",
                "-W",
                "2",
                "-s",
                str(size - header),
                peer,
            ],
            capture_output=True,
            text=True,
            timeout=12,
        )
        entry["trials"].append(
            {
                "ip_size": size,
                "exit_code": p.returncode,
                "stdout": p.stdout,
                "stderr": p.stderr,
            }
        )
        # Require zero loss. A loss/failure is not necessarily an MTU error.
        return p.returncode == 0 and " 0% packet loss" in p.stdout

    if requested is not None:
        if probe(requested):
            entry["verified_ip_size"] = requested
        else:
            entry["error"] = "requested size failed; loss/filtering may imitate an MTU limit"
        continue
    if not probe(floor):
        entry["error"] = "minimum-size ICMP probe failed; PMTU unknown"
        continue
    low, high = floor, ceiling
    if probe(high):
        entry.update(
            {
                "verified_ip_size": high,
                "ceiling": ceiling,
                "limited_by": "source-interface",
            }
        )
        continue
    while high - low > 1:
        middle = (low + high) // 2
        if probe(middle):
            low = middle
        else:
            high = middle
    entry.update(
        {
            "verified_ip_size": low,
            "first_unverified_size": high,
            "ceiling": ceiling,
            "limited_by": "probe failure; inspect ICMP evidence to distinguish PMTU from loss/filtering",
        }
    )
print(json.dumps(results))
'''


def pmtu(topology, size=None, hosts=None):
    """Probe directed underlay packet sizes from every configured host.

    Results are bounded by the source interface MTU. Loss or filtering can imitate
    a PMTU limit; inspect raw evidence before setting underlay_pmtu.

    Args:
        topology (dict[str, object]): Parsed version-1 topology; see docs/command-reference.md for fields.
        size (int | None): Exact privileged DF probe size, or None for read-only size search.
        hosts (dict | None): Selected source hosts, or None for all topology hosts.

    Returns:
        dict[str, dict]: Per-source/per-peer raw routes, ICMP trials and verified packet sizes.
    """

    def measure(item):
        """Probe one source against every peer in the topology.

        Args:
            item (tuple[str, dict]): Source name and SSH connection settings.

        Returns:
            tuple[str, dict]: Source name and per-peer probe evidence.
        """
        name, host = item
        peers = [
            h["underlay_address"] for n, h in topology["hosts"].items() if n != name
        ]
        args = ["python3", "-c", PROBE]
        if size is not None:
            args = ["sudo", "-n", *args]
        result = json.loads(
            command(
                host,
                args,
                data=json.dumps(
                    {"source": host["underlay_address"], "peers": peers, "size": size}
                ),
                timeout=max(60, len(peers) * (15 if size is not None else 180)),
            )
        )
        return name, result

    with ThreadPoolExecutor(max_workers=8) as pool:
        return dict(
            pool.map(
                measure, (hosts if hosts is not None else topology["hosts"]).items()
            )
        )
