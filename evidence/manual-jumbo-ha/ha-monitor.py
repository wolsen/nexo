#!/usr/bin/env python3
"""Monitor this reserved cloud during a controlled node reboot.

Run on the separate test node with uv and the protected admin openrc sourced. Results contain
statuses, timings and test hashes, never authentication tokens. The owned 1 GiB
acceptance volume must already be attached to the selected surviving VM. Writes are limited
to a 4 KiB marker at offset 2 MiB after serial, size and mount checks.
"""

import concurrent.futures
import datetime
import json
import shlex
import subprocess
import time
from pathlib import Path

WORK = Path.home() / "nexojumbo"
STATE = json.loads((WORK / "instance-test-state.json").read_text())
VOLUME_ID = json.loads((WORK / "functional-test-results.json").read_text())["volume"][
    "id"
]
CLIENT = str(Path.home() / ".local/bin/openstack")
CONFIG = json.loads((WORK / "ha-config.json").read_text())
VOLUME_CODE = r"""import hashlib,json,os,subprocess
volume_id=VOLUME_ID
sequence=SEQUENCE
items=json.loads(subprocess.check_output(['lsblk','-J','-b','-o','PATH,SIZE,TYPE,MOUNTPOINTS,SERIAL'],text=True))['blockdevices']
candidates=[d for d in items if d['type']=='disk' and d['size']==1073741824 and len((d.get('serial') or '').replace('-',''))>=8 and volume_id.replace('-','').startswith((d.get('serial') or '').replace('-','')) and not d.get('children') and not any(d.get('mountpoints') or [])]
assert len(candidates)==1,'Cannot safely identify owned volume'
marker=(('nexo-ha-%d\n'%sequence).encode()*512)[:4096].ljust(4096,b'\0')
with open(candidates[0]['path'],'r+b',buffering=0) as disk:
 disk.seek(2097152);disk.write(marker);os.fsync(disk.fileno());disk.seek(2097152);actual=disk.read(4096)
assert actual==marker,'Readback mismatch'
print(json.dumps({'sequence':sequence,'sha256':hashlib.sha256(actual).hexdigest(),'device':candidates[0]['path']}))
"""


def run(args: list[str], timeout: int = 20, data: str | None = None) -> dict:
    """Run a bounded probe and return captured evidence.

    Args:
        args (list[str]): Executable and argument strings.
        timeout (int): Maximum duration in seconds.
        data (str | None): Optional standard input for the guest volume probe.

    Returns:
        dict: Return code, elapsed seconds, and bounded stdout/stderr.
    """
    start = time.monotonic()
    try:
        result = subprocess.run(
            args, input=data, capture_output=True, text=True, timeout=timeout
        )
        return {
            "returncode": result.returncode,
            "seconds": time.monotonic() - start,
            "stdout": result.stdout[-2000:],
            "stderr": result.stderr[-1000:],
        }
    except subprocess.TimeoutExpired:
        return {"returncode": 124, "seconds": time.monotonic() - start, "timeout": True}


def guest(host: str, args: list[str], data: str | None = None) -> dict:
    """Probe an existing owned guest using its recorded floating IP and key.

    Args:
        host (str): Compute FQDN identifying the test VM.
        args (list[str]): Guest command and arguments.
        data (str | None): Optional Python program sent on standard input.

    Returns:
        dict: Bounded SSH probe result from run().
    """
    return run(
        [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=3",
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            "UserKnownHostsFile=" + str(WORK / "guest-known-hosts"),
            "-i",
            str(WORK / "instance-key"),
            "ubuntu@" + STATE["servers"][host]["floating_ip"],
            shlex.join(args),
        ],
        timeout=15,
        data=data,
    )


def probe(name: str, sequence: int) -> tuple[str, dict]:
    """Execute one independent availability or durable-volume probe.

    Args:
        name (str): Controlled probe name selected by the main loop.
        sequence (int): Current round number, embedded in the volume marker.

    Returns:
        tuple[str, dict]: Probe name and captured result.
    """
    if name == "api":
        result = run([CLIENT, "service", "list", "-f", "json"], timeout=25)
        if result["returncode"] == 0:
            result["service_count"] = len(json.loads(result.pop("stdout")))
    elif name == "http":
        result = run(
            [
                "curl",
                "-sS",
                "-o",
                "/dev/null",
                "--max-time",
                "5",
                "-w",
                "%{http_code}",
                CONFIG["auth_url"],
            ],
            timeout=7,
        )
    elif name == "volume":
        code = VOLUME_CODE.replace("VOLUME_ID", repr(VOLUME_ID)).replace(
            "SEQUENCE", str(sequence)
        )
        result = guest(CONFIG["volume_host"], ["sudo", "python3", "-"], data=code)
    elif name == "fault_host":
        result = run(
            ["ping", "-n", "-c", "1", "-W", "2", CONFIG["fault_address"]], timeout=4
        )
    else:
        result = guest(name, ["true"])
    return name, result


path = WORK / (CONFIG["phase"] + "-monitor.jsonl")
assert not path.exists(), "Preserve previous HA evidence before starting another run"
end = time.monotonic() + 720
with (
    path.open("w") as stream,
    concurrent.futures.ThreadPoolExecutor(max_workers=7) as pool,
):
    path.chmod(0o600)
    sequence = 0
    while (
        time.monotonic() < end
        and not (WORK / (CONFIG["phase"] + "-monitor.stop")).exists()
    ):
        started = time.monotonic()
        utc = datetime.datetime.now(datetime.timezone.utc).isoformat()
        names = ["api", "http", "volume", "fault_host", *STATE["servers"]]
        futures = [pool.submit(probe, name, sequence) for name in names]
        checks = dict(f.result() for f in futures)
        row = {
            "sequence": sequence,
            "utc": utc,
            "checks": checks,
            "vip_neighbor": run(
                ["ip", "-j", "neigh", "show", CONFIG["vip"]], timeout=3
            ),
        }
        stream.write(json.dumps(row) + "\n")
        stream.flush()
        print(sequence, {k: v["returncode"] for k, v in checks.items()}, flush=True)
        sequence += 1
        time.sleep(max(0, 10 - (time.monotonic() - started)))
print("Monitor complete", flush=True)
