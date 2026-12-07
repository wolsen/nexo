#!/usr/bin/env python3
"""Check three owned VMs, cross-host packets, and a volume moved between hosts.

Run with uv on the test node after create-test-instances.py, with the protected
admin openrc sourced. Only the recorded test VMs and a newly created 1 GiB test
volume are modified. Raw volume writes require a matching serial, exact size,
no partitions and no mountpoints; the operating-system disks are excluded.
"""

import hashlib
import json
import os
import re
import shlex
import subprocess
import time
from pathlib import Path

WORK = Path.home() / "nexo64"
STATE = WORK / "instance-test-state.json"
RESULT = WORK / "functional-test-results.json"
CLIENT = str(Path.home() / ".local/bin/openstack")
state = json.loads(STATE.read_text())
assert state.get("instances_created")
results = {"guests": {}, "packet_checks": [], "volume": {}}


def save() -> None:
    """Save functional results after each completed check; takes no arguments.

    Returns:
        None: Writes the protected local result file.
    """
    RESULT.write_text(json.dumps(results, indent=2) + "\n")
    RESULT.chmod(0o600)


def cli(args: list[str], structured: bool = True) -> object:
    """Run an authenticated OpenStack command without exposing credentials.

    Args:
        args (list[str]): CLI command and options.
        structured (bool): Whether to request and decode JSON output.

    Returns:
        object: Decoded JSON, or stdout text for commands without a formatter.
    """
    result = subprocess.run(
        [CLIENT, *args, *(["-f", "json"] if structured else [])],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if result.returncode:
        raise RuntimeError(result.stderr[-1000:])
    return json.loads(result.stdout) if structured else result.stdout


def guest(
    host: str, args: list[str], data: str | None = None, timeout: int = 60
) -> subprocess.CompletedProcess:
    """Execute a command on the recorded VM through its floating IP.

    Args:
        host (str): Compute hostname identifying one VM in the saved state.
        args (list[str]): Guest command and arguments, quoted individually.
        data (str | None): Optional stdin, used for the reviewed volume test.
        timeout (int): Maximum process duration in seconds.

    Returns:
        subprocess.CompletedProcess: Captured command status and text output.
    """
    address = state["servers"][host]["floating_ip"]
    return subprocess.run(
        [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=5",
            "-o",
            "StrictHostKeyChecking=accept-new",
            "-o",
            "UserKnownHostsFile=" + str(WORK / "guest-known-hosts"),
            "-i",
            str(WORK / "instance-key"),
            "ubuntu@" + address,
            shlex.join(args),
        ],
        input=data,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def wait_volume(volume_id: str, wanted: str) -> dict:
    """Wait for an owned test volume to reach a requested attachment state.

    Args:
        volume_id (str): UUID created and recorded by this test.
        wanted (str): Expected Cinder status, available or in-use.

    Returns:
        dict: Volume details at the expected status; raises after five minutes.
    """
    deadline = time.monotonic() + 300
    while time.monotonic() < deadline:
        volume = cli(["volume", "show", volume_id])
        if volume["status"] == wanted:
            return volume
        if volume["status"].startswith("error"):
            raise RuntimeError(f'Volume entered {volume["status"]}')
        time.sleep(3)
    raise TimeoutError(f"Volume did not reach {wanted}")


os.umask(0o077)
mtu = int(state["network"]["mtu"])
private_ips = {}
for host, server in state["servers"].items():
    ips = set(re.findall(r"10\.235\.0\.\d+", json.dumps(server["ports"])))
    assert len(ips) == 1, f"Cannot identify unique tenant address for {host}"
    private_ips[host] = ips.pop()
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        response = guest(host, ["cat", "/var/lib/cloud/data/instance-id"])
        if response.returncode == 0:
            assert response.stdout.strip() == server["id"], "unexpected guest identity"
            break
        time.sleep(5)
    else:
        raise TimeoutError(f"Floating-IP SSH unavailable for {host}")
    response = guest(host, ["ip", "-j", "address"])
    assert response.returncode == 0
    addresses = json.loads(response.stdout)
    assert any(
        a.get("local") == private_ips[host]
        for link in addresses
        for a in link.get("addr_info", [])
    ), "guest address mismatch"
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        response = guest(host, ["sudo", "cloud-init", "status", "--format", "json"])
        cloud_init = json.loads(response.stdout)
        if cloud_init["status"] == "done":
            assert not cloud_init.get("errors"), cloud_init
            break
        if cloud_init.get("errors"):
            raise RuntimeError(f"Guest cloud-init errors: {cloud_init['errors']}")
        time.sleep(5)
    else:
        raise TimeoutError(f"Guest cloud-init did not finish: {host}")
    response = guest(
        host,
        [
            "python3",
            "-c",
            'import urllib.request; r=urllib.request.urlopen("https://cloud-images.ubuntu.com/", timeout=20); print(r.status)',
        ],
    )
    results["guests"][host] = {
        "server_id": server["id"],
        "floating_ip": server["floating_ip"],
        "private_ip": private_ips[host],
        "ssh_passed": True,
        "cloud_init": cloud_init,
        "addresses": addresses,
        "internet_https_status": response.stdout.strip(),
        "internet_https_passed": response.returncode == 0
        and response.stdout.strip() == "200",
    }
    save()
    print("guest ready", host, flush=True)
for host in state["servers"]:
    for peer in state["servers"]:
        if host == peer:
            continue
        response = guest(
            host,
            [
                "ping",
                "-n",
                "-M",
                "do",
                "-c",
                "20",
                "-i",
                ".1",
                "-W",
                "2",
                "-s",
                str(mtu - 28),
                private_ips[peer],
            ],
            timeout=35,
        )
        passed = response.returncode == 0 and " 0% packet loss" in response.stdout
        results["packet_checks"].append(
            {
                "source": host,
                "target": peer,
                "ip_size": mtu,
                "passed": passed,
                "stdout": response.stdout,
                "stderr": response.stderr,
                "returncode": response.returncode,
            }
        )
        save()
        print("guest packets", host, peer, passed, flush=True)
assert all(c["passed"] for c in results["packet_checks"]), "guest packet checks failed"
volume = cli(["volume", "create", "--size", "1", "nexo64-persistence-test"])
volume_id = volume["id"]
results["volume"] = {"id": volume_id, "size_gib": 1}
save()
wait_volume(volume_id, "available")
marker = (("Nexo manual 64-core acceptance " + volume_id + "\n") * 1024).encode()[
    :65536
]
expected_hash = hashlib.sha256(marker).hexdigest()
# The same reviewed program writes on Jasperoid and reads on Rebbi. Its guard
# validates the newly attached volume's serial and size before opening a disk.
program = r"""import hashlib,json,os,subprocess,time
volume_id=VOLUME_ID
marker=MARKER
mode=MODE
candidate=None
for attempt in range(30):
 data=json.loads(subprocess.check_output(['lsblk','-J','-b','-o','PATH,SIZE,TYPE,MOUNTPOINTS,SERIAL'],text=True))
 candidates=[]
 for disk in data['blockdevices']:
  serial=(disk.get('serial') or '').strip().replace('-','')
  if disk['type']=='disk' and disk['size']==1073741824 and len(serial)>=8 and volume_id.replace('-','').startswith(serial) and not disk.get('children') and not any(disk.get('mountpoints') or []):candidates.append(disk)
 if candidates:
  assert len(candidates)==1
  candidate=candidates[0];break
 time.sleep(2)
assert candidate,'cannot identify the newly attached test volume safely'
with open(candidate['path'],'r+b' if mode=='write' else 'rb',buffering=0) as disk:
 disk.seek(1048576)
 if mode=='write':disk.write(marker);os.fsync(disk.fileno());disk.seek(1048576)
 digest=hashlib.sha256(disk.read(len(marker))).hexdigest()
print(json.dumps({'device':candidate,'sha256':digest,'mode':mode}))
"""
for host, mode in [("jasperoid.maas", "write"), ("rebbi.maas", "read")]:
    cli(["server", "add", "volume", state["servers"][host]["id"], volume_id], False)
    wait_volume(volume_id, "in-use")
    code = (
        program.replace("VOLUME_ID", repr(volume_id))
        .replace("MARKER", repr(marker))
        .replace("MODE", repr(mode))
    )
    response = guest(host, ["sudo", "python3", "-"], data=code, timeout=90)
    assert response.returncode == 0, response.stderr[-1500:]
    check = json.loads(response.stdout)
    check.update(
        {
            "host": host,
            "expected_sha256": expected_hash,
            "passed": check["sha256"] == expected_hash,
        }
    )
    results["volume"][mode] = check
    save()
    assert check["passed"], "volume data checksum mismatch"
    cli(["server", "remove", "volume", state["servers"][host]["id"], volume_id], False)
    wait_volume(volume_id, "available")
    print("volume", mode, "passed on", host, flush=True)
results["passed"] = all(v["internet_https_passed"] for v in results["guests"].values())
save()
assert results["passed"], "one or more VM Internet egress checks failed"
print(
    "Guest SSH, Internet egress, six full-MTU paths and cross-host volume persistence passed.",
    flush=True,
)
