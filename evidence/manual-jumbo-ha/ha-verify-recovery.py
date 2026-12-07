#!/usr/bin/env python3
"""Verify guest access and retained volume markers after the two HA experiments.

Run on Beldam using uv with the protected admin openrc sourced. This reads the
owned volume, verifies both pre-HA and final HA markers, and then detaches it.
"""

import json
import shlex
import subprocess
import time
from pathlib import Path

WORK = Path.home() / "nexojumbo"
STATE = json.loads((WORK / "instance-test-state.json").read_text())
BASELINE = json.loads((WORK / "functional-test-results.json").read_text())
CLIENT = str(Path.home() / ".local/bin/openstack")
CONFIG = json.loads((WORK / "ha-config.json").read_text())
RESULT = WORK / "ha-final-guest-results.json"
output = {"guests": {}}


def command(
    args: list[str], data: str | None = None, timeout: int = 60
) -> subprocess.CompletedProcess:
    """Execute a bounded command without printing credentials.

    Args:
        args (list[str]): Executable and individual arguments.
        data (str | None): Optional standard input, used for the guest read probe.
        timeout (int): Maximum command duration in seconds.

    Returns:
        subprocess.CompletedProcess: Captured text output and exit status.
    """
    return subprocess.run(
        args, input=data, text=True, capture_output=True, timeout=timeout
    )


def guest(
    host: str, args: list[str], data: str | None = None
) -> subprocess.CompletedProcess:
    """Execute a command on a recorded test guest via its floating IP.

    Args:
        host (str): Compute FQDN selecting the guest from saved fixture state.
        args (list[str]): Remote executable and arguments.
        data (str | None): Optional standard input for the read-only volume check.

    Returns:
        subprocess.CompletedProcess: Captured SSH status and text output.
    """
    return command(
        [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=5",
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            "UserKnownHostsFile=" + str(WORK / "guest-known-hosts"),
            "-i",
            str(WORK / "instance-key"),
            "ubuntu@" + STATE["servers"][host]["floating_ip"],
            shlex.join(args),
        ],
        data=data,
    )


for host in STATE["servers"]:
    r = guest(host, ["cat", "/var/lib/cloud/data/instance-id"])
    output["guests"][host] = {
        "returncode": r.returncode,
        "identity_matches": r.stdout.strip() == STATE["servers"][host]["id"],
        "stderr": r.stderr,
    }
RESULT.write_text(json.dumps(output, indent=2))
assert all(
    x["returncode"] == 0 and x["identity_matches"] for x in output["guests"].values()
)
rows = [
    json.loads(line)
    for line in (WORK / (CONFIG["phase"] + "-monitor.jsonl")).read_text().splitlines()
]
last = next(row for row in reversed(rows) if row["checks"]["volume"]["returncode"] == 0)
expected_ha = json.loads(last["checks"]["volume"]["stdout"])["sha256"]
volume_id = BASELINE["volume"]["id"]
program = r"""import json,hashlib,subprocess
volume_id=VOLUME_ID
items=json.loads(subprocess.check_output(['lsblk','-J','-b','-o','PATH,SIZE,TYPE,MOUNTPOINTS,SERIAL'],text=True))['blockdevices']
candidates=[d for d in items if d['type']=='disk' and d['size']==1073741824 and len((d.get('serial') or '').replace('-',''))>=8 and volume_id.replace('-','').startswith((d.get('serial') or '').replace('-','')) and not d.get('children') and not any(d.get('mountpoints') or [])]
assert len(candidates)==1
with open(candidates[0]['path'],'rb',buffering=0) as disk:
 disk.seek(1048576);original=hashlib.sha256(disk.read(65536)).hexdigest()
 disk.seek(2097152);ha=hashlib.sha256(disk.read(4096)).hexdigest()
print(json.dumps({'original_sha256':original,'ha_sha256':ha}))
""".replace("VOLUME_ID", repr(volume_id))
r = guest(CONFIG["volume_host"], ["sudo", "python3", "-"], data=program)
assert r.returncode == 0, r.stderr
output["volume_readback"] = json.loads(r.stdout)
output["volume_readback"]["original_matches"] = (
    output["volume_readback"]["original_sha256"]
    == BASELINE["volume"]["write"]["expected_sha256"]
)
output["volume_readback"]["ha_matches"] = (
    output["volume_readback"]["ha_sha256"] == expected_ha
)
RESULT.write_text(json.dumps(output, indent=2))
assert (
    output["volume_readback"]["original_matches"]
    and output["volume_readback"]["ha_matches"]
)
r = command(
    [
        CLIENT,
        "server",
        "remove",
        "volume",
        STATE["servers"][CONFIG["volume_host"]]["id"],
        volume_id,
    ]
)
assert r.returncode == 0, r.stderr
for _ in range(30):
    r = command([CLIENT, "volume", "show", volume_id, "-f", "json"])
    if r.returncode == 0 and json.loads(r.stdout)["status"] == "available":
        output["volume_final_status"] = "available"
        break
    time.sleep(2)
output["passed"] = output.get("volume_final_status") == "available"
RESULT.write_text(json.dumps(output, indent=2) + "\n")
RESULT.chmod(0o600)
assert output["passed"]
print("All three guest identities and both volume markers passed; volume detached.")
