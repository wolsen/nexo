"""SSH transport with per-project host-key storage and bounded commands."""

import json
import re
import shlex
import subprocess
from pathlib import Path

from . import underlay


def ssh_args(host):
    """Build noninteractive SSH arguments with project-local host-key storage.

    Creates .private if absent. New host keys are accepted; changed keys are rejected.

    Args:
        host (dict[str, object]): Host settings containing underlay_address and optional ssh_address/ssh_user.

    Returns:
        list[str]: SSH executable, options and user@address destination.
    """
    address = host.get("ssh_address", host["underlay_address"])
    user = host.get("ssh_user", "ubuntu")
    if not re.fullmatch("[a-z_][a-z0-9_-]*", user):
        raise ValueError("invalid SSH user")
    private = Path(".private")
    private.mkdir(mode=0o700, exist_ok=True)
    return [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=15",
        "-o",
        "ServerAliveInterval=15",
        "-o",
        "ServerAliveCountMax=3",
        "-o",
        "StrictHostKeyChecking=accept-new",
        "-o",
        "UserKnownHostsFile="
        + json.dumps(str(private.resolve() / "known_hosts"), ensure_ascii=False),
        user + "@" + address,
    ]


def command(host, args, *, data=None, timeout=60):
    """Execute one shell-quoted argument vector through SSH.

    Raises:
        RuntimeError: SSH times out or the remote command returns a nonzero status.

    Args:
        host (dict[str, object]): Host settings containing underlay_address and optional ssh_address/ssh_user.
        args (list[str]): Remote executable and individual arguments; quoted with shlex.join.
        data (str | None): Text sent to remote standard input.
        timeout (float): Maximum local SSH process duration, in seconds.

    Returns:
        str: Captured remote standard output.
    """
    try:
        result = subprocess.run(
            ssh_args(host) + [shlex.join(args)],
            input=data,
            text=True,
            capture_output=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(
            f'SSH command to {host.get("ssh_address", host["underlay_address"])} timed out after {timeout}s'
        ) from error
    if result.returncode:
        raise RuntimeError(
            result.stderr.strip()
            or result.stdout.strip()
            or f'SSH command to {host.get("ssh_address", host["underlay_address"])} failed with exit code {result.returncode}'
        )
    return result.stdout


def agent(host, request):
    """Send a lifecycle request to the standalone root-side fabric agent.

    Apply includes the exact agent source for host-local recovery. Requires sudo -n.

    Args:
        host (dict[str, object]): Host settings containing underlay_address and optional ssh_address/ssh_user.
        request (dict[str, object]): JSON-serializable fabric operation request.

    Returns:
        dict[str, object]: Decoded agent response.
    """
    source = Path(__file__).with_name("agent.py").read_text()
    if request["operation"] == "apply":
        request = dict(request, agent_source=source)
    return json.loads(
        command(
            host,
            ["sudo", "-n", "python3", "-c", source],
            data=json.dumps(request),
            timeout=90,
        )
    )


def discover(host, peers, minimum_mbps=10000):
    """Inventory a host and rank existing addressed underlay interfaces.

    Discovery does not change host networking. Individual inventory failures remain
    in command evidence; route compatibility does not prove reachability.

    Args:
        host (dict[str, object]): Host settings containing underlay_address and optional ssh_address/ssh_user.
        peers (list[str]): Configured peer VTEP IP addresses for source-specific route lookups.
        minimum_mbps (int): Preferred negotiated speed threshold in Mbit/s; default 10000.

    Returns:
        dict[str, object]: Raw command evidence, physical inventory and ranked recommendations.
    """
    script = r'''import json, subprocess, sys

peers = json.load(sys.stdin)


def run(args):
    """Collect one discovery command without treating a nonzero exit as fatal.

    Args:
        args (list[str]): Executable and individual arguments.

    Returns:
        dict[str, object]: returncode, stdout and stderr for the inventory report.
    """
    p = subprocess.run(args, capture_output=True, text=True)
    return {"returncode": p.returncode, "stdout": p.stdout, "stderr": p.stderr}


commands = {
    "addresses": ["ip", "-j", "address"],
    "links": ["ip", "-j", "-d", "link"],
    "routes": ["ip", "-j", "route"],
    "kernel": ["uname", "-a"],
    "cpu": ["lscpu", "-J"],
    "disks": ["lsblk", "-J", "-b", "-o", "NAME,SIZE,TYPE,FSTYPE,MOUNTPOINTS"],
    "netplan": ["sudo", "-n", "netplan", "get"],
    "hostname": ["hostname", "-f"],
}
output = {name: run(cmd) for name, cmd in commands.items()}
output["peer_routes"] = {
    peer: run(["ip", "-j", "route", "get", peer]) for peer in peers
}
print(json.dumps(output))
'''
    result = json.loads(
        command(host, ["python3", "-c", script], data=json.dumps(peers))
    )
    inventory = json.loads(
        command(
            host,
            ["python3", "-c", underlay.INVENTORY],
            data=json.dumps({"peers": peers}),
        )
    )
    result["physical_network_inventory"] = inventory
    result["underlay_selection"] = underlay.assess(
        inventory, host["underlay_address"], peers, minimum_mbps
    )
    return result
