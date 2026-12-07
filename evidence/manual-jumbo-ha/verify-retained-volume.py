#!/usr/bin/env python3
"""Read both owned volume markers from the surviving VM after HA monitoring.

Run with uv on the test node. This verifies durability while leaving the volume
attached. It does not establish recovery of the rebooted host or its guest.
"""

import json
import shlex
import subprocess
from pathlib import Path

WORK = Path.home() / "nexojumbo"
CONFIG = json.loads((WORK / "ha-config.json").read_text())
STATE = json.loads((WORK / "instance-test-state.json").read_text())
BASELINE = json.loads((WORK / "functional-test-results.json").read_text())
ROWS = [
    json.loads(line)
    for line in (WORK / (CONFIG["phase"] + "-monitor.jsonl")).read_text().splitlines()
]
LAST = next(r for r in reversed(ROWS) if r["checks"]["volume"]["returncode"] == 0)
EXPECTED_HA = json.loads(LAST["checks"]["volume"]["stdout"])["sha256"]
VOLUME_ID = BASELINE["volume"]["id"]
PROGRAM = r"""import hashlib,json,subprocess
volume_id=VOLUME_ID
items=json.loads(subprocess.check_output(['lsblk','-J','-b','-o','PATH,SIZE,TYPE,MOUNTPOINTS,SERIAL'],text=True))['blockdevices']
candidates=[d for d in items if d['type']=='disk' and d['size']==1073741824 and len((d.get('serial') or '').replace('-',''))>=8 and volume_id.replace('-','').startswith((d.get('serial') or '').replace('-','')) and not d.get('children') and not any(d.get('mountpoints') or [])]
assert len(candidates)==1,'Cannot safely identify the owned volume'
with open(candidates[0]['path'],'rb',buffering=0) as disk:
 disk.seek(1048576);original=hashlib.sha256(disk.read(65536)).hexdigest()
 disk.seek(2097152);ha=hashlib.sha256(disk.read(4096)).hexdigest()
print(json.dumps({'original_sha256':original,'ha_sha256':ha}))
""".replace("VOLUME_ID", repr(VOLUME_ID))
RESULT = subprocess.run(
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
        "ubuntu@" + STATE["servers"][CONFIG["volume_host"]]["floating_ip"],
        shlex.join(["sudo", "python3", "-"]),
    ],
    input=PROGRAM,
    text=True,
    capture_output=True,
    timeout=45,
)
assert RESULT.returncode == 0, RESULT.stderr
OUTPUT = json.loads(RESULT.stdout)
OUTPUT.update(
    {
        "volume_id": VOLUME_ID,
        "host": CONFIG["volume_host"],
        "phase": CONFIG["phase"],
        "last_successful_sequence": LAST["sequence"],
        "original_matches": OUTPUT["original_sha256"]
        == BASELINE["volume"]["write"]["expected_sha256"],
        "ha_matches": OUTPUT["ha_sha256"] == EXPECTED_HA,
        "left_attached": True,
    }
)
OUTPUT["passed"] = OUTPUT["original_matches"] and OUTPUT["ha_matches"]
PATH = WORK / (CONFIG["phase"] + "-retained-volume.json")
PATH.write_text(json.dumps(OUTPUT, indent=2) + "\n")
PATH.chmod(0o600)
assert OUTPUT["passed"]
print("Both retained volume markers match; volume remains attached.")
