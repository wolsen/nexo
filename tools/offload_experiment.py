#!/usr/bin/env python3
"""Review first; --apply temporarily changes a physical NIC and needs approval."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab_fabric.remote import command

REMOTE = '''import ipaddress, json, pathlib, re, subprocess, sys, time, uuid

q = json.load(sys.stdin)
ipaddress.ip_address(q["target"])
if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,15}", q["device"]):
    raise ValueError("invalid interface")


def run(args, check=True):
    """Run a bounded diagnostic command on the physical-NIC experiment host.

    Args:
        args (list[str]): Executable and individual arguments.
        check (bool): Raise RuntimeError on nonzero exit when true.

    Returns:
        dict[str, object]: returncode, stdout and stderr; execution is limited to 45 seconds.
    """
    p = subprocess.run(args, capture_output=True, text=True, timeout=45)
    if check and p.returncode:
        raise RuntimeError(p.stderr)
    return {"returncode": p.returncode, "stdout": p.stdout, "stderr": p.stderr}


def features():
    """Read all reported offload states for the selected physical interface.

    Returns:
        dict[str, dict]: Feature names mapped to value (on/off) and fixed (bool).
    """
    text = run(["ethtool", "-k", q["device"]])["stdout"]
    out = {}
    for line in text.splitlines():
        m = re.match(r"\\s*([\\w-]+): (on|off)(.*)", line)
        if m:
            out[m[1]] = {"value": m[2], "fixed": "[fixed]" in m[3]}
    return out


before = features()
order = [
    "tx-checksum-ip-generic",
    "rx-checksumming",
    "generic-segmentation-offload",
    "tcp-segmentation-offload",
    "generic-receive-offload",
    "tx-udp_tnl-segmentation",
    "tx-udp_tnl-csum-segmentation",
]
selected = {
    k: before[k]["value"] for k in order if k in before and not before[k]["fixed"]
}
result = {
    "device": q["device"],
    "target": q["target"],
    "before": before,
    "changes": selected,
    "recovery": "host-local systemd timer restores recorded flags after 120 seconds",
}
if not q["apply"]:
    print(json.dumps(result))
    sys.exit(0)


def probes():
    """Collect three 100-packet DF ping runs to the selected overlay target.

    Returns:
        list[dict]: Raw command results, including failed pings for loss comparison.
    """
    return [
        run(
            [
                "ping",
                "-n",
                "-c",
                "100",
                "-i",
                ".1",
                "-W",
                "1",
                "-M",
                "do",
                "-s",
                "1422",
                q["target"],
            ],
            False,
        )
        for _ in range(3)
    ]


result["baseline"] = probes()
root = pathlib.Path("/run/lab-fabric-offload-" + uuid.uuid4().hex)
root.mkdir(mode=0o700)
state = root / "state.json"
state.write_text(
    json.dumps(
        {
            "device": q["device"],
            "features": selected,
            "all_features": {
                k: v["value"] for k, v in before.items() if not v["fixed"]
            },
        }
    )
)
state.chmod(0o600)
restore = root / "restore.py"
restore.write_text(r\'\'\'import json, re, subprocess, sys

s = json.load(open(sys.argv[1]))


def setflag(k, v):
    """Restore one recorded ethtool feature on the saved interface.

    Args:
        k (str): Feature name from the saved restoration state.
        v (str): Recorded on or off value.

    Returns:
        None: Applies the feature; unsuccessful restoration raises CalledProcessError.
    """
    subprocess.run(
        ["ethtool", "-K", s["device"], k, v], check=True, capture_output=True
    )


for k, v in s["features"].items():
    setflag(k, v)
for attempt in range(3):
    text = subprocess.check_output(["ethtool", "-k", s["device"]], text=True)
    current = dict(re.findall(r"^\\s*([\\w-]+): (on|off)", text, re.M))
    differences = {k: v for k, v in s["all_features"].items() if current.get(k) != v}
    if not differences:
        break
    for k, v in differences.items():
        setflag(k, v)
else:
    raise RuntimeError("dependent offload flags did not converge")
\'\'\')
restore.chmod(0o600)
unit = "lab-fabric-offload-" + uuid.uuid4().hex
run(
    [
        "systemd-run",
        "--unit=" + unit,
        "--on-active=120s",
        "--timer-property=AccuracySec=1s",
        "python3",
        str(restore),
        str(state),
    ]
)
try:
    for key in selected:
        run(["ethtool", "-K", q["device"], key, "off"])
    result["disabled"] = features()
    result["software_probes"] = probes()
finally:
    run(["python3", str(restore), str(state)])
    run(["systemctl", "stop", unit + ".timer"])
result["restored"] = features()
result["restored_exactly"] = result["restored"] == before
result["after_restore"] = probes()
print(json.dumps(result))
'''


def main():
    """Inspect or temporarily disable selected physical-NIC offloads and collect evidence.

    Reads sys.argv and writes reports or diagnostics; accepts no Python arguments.
    Physical changes require --apply and explicit operator authorization.

    Returns:
        None: Results are written to stdout and/or the requested report files.
    """
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--host", required=True)
    p.add_argument("--device", required=True)
    p.add_argument("--target-overlay", required=True)
    p.add_argument("--apply", action="store_true")
    p.add_argument("--output", required=True)
    a = p.parse_args()
    x = command(
        {"underlay_address": a.host},
        ["sudo", "-n", "python3", "-c", REMOTE],
        data=json.dumps(
            {"device": a.device, "target": a.target_overlay, "apply": a.apply}
        ),
        timeout=180,
    )
    Path(a.output).write_text(x + "\n")
    r = json.loads(x)
    print(
        json.dumps(
            {k: r[k] for k in ["device", "target", "changes", "recovery"]}, indent=2
        )
    )
    if a.apply:
        print("Restored exactly:", r["restored_exactly"])


if __name__ == "__main__":
    main()
