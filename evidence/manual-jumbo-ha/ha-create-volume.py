#!/usr/bin/env python3
"""Attempt one new volume during a recorded single-node reboot.

Run using uv on the test node with the protected admin openrc sourced. The
script waits for the selected host to stop replying, submits one volume-create
request, and records whether the volume becomes available while that host is
still unreachable. It never repeats an ambiguous create request or deletes data.
"""

import argparse
import datetime
import json
import subprocess
import time
from pathlib import Path

WORK = Path.home() / "nexojumbo"
CONFIG = json.loads((WORK / "ha-config.json").read_text())
PARSER = argparse.ArgumentParser(description=__doc__)
PARSER.add_argument(
    "--after-failover",
    action="store_true",
    help="Require three healthy catalog probes and use a distinct result/volume name",
)
ARGS = PARSER.parse_args()
if ARGS.after_failover:
    CONFIG["phase"] += "-after-failover"
CLIENT = str(Path.home() / ".local/bin/openstack")
OUTPUT = WORK / (CONFIG["phase"] + "-volume-create.json")
STATE = {"phase": CONFIG["phase"], "name": "nexojumbo-" + CONFIG["phase"]}


def utc() -> str:
    """Return the current UTC timestamp; takes no arguments.

    Returns:
        str: Timezone-aware ISO timestamp for cross-checking the fault timeline.
    """
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def save() -> None:
    """Persist the evidence after each transition; takes no arguments.

    Returns:
        None: Writes the protected result file without authentication material.
    """
    OUTPUT.write_text(json.dumps(STATE, indent=2) + "\n")
    OUTPUT.chmod(0o600)


def run(args: list[str], timeout: int = 30) -> dict:
    """Run one bounded probe or API command.

    Args:
        args (list[str]): Executable and individually separated arguments.
        timeout (int): Maximum command duration in seconds.

    Returns:
        dict: Timestamp, return code, and bounded stdout/stderr or timeout flag.
    """
    started = utc()
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return {
            "started_utc": started,
            "finished_utc": utc(),
            "returncode": result.returncode,
            "stdout": result.stdout[-12000:],
            "stderr": result.stderr[-1000:],
        }
    except subprocess.TimeoutExpired:
        return {
            "started_utc": started,
            "finished_utc": utc(),
            "returncode": 124,
            "timeout": True,
        }


def host_probe() -> dict:
    """Probe the host selected for this fault; takes no arguments.

    Returns:
        dict: Bounded ICMP result for comparison with the recorded reboot event.
    """
    return run(["ping", "-n", "-c", "1", "-W", "2", CONFIG["fault_address"]], 4)


assert not OUTPUT.exists(), "Preserve previous fault evidence before running again"
STATE["started_utc"] = utc()
save()
if ARGS.after_failover:
    STATE["recovered_api_checks"] = []
    for _ in range(3):
        check = run([CLIENT, "service", "list", "-f", "json"], 25)
        STATE["recovered_api_checks"].append(check)
        save()
        if check["returncode"] or len(json.loads(check["stdout"])) != 9:
            STATE["skipped"] = "API baseline was not healthy; no create submitted"
            save()
            raise SystemExit(0)
    if host_probe()["returncode"] == 0:
        STATE["skipped"] = "Faulted host already returned; no create submitted"
        save()
        raise SystemExit(0)
deadline = time.monotonic() + 300
misses = 0
while time.monotonic() < deadline:
    result = host_probe()
    misses = misses + 1 if result["returncode"] else 0
    if misses >= 2:
        STATE["host_before_create"] = result
        break
    time.sleep(2)
else:
    STATE["skipped"] = "Host never became unreachable; no volume was created"
    save()
    raise SystemExit(0)

STATE["create"] = run(
    [CLIENT, "volume", "create", "--size", "1", STATE["name"], "-f", "json"], 60
)
save()
if STATE["create"]["returncode"]:
    STATE["outcome"] = "Create failed or timed out; request was not repeated"
    save()
    raise SystemExit(0)
volume = json.loads(STATE["create"]["stdout"])
STATE["volume_id"] = volume["id"]
save()
deadline = time.monotonic() + 180
while time.monotonic() < deadline:
    result = run([CLIENT, "volume", "show", STATE["volume_id"], "-f", "json"], 30)
    STATE["last_status"] = result
    if result["returncode"] == 0:
        volume = json.loads(result["stdout"])
        if volume["status"] == "available":
            STATE["available_utc"] = utc()
            STATE["host_when_available"] = host_probe()
            STATE["available_while_host_unreachable"] = (
                STATE["host_when_available"]["returncode"] != 0
            )
            save()
            break
        if volume["status"].startswith("error"):
            STATE["outcome"] = volume["status"]
            save()
            break
    save()
    time.sleep(3)
else:
    STATE["outcome"] = "Volume did not become available within observation window"
    save()
print(
    json.dumps(
        {
            key: STATE[key]
            for key in [
                "phase",
                "volume_id",
                "available_while_host_unreachable",
                "outcome",
            ]
            if key in STATE
        }
    )
)
