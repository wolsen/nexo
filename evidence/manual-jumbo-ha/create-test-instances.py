#!/usr/bin/env python3
"""Create one acceptance VM per cloud node; run with uv and protected admin openrc.

This operates only in the reserved test cloud. Resource IDs are recorded after
creation so an interrupted run can resume without recreating completed steps.
The generated SSH private key stays in ~/nexojumbo/ with mode 0600.
"""

import datetime
import json
import os
import subprocess
import time
from pathlib import Path

WORK = Path.home() / "nexojumbo"
STATE = WORK / "instance-test-state.json"
CLIENT = str(Path.home() / ".local/bin/openstack")
HOSTS = ["vlacq.maas", "rebbi.maas", "parakarry.maas"]
state = (
    json.loads(STATE.read_text())
    if STATE.exists()
    else {
        "started_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "resources": {},
        "servers": {},
    }
)


def save() -> None:
    """Persist the current resource inventory; takes no arguments.

    Returns:
        None: Writes the module's state dictionary to its protected JSON file.
    """
    WORK.mkdir(mode=0o700, exist_ok=True)
    temporary = STATE.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, indent=2) + "\n")
    temporary.chmod(0o600)
    temporary.replace(STATE)


def command(args: list[str], timeout: int = 180) -> str:
    """Run an OpenStack command without printing credentials or response bodies.

    Args:
        args (list[str]): CLI arguments after the executable name.
        timeout (int): Maximum command duration in seconds.

    Returns:
        str: Standard output on success; raises RuntimeError on failure.
    """
    result = subprocess.run(
        [CLIENT, *args], capture_output=True, text=True, timeout=timeout
    )
    if result.returncode:
        raise RuntimeError(
            f"OpenStack command failed: {args[:3]}: {result.stderr[-1200:]}"
        )
    return result.stdout


def osc(args: list[str]) -> object:
    """Run an OpenStack command requesting JSON output.

    Args:
        args (list[str]): Command and options supported by the JSON formatter.

    Returns:
        object: Decoded JSON response, usually a dictionary or list.
    """
    return json.loads(command([*args, "-f", "json"]))


def resource(key: str, args: list[str]) -> dict:
    """Create an owned test resource once and retain its returned identifier.

    Args:
        key (str): Unique resource key within this test's saved state.
        args (list[str]): OpenStack create command with the test resource name.

    Returns:
        dict: Saved JSON response from the resource creation command.
    """
    if key not in state["resources"]:
        state["resources"][key] = osc(args)
        save()
        print("created", key, flush=True)
    return state["resources"][key]


def wait_server(server_id: str) -> dict:
    """Wait up to five minutes for an owned server to become active.

    Args:
        server_id (str): UUID recorded from this test's server-create response.

    Returns:
        dict: Active server details; raises on ERROR or timeout.
    """
    deadline = time.monotonic() + 300
    while time.monotonic() < deadline:
        server = osc(["server", "show", server_id])
        if server["status"] == "ACTIVE":
            return server
        if server["status"] == "ERROR":
            raise RuntimeError(f'Server entered ERROR: {server.get("fault")}')
        time.sleep(5)
    raise TimeoutError(f"Server did not become active: {server_id}")


os.umask(0o077)
save()
services = osc(["compute", "service", "list", "--service", "nova-compute"])
assert all(
    any(
        s["Host"] == host and s["State"] == "up" and s["Status"] == "enabled"
        for s in services
    )
    for host in HOSTS
), "three compute hosts are not ready"
image = osc(["image", "show", "ubuntu"])
assert image["status"] == "active", "stock Ubuntu image is not active"
external = osc(["network", "show", "external-network"])
network = resource("network", ["network", "create", "nexojumbo-test"])
subnet = resource(
    "subnet",
    [
        "subnet",
        "create",
        "--network",
        network["id"],
        "--subnet-range",
        "10.235.10.0/24",
        "--dns-nameserver",
        "10.239.8.11",
        "--dns-nameserver",
        "10.239.8.12",
        "nexojumbo-test",
    ],
)
router = resource("router", ["router", "create", "nexojumbo-test"])
if not state.get("router_connected"):
    command(["router", "set", "--external-gateway", external["id"], router["id"]])
    command(["router", "add", "subnet", router["id"], subnet["id"]])
    state["router_connected"] = True
    save()
security = resource("security_group", ["security", "group", "create", "nexojumbo-test"])
resource(
    "ssh_rule",
    [
        "security",
        "group",
        "rule",
        "create",
        "--protocol",
        "tcp",
        "--dst-port",
        "22",
        "--remote-ip",
        "10.233.116.0/24",
        security["id"],
    ],
)
resource(
    "icmp_rule",
    [
        "security",
        "group",
        "rule",
        "create",
        "--protocol",
        "icmp",
        "--remote-ip",
        "10.235.10.0/24",
        security["id"],
    ],
)
flavor = resource(
    "flavor",
    [
        "flavor",
        "create",
        "--ram",
        "2048",
        "--disk",
        "20",
        "--vcpus",
        "2",
        "nexojumbo-test",
    ],
)
key_path = WORK / "instance-key"
if not state.get("key_created"):
    key = command(["keypair", "create", "nexojumbo-test"])
    assert "PRIVATE KEY" in key, "unexpected keypair response"
    key_path.write_text(key)
    key_path.chmod(0o600)
    state["key_created"] = True
    save()
assert key_path.is_file(), "saved instance key is missing"
for host in HOSTS:
    short = host.split(".")[0]
    server = resource(
        "server_" + short,
        [
            "server",
            "create",
            "--image",
            image["id"],
            "--flavor",
            flavor["id"],
            "--network",
            network["id"],
            "--key-name",
            "nexojumbo-test",
            "--security-group",
            security["id"],
            "--availability-zone",
            "nova:" + host,
            "--property",
            "nexo-test=manual-jumbo-ha",
            "nexojumbo-" + short,
        ],
    )
    detail = wait_server(server["id"])
    assert (
        detail["OS-EXT-SRV-ATTR:host"] == host
    ), "server placement does not match request"
    floating = resource(
        "floating_" + short, ["floating", "ip", "create", external["id"]]
    )
    command(
        [
            "server",
            "add",
            "floating",
            "ip",
            server["id"],
            floating["floating_ip_address"],
        ]
    )
    state["servers"][host] = {
        "id": server["id"],
        "detail": detail,
        "floating_ip": floating["floating_ip_address"],
        "ports": osc(["port", "list", "--device-id", server["id"]]),
    }
    save()
    print("active server", host, floating["floating_ip_address"], flush=True)
state["network"] = osc(["network", "show", network["id"]])
state["instances_created"] = True
save()
print("Three instances ACTIVE on the requested distinct compute hosts.", flush=True)
