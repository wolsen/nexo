"""Root-side transaction agent; standard library only, delivered over SSH."""

import hashlib
import ipaddress
import json
import os
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path


def run(*command, check=True):
    """Run an argument-vector command on the managed host.

    Raises:
        RuntimeError: A checked command exits unsuccessfully.

    Args:
        command (str): Executable followed by its individual arguments.
        check (bool): Raise on a nonzero exit status when true.

    Returns:
        subprocess.CompletedProcess[str]: Exit status and captured text streams.
    """
    result = subprocess.run(command, text=True, capture_output=True)
    if check and result.returncode:
        raise RuntimeError(f"{command[0]} failed: {result.stderr.strip()}")
    return result


def digest(text):
    """Hash UTF-8 text for ownership comparisons.

    Args:
        text (str): File contents to hash.

    Returns:
        str: Lowercase SHA-256 hexadecimal digest.
    """
    return hashlib.sha256(text.encode()).hexdigest()


def write(path, content):
    """Replace an owned file atomically with owner-appropriate permissions.

    Systemd files use 0644; other state and configuration files use 0600.

    Args:
        path (str | pathlib.Path): Destination file; parents are created if needed.
        content (str): Complete replacement text.

    Returns:
        None: Writes via a sibling .new file and renames it.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".new")
    temporary.write_text(content)
    temporary.chmod(0o644 if str(path).startswith("/etc/systemd/") else 0o600)
    temporary.replace(path)


def links():
    """Inspect detailed runtime link state.

    Returns:
        dict[str, dict]: iproute2 link records keyed by interface name.
    """
    return {
        link["ifname"]: link
        for link in json.loads(run("ip", "-j", "-d", "link").stdout)
    }


def remove_obsolete_fdb(previous, desired):
    """Remove flood destinations owned by the previous plan only.

    Args:
        previous (dict): Previously installed host plan.
        desired (dict): Replacement host plan with desired peer lists.

    Returns:
        None: Deletes existing obsolete zero-MAC entries; preserves unowned destinations.
    """
    wanted = {
        n["vxlan"]: set(n["peers"])
        for n in desired["networks"].values()
        if n["type"] == "vxlan"
    }
    obsolete = {
        (n["vxlan"], peer)
        for n in previous["networks"].values()
        if n["type"] == "vxlan"
        for peer in n["peers"]
        if peer not in wanted.get(n["vxlan"], set())
    }
    if not obsolete:
        return
    current = json.loads(run("bridge", "-j", "fdb", "show").stdout)
    for interface, peer in sorted(obsolete):
        if any(
            row.get("ifname", row.get("dev")) == interface
            and row.get("dst") == peer
            and row.get("mac") == "00:00:00:00:00:00"
            for row in current
        ):
            run(
                "bridge",
                "fdb",
                "del",
                "00:00:00:00:00:00",
                "dev",
                interface,
                "dst",
                peer,
                "self",
            )


def network_drift(plan, current, addresses, fdb):
    """Compare runtime VTEP, MTU, address and flood-peer state to a plan.

    Args:
        plan (dict): One compiled host plan, including underlay_address and networks.
        current (dict[str, dict]): Detailed link records keyed by interface name.
        addresses (list[dict]): Records from ip -j address.
        fdb (list[dict]): Records from bridge -j fdb show.

    Returns:
        list[str]: Human-readable mismatches; empty when checked state matches.
    """
    drift = []
    underlay = plan.get("underlay")
    if (
        underlay
        and current.get(underlay["interface"], {}).get("mtu") != underlay["mtu"]
    ):
        drift.append("underlay MTU " + underlay["interface"])
    for network in plan["networks"].values():
        if network["type"] != "vxlan":
            continue
        vx = network["vxlan"]
        info = current.get(vx, {}).get("linkinfo", {})
        data = info.get("info_data", {})
        if info.get("info_kind") != "vxlan" or data.get("id") != network["vni"]:
            drift.append("VNI/type " + vx)
        if (
            data.get("local") != plan["underlay_address"]
            or data.get("port", data.get("dstport")) != 4789
        ):
            drift.append("VTEP endpoint " + vx)
        for interface in {vx, network["interface"]}:
            if current.get(interface, {}).get("mtu") != network["mtu"]:
                drift.append("MTU " + interface)
        for peer in network["peers"]:
            if not any(
                row.get("ifname", row.get("dev")) == vx
                and row.get("dst") == peer
                and row.get("mac") == "00:00:00:00:00:00"
                for row in fdb
            ):
                drift.append(f"FDB {vx} -> {peer}")
        actual_peers = {
            row.get("dst")
            for row in fdb
            if row.get("ifname", row.get("dev")) == vx
            and row.get("mac") == "00:00:00:00:00:00"
            and row.get("dst")
        }
        for peer in sorted(actual_peers - set(network["peers"])):
            drift.append(f"unexpected FDB {vx} -> {peer}")
        assigned = [
            a
            for link in addresses
            if link["ifname"] == network["interface"]
            for a in link.get("addr_info", [])
            if a.get("scope") != "link"
        ]
        if network["address"]:
            prefix = ipaddress.ip_network(network["cidr"]).prefixlen
            if not any(
                a.get("local") == network["address"] and a.get("prefixlen") == prefix
                for a in assigned
            ):
                drift.append("address " + network["interface"])
        elif assigned:
            drift.append("unexpected address " + network["interface"])
    return drift


def default_routes():
    """Snapshot IPv4 and IPv6 default routes without their expiry countdowns.

    Router-advertised route lifetimes decrease without a configuration change.
    Retain every other property so real route changes still prevent commit.

    Returns:
        dict[str, list[dict]]: Route records under keys "4" and "6", without expires.
    """
    return {
        family: [
            {key: value for key, value in route.items() if key != "expires"}
            for route in json.loads(
                run("ip", "-" + family, "-j", "route", "show", "default").stdout
            )
        ]
        for family in ("4", "6")
    }


def wait_for_default_routes(expected: dict, attempts: int = 20) -> list[dict]:
    """Wait briefly for the original routes after an MTU-induced link flap.

    Args:
        expected (dict): Exact IPv4/IPv6 default-route snapshot before changes.
        attempts (int): Maximum samples, separated by half a second.

    Returns:
        list[dict]: Transient differing snapshots; persistent differences raise RuntimeError.
    """
    observations = []
    for attempt in range(attempts):
        current = default_routes()
        if current == expected:
            return observations
        observations.append(current)
        if attempt + 1 < attempts:
            time.sleep(0.5)
    raise RuntimeError(
        "default routes did not recover; rollback remains armed: "
        + json.dumps({"expected": expected, "observed": observations[-1]})
    )


def generate():
    """Generate Netplan files while preserving unchanged networkd file identities.

    Networkd compares both inode and modification time during reload. Keep hard
    links outside its configuration directory while Netplan replaces files, then
    restore unchanged originals atomically to avoid reconfiguring existing NICs.

    Returns:
        None: Generates files and restores unchanged originals and timestamps.
    """
    network_dir = Path("/run/systemd/network")
    with tempfile.TemporaryDirectory(
        prefix="nexo-networkd-", dir=network_dir.parent
    ) as directory:
        previous = {}
        for path in network_dir.glob("*"):
            if path.is_file() and not path.is_symlink():
                backup = Path(directory) / path.name
                previous[path] = (path.read_bytes(), path.stat(), backup)
                os.link(path, backup)
        try:
            run("systemctl", "daemon-reload")
            run("netplan", "generate")
        finally:
            for path, (content, stat, backup) in previous.items():
                if (
                    path.exists()
                    and path.read_bytes() == content
                    and backup.read_bytes() == content
                ):
                    os.utime(backup, ns=(stat.st_atime_ns, stat.st_mtime_ns))
                    os.replace(backup, path)


def prepare_underlay(plan: dict, previous: dict | None, fabric: str) -> dict:
    """Resolve one physical VTEP NIC and add an owned networkd MTU drop-in.

    Args:
        plan (dict): Proposed host plan containing the requested underlay MTU.
        previous (dict | None): Installed host plan, preserving the original MTU.
        fabric (str): Validated owner name used in the drop-in filename.

    Returns:
        dict: Independent plan with resolved NIC, original MTU and persistent file.
    """
    plan = json.loads(json.dumps(plan))
    mtu = plan.get("underlay_mtu")
    if mtu is None:
        return plan
    if type(mtu) is not int or not 1280 <= mtu <= 65535:
        raise RuntimeError("invalid underlay MTU")
    current = links()
    addresses = json.loads(run("ip", "-j", "address").stdout)
    owners = [
        link["ifname"]
        for link in addresses
        if any(
            address.get("local") == plan["underlay_address"]
            for address in link.get("addr_info", [])
        )
    ]
    if len(owners) != 1:
        raise RuntimeError("underlay address must identify exactly one local interface")
    interface = owners[0]
    link = current[interface]
    if not (Path("/sys/class/net") / interface / "device").exists() or link.get(
        "master"
    ):
        raise RuntimeError(
            "MTU management requires an unenslaved physical underlay NIC"
        )
    if not link.get("min_mtu", 68) <= mtu <= link.get("max_mtu", 65535):
        raise RuntimeError(f"{interface}: driver cannot support underlay_mtu={mtu}")
    for peer in plan.get("underlay_peers", []):
        route = json.loads(
            run(
                "ip", "-j", "route", "get", peer, "from", plan["underlay_address"]
            ).stdout
        )
        if not route or route[0].get("dev") != interface:
            raise RuntimeError(f"underlay route to {peer} does not use {interface}")
    status = json.loads(run("networkctl", "--json=short", "status", interface).stdout)
    network_file = Path(status.get("NetworkFile", ""))
    if not network_file.is_absolute() or network_file.suffix != ".network":
        raise RuntimeError(
            f"{interface}: an active systemd-networkd .network file is required"
        )
    # A drop-in affects every link matching its parent; require a dedicated match.
    import configparser

    config = configparser.ConfigParser(interpolation=None, strict=False)
    config.read_string(network_file.read_text())
    match = config["Match"] if config.has_section("Match") else {}
    if not (
        match.get("Name") == interface
        or match.get("MACAddress", "").lower() == link.get("address", "missing").lower()
        or match.get("PermanentMACAddress", "").lower()
        == link.get("permaddr", link.get("address", "missing")).lower()
    ):
        raise RuntimeError(
            f"{interface}: MTU drop-in requires a dedicated Name or MAC match"
        )
    directory = Path("/etc/systemd/network") / (network_file.name + ".d")
    path = directory / f"80-lab-fabric-{fabric}-mtu.conf"
    for other in directory.glob("80-lab-fabric-*-mtu.conf"):
        if other != path:
            raise RuntimeError(
                "underlay MTU already managed by another fabric: " + str(other)
            )
    old = (previous or {}).get("underlay", {})
    if old and (old["interface"] != interface or old["path"] != str(path)):
        raise RuntimeError(
            "underlay interface/networkd file changed; destroy/recreate required"
        )
    plan["underlay"] = {
        "interface": interface,
        "mtu": mtu,
        "original_mtu": old.get("original_mtu", link["mtu"]),
        "path": str(path),
    }
    plan["files"][str(path)] = f"[Link]\nMTUBytes={mtu}\n"
    return plan


def set_underlay_mtu(underlay: dict, mtu: int) -> None:
    """Set only the recorded physical interface MTU and check convergence.

    Args:
        underlay (dict): Resolved record containing the physical interface name.
        mtu (int): Desired IP MTU in bytes, either planned or recorded for restore.

    Returns:
        None: Raises RuntimeError if the NIC fails to reach the requested MTU.
    """
    interface = underlay["interface"]
    run("ip", "link", "set", "dev", interface, "mtu", str(mtu))
    if links().get(interface, {}).get("mtu") != mtu:
        raise RuntimeError(f"{interface}: MTU did not converge to {mtu}")


def rollback(root, token):
    """Restore files and links recorded by one pending transaction.

    Only recorded newly created links are deleted. Existing links are reconfigured.

    Raises:
        RuntimeError: Token mismatch or a required restoration command fails.

    Args:
        root (pathlib.Path): Fabric state directory containing pending.json.
        token (str): Transaction identity; must match the pending record.

    Returns:
        None: Restores backups and removes the pending record; absent records are a no-op.
    """
    pending = root / "pending.json"
    if not pending.exists():
        return
    state = json.loads(pending.read_text())
    if state["token"] != token:
        raise RuntimeError("transaction token mismatch")
    recovery_unit = f"lab-fabric-recover-{root.name}.service"
    recovery_path = "/etc/systemd/system/" + recovery_unit
    if recovery_path in state["backup"] and state["backup"][recovery_path] is None:
        run("systemctl", "--no-reload", "disable", recovery_unit, check=False)
    for path, old in state["backup"].items():
        if old is None:
            Path(path).unlink(missing_ok=True)
        else:
            write(path, old)
    try:
        generate()
        run("networkctl", "reload")
        for interface in reversed(state["created"]):
            run("ip", "link", "del", "dev", interface, check=False)
        for interface in state.get("existing", []):
            run("networkctl", "reconfigure", interface, check=False)
        if state.get("previous_plan"):
            remove_obsolete_fdb(state["plan"], state["previous_plan"])
    finally:
        if state.get("underlay_before"):
            set_underlay_mtu(state["plan"]["underlay"], state["underlay_before"])
    if state.get("unit"):
        run("systemctl", "stop", state["unit"] + ".timer", check=False)
    pending.unlink()


def execute(request):
    """Dispatch an owner-scoped fabric lifecycle request.

    Apply arms a bounded local rollback timer. Commit verifies default routes and
    runtime convergence. Destroy refuses drift and product-owned attachments.

    Raises:
        RuntimeError: Conflict, drift, pending transaction, invalid ownership or command failure.

    Args:
        request (dict[str, object]): name and operation; apply also needs plan/agent_source, commit needs token.

    Returns:
        dict[str, object]: Operation result, status details or an uncommitted transaction token.
    """
    fabric = request["name"]
    import re

    if not re.fullmatch("[a-z][a-z0-9-]{0,31}", fabric):
        raise RuntimeError("invalid fabric identifier")
    root = Path("/var/lib/lab-fabric") / fabric
    state_file = root / "state.json"
    pending = root / "pending.json"
    operation = request["operation"]
    state = json.loads(state_file.read_text()) if state_file.exists() else None
    if operation == "rollback":
        if (
            not pending.exists()
            and state
            and state.get("transaction_token") == request["token"]
        ):
            return {"already_committed": True}
        rollback(root, request["token"])
        return {"rolled_back": True}
    if operation == "status":
        inspected_plan = request.get("plan") or (state["plan"] if state else None)
        current = links()
        fdb = json.loads(run("bridge", "-j", "fdb", "show").stdout)
        addresses = json.loads(run("ip", "-j", "address").stdout)
        drift = []
        if inspected_plan:
            for path, content in inspected_plan["files"].items():
                if not Path(path).exists() or Path(path).read_text() != content:
                    drift.append(path)
            for interface in inspected_plan["interfaces"]:
                if interface not in current:
                    drift.append(interface)
            drift.extend(network_drift(inspected_plan, current, addresses, fdb))
        return {
            "installed": state is not None,
            "pending": pending.exists(),
            "drift": drift,
            "links": current,
            "addresses": addresses,
            "routes": json.loads(run("ip", "-j", "route").stdout),
            "fdb": fdb,
        }
    if operation == "destroy":
        if pending.exists():
            raise RuntimeError("transaction pending; let rollback finish first")
        if not state:
            return {"unchanged": True}
        current = links()
        underlay = state["plan"].get("underlay")
        if (
            underlay
            and current.get(underlay["interface"], {}).get("mtu") != underlay["mtu"]
        ):
            raise RuntimeError(
                "underlay MTU drift; refusing to overwrite before destroy"
            )
        owned = set(state["plan"]["interfaces"])
        for interface in owned:
            master = current.get(interface, {}).get("master")
            if master and master not in owned:
                raise RuntimeError(
                    "detach product-owned bridge before destroy: " + interface
                )
        for path, content in state["plan"]["files"].items():
            if Path(path).exists() and Path(path).read_text() != content:
                raise RuntimeError("refusing to delete modified file: " + path)
        run(
            "systemctl",
            "--no-reload",
            "disable",
            f"lab-fabric-recover-{fabric}.service",
        )
        for path in state["plan"]["files"]:
            Path(path).unlink(missing_ok=True)
        generate()
        run("networkctl", "reload")
        for interface in reversed(state["plan"]["interfaces"]):
            if interface in current:
                run("ip", "link", "del", "dev", interface)
        if underlay:
            set_underlay_mtu(underlay, underlay["original_mtu"])
        state_file.unlink()
        return {"destroyed": True}
    if operation == "commit":
        transaction = json.loads(pending.read_text())
        if transaction["token"] != request["token"]:
            raise RuntimeError("transaction token mismatch")
        wait_for_default_routes(transaction["default_routes"])
        for attempt in range(20):
            report = execute(
                {"name": fabric, "operation": "status", "plan": transaction["plan"]}
            )
            if not report["drift"]:
                break
            time.sleep(0.5)
        if report["drift"]:
            raise RuntimeError(
                "configuration did not converge; rollback remains armed: "
                + str(report["drift"])
            )
        write(
            state_file,
            json.dumps(
                {
                    "plan": transaction["plan"],
                    "transaction_token": transaction["token"],
                },
                indent=2,
            ),
        )
        run("systemctl", "stop", transaction["unit"] + ".timer", check=False)
        pending.unlink()
        return {"committed": True}
    if operation not in ("apply", "preflight"):
        raise RuntimeError("unsupported operation")
    if pending.exists():
        raise RuntimeError("unfinished transaction; wait for rollback before retrying")
    plan = prepare_underlay(request["plan"], state["plan"] if state else None, fabric)
    if state and state["plan"] == plan:
        report = execute({"name": fabric, "operation": "status"})
        if not report["drift"]:
            return {"unchanged": True}
        raise RuntimeError(
            "drift detected; refusing silent overwrite: " + str(report["drift"])
        )
    if state:
        report = execute({"name": fabric, "operation": "status"})
        if report["drift"]:
            raise RuntimeError(
                "existing runtime drift must be resolved before update: "
                + str(report["drift"])
            )
    if state and set(state["plan"]["interfaces"]) != set(plan["interfaces"]):
        raise RuntimeError(
            "membership/interface topology changes need explicit migration support"
        )
    if state:
        if state["plan"]["underlay_address"] != plan["underlay_address"]:
            raise RuntimeError("VTEP address changes require destroy/recreate")
        for name, network in plan["networks"].items():
            old = state["plan"]["networks"].get(name, {})
            if network.get("vni") != old.get("vni"):
                raise RuntimeError("VNI changes require destroy/recreate: " + name)
    current = links()
    oldfiles = state["plan"]["files"] if state else {}
    for interface in plan["interfaces"]:
        if not re.fullmatch("lf[vb][0-9a-f]{9}", interface):
            raise RuntimeError("invalid owned interface")
        if interface in current and not state:
            raise RuntimeError("interface already exists: " + interface)
        if interface in current:
            expected = "vxlan" if interface.startswith("lfv") else "bridge"
            if current[interface].get("linkinfo", {}).get("info_kind") != expected:
                raise RuntimeError("interface type mismatch: " + interface)
    for path, content in plan["files"].items():
        allowed = (
            (
                path.startswith(f"/etc/netplan/80-lab-fabric-{fabric}-")
                and path.endswith(".yaml")
            )
            or (
                path.startswith("/etc/systemd/network/10-netplan-lfv")
                and path.endswith(".network.d/80-lab-fabric.conf")
            )
            or (path == plan.get("underlay", {}).get("path"))
            or (path == f"/etc/systemd/system/lab-fabric-recover-{fabric}.service")
        )
        if not allowed or ".." in path or Path(path).is_symlink():
            raise RuntimeError("invalid owned path: " + path)
        if Path(path).exists() and (
            path not in oldfiles or Path(path).read_text() != oldfiles[path]
        ):
            raise RuntimeError("file conflict or drift: " + path)
    # Verify route source selection before installing any overlay route.
    underlay = request["plan"]["underlay_address"]
    addresses = json.loads(run("ip", "-j", "address").stdout)
    if not any(
        a.get("local") == underlay
        for link in addresses
        for a in link.get("addr_info", [])
    ):
        raise RuntimeError("underlay address is not assigned locally")
    for network in plan["networks"].values():
        if network["type"] != "vxlan":
            continue
        subnet = ipaddress.ip_network(network["cidr"])
        for link in addresses:
            if link["ifname"] in plan["interfaces"]:
                continue
            for address in link.get("addr_info", []):
                other = ipaddress.ip_network(
                    f"{address['local']}/{address['prefixlen']}", strict=False
                )
                if subnet.overlaps(other):
                    raise RuntimeError(
                        "overlay overlaps existing interface: " + link["ifname"]
                    )
    if operation == "preflight":
        return {"ready": True, "underlay": plan.get("underlay")}
    token = uuid.UUID(request["token"]).hex if "token" in request else uuid.uuid4().hex
    rollback_seconds = request.get("rollback_seconds", 120)
    if type(rollback_seconds) is not int or not 120 <= rollback_seconds <= 3600:
        raise RuntimeError("rollback_seconds must be between 120 and 3600")
    unit = f"lab-fabric-rollback-{token}"
    root.mkdir(parents=True, exist_ok=True)
    root.chmod(0o700)
    # Store the exact source so rollback needs neither SSH nor the workstation.
    write(root / "agent.py", request["agent_source"])
    transaction = {
        "token": token,
        "unit": unit,
        "plan": plan,
        "previous_plan": state["plan"] if state else None,
        "default_routes": default_routes(),
        "underlay_before": (
            current[plan["underlay"]["interface"]]["mtu"]
            if plan.get("underlay")
            else None
        ),
        "created": [i for i in plan["interfaces"] if i not in current],
        "existing": [i for i in plan["interfaces"] if i in current],
        "backup": {
            p: Path(p).read_text() if Path(p).exists() else None for p in plan["files"]
        },
    }
    write(pending, json.dumps(transaction))
    try:
        run(
            "systemd-run",
            "--unit=" + unit,
            f"--on-active={rollback_seconds}s",
            "--timer-property=AccuracySec=1s",
            "/usr/bin/python3",
            str(root / "agent.py"),
            "rollback",
            str(root),
            token,
        )
        for path, content in plan["files"].items():
            write(path, content)
        run(
            "systemctl", "--no-reload", "enable", f"lab-fabric-recover-{fabric}.service"
        )
        generate()
        run("networkctl", "reload")
        if plan.get("underlay"):
            set_underlay_mtu(plan["underlay"], plan["underlay_mtu"])
        for interface in plan["interfaces"]:
            for _ in range(20):
                if interface in links():
                    break
                time.sleep(0.25)
            run("networkctl", "reconfigure", interface)
        if state:
            remove_obsolete_fdb(state["plan"], plan)
        route_observations = wait_for_default_routes(transaction["default_routes"])
    except Exception:
        rollback(root, token)
        raise
    return {
        "token": token,
        "rollback_seconds": rollback_seconds,
        "route_observations": route_observations,
    }


if __name__ == "__main__":
    try:
        if len(sys.argv) > 1 and sys.argv[1] == "recover":
            recovery_root = Path(sys.argv[2])
            recovery_state = json.loads((recovery_root / "pending.json").read_text())
            rollback(recovery_root, recovery_state["token"])
        elif len(sys.argv) > 1 and sys.argv[1] == "rollback":
            rollback(Path(sys.argv[2]), sys.argv[3])
        else:
            print(json.dumps(execute(json.load(sys.stdin))))
    except Exception as error:
        print(json.dumps({"error": str(error)}))
        sys.exit(1)
