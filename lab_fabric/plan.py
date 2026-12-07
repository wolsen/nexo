"""Pure topology validation and fabric configuration rendering."""

import hashlib
import ipaddress as ip
import json
import re

import yaml


class PlanError(ValueError):
    """A topology violates the supported fabric schema or safety constraints."""


def require(condition, message):
    """Reject a failed topology constraint.

    Raises:
        PlanError: The constraint is false.

    Args:
        condition (object): Truth-tested validation result.
        message (str): Diagnostic used when the constraint fails.

    Returns:
        None: Returns only when condition is truthy.
    """
    if not condition:
        raise PlanError(message)


def name(value):
    """Validate a fabric, host or network identifier.

    Raises:
        PlanError: The value is not a supported identifier.

    Args:
        value (object): Candidate lowercase identifier, at most 32 characters.

    Returns:
        str: Validated identifier.
    """
    require(
        isinstance(value, str) and re.fullmatch(r"[a-z][a-z0-9-]{0,31}", value),
        f"invalid identifier: {value!r}",
    )
    return value


def interfaces(fabric, network):
    """Derive stable Linux interface names for a fabric network.

    Args:
        fabric (str): Validated fabric identifier.
        network (str): Validated network identifier.

    Returns:
        tuple[str, str]: VXLAN name followed by bridge name; each fits Linux name limits.
    """
    suffix = hashlib.sha256(f"{fabric}/{network}".encode()).hexdigest()[:9]
    return "lfv" + suffix, "lfb" + suffix


def compile_topology(topology):
    """Validate a topology and render owned virtual-network configuration.

    No host commands or filesystem writes occur. Each host plan contains files,
    interfaces, networks and underlay_address; the outer digest hashes the plan.

    Raises:
        PlanError: Membership, addressing, MTU, identity or ownership constraints fail.

    Args:
        topology (dict[str, object]): Parsed version-1 topology; see docs/command-reference.md for fields.

    Returns:
        dict[str, object]: Compiled fabric plan from compile_topology, with per-host networks and files.
    """
    require(isinstance(topology, dict), "topology must be a mapping")
    require(topology.get("version") == 1, "version must be 1")
    require(
        "remote_access" not in topology,
        "remote_access is no longer supported; remove it and run sshuttle separately",
    )
    fabric = name(topology.get("name"))
    preferences = topology.get("underlay_preferences", {})
    require(isinstance(preferences, dict), "underlay_preferences must be a mapping")
    preferred_speed = preferences.get("preferred_min_speed_mbps", 10000)
    require(
        type(preferred_speed) is int and preferred_speed > 0,
        "preferred_min_speed_mbps must be a positive integer",
    )
    hosts, networks = topology.get("hosts"), topology.get("networks")
    require(isinstance(hosts, dict) and hosts, "hosts must be a nonempty mapping")
    require(
        isinstance(networks, dict) and networks, "networks must be a nonempty mapping"
    )
    underlays = {}
    for host, settings in hosts.items():
        name(host)
        require(isinstance(settings, dict), f"{host}: host must be a mapping")
        try:
            address = ip.ip_address(settings["underlay_address"])
        except (KeyError, ValueError) as e:
            raise PlanError(f"{host}: valid underlay_address required") from e
        require(
            not address.is_multicast
            and not address.is_loopback
            and not address.is_unspecified,
            f"{host}: unusable underlay address",
        )
        require(
            address not in underlays.values(), f"{host}: duplicate underlay address"
        )
        underlays[host] = address
        if "ssh_address" in settings:
            try:
                ssh_address = ip.ip_address(settings["ssh_address"])
            except ValueError as e:
                raise PlanError(f"{host}: ssh_address must be an IP address") from e
            require(
                not ssh_address.is_multicast
                and not ssh_address.is_loopback
                and not ssh_address.is_unspecified,
                f"{host}: unusable SSH address",
            )
    require(
        len({a.version for a in underlays.values()}) == 1,
        "one underlay address family per fabric is currently supported",
    )
    underlay_mtu = topology.get("underlay_mtu", 9000)
    require(
        type(underlay_mtu) is int and 1280 <= underlay_mtu <= 65535,
        "underlay_mtu must be an integer between 1280 and 65535",
    )
    overhead = 50 if next(iter(underlays.values())).version == 4 else 70
    plans = {
        host: {
            "files": {},
            "interfaces": [],
            "networks": {},
            "underlay_address": str(address),
            "underlay_mtu": underlay_mtu,
            "underlay_peers": [
                str(underlays[peer]) for peer in sorted(underlays) if peer != host
            ],
        }
        for host, address in underlays.items()
    }
    prefixes, vnis, allocated_names = [], set(), set()
    for network_name, network in networks.items():
        name(network_name)
        require(isinstance(network, dict), f"{network_name}: network must be a mapping")
        kind = network.get("type")
        require(
            kind in ("vxlan", "underlay"),
            f"{network_name}: type must be vxlan or underlay",
        )
        members = network.get("members", sorted(hosts))
        require(
            isinstance(members, list) and members and len(members) == len(set(members)),
            f"{network_name}: members must be a nonempty unique list",
        )
        require(
            set(members) <= hosts.keys(), f"{network_name}: unknown host in members"
        )
        if kind == "underlay":
            for host in members:
                plans[host]["networks"][network_name] = {
                    "type": "underlay",
                    "address": str(underlays[host]),
                }
            continue
        vni = network.get("vni")
        require(
            type(vni) is int and 1 <= vni <= 16777215, f"{network_name}: invalid VNI"
        )
        require(vni not in vnis, f"{network_name}: duplicate VNI")
        vnis.add(vni)
        try:
            subnet = ip.ip_network(network["cidr"], strict=True)
        except (KeyError, ValueError) as e:
            raise PlanError(f"{network_name}: canonical cidr required") from e
        require(
            not any(subnet.overlaps(other) for other in prefixes),
            f"{network_name}: overlapping CIDR",
        )
        require(
            not any(a in subnet for a in underlays.values()),
            f"{network_name}: overlaps an underlay address",
        )
        prefixes.append(subnet)
        pmtu = network.get("underlay_pmtu", underlay_mtu)
        require(
            type(pmtu) is int and 1280 <= pmtu <= underlay_mtu,
            f"{network_name}: underlay_pmtu must be between 1280 and underlay_mtu",
        )
        mtu = network.get("mtu", pmtu - overhead)
        require(
            type(mtu) is int and (1280 if subnet.version == 6 else 576) <= mtu <= 65535,
            f"{network_name}: usable integer MTU required",
        )
        require(
            mtu <= pmtu - overhead,
            f"{network_name}: underlay_pmtu must accommodate VXLAN MTU + {overhead}",
        )
        vx, bridge = interfaces(fabric, network_name)
        require(not {vx, bridge} & allocated_names, "interface name hash collision")
        allocated_names.update((vx, bridge))
        reserved = []
        for value in network.get("reserved", []):
            try:
                first, last = value.split("-") if "-" in value else (value, value)
                first, last = ip.ip_address(first), ip.ip_address(last)
            except (ValueError, TypeError) as e:
                raise PlanError(
                    f"{network_name}: invalid reserved range {value!r}"
                ) from e
            require(
                first in subnet and last in subnet and int(first) <= int(last),
                f"{network_name}: reserved range outside CIDR or reversed",
            )
            require(
                not any(int(first) <= b and a <= int(last) for a, b in reserved),
                f"{network_name}: overlapping reservations",
            )
            reserved.append((int(first), int(last)))
        explicit = network.get("addresses", {})
        require(
            isinstance(explicit, dict) and explicit.keys() <= set(members),
            f"{network_name}: addresses must name network members",
        )
        assigned = {}
        used = set()

        def usable(address):
            """Check an address against the current subnet and reservation ranges.

            Args:
                address (ipaddress.IPv4Address | ipaddress.IPv6Address): Candidate host address.

            Returns:
                bool: Whether the address avoids subnet endpoints and reserved ranges.
            """
            return (
                address in subnet
                and address != subnet.network_address
                and (subnet.version != 4 or address != subnet.broadcast_address)
                and not any(a <= int(address) <= b for a, b in reserved)
            )

        for host, value in explicit.items():
            try:
                address = ip.ip_address(value)
            except ValueError as e:
                raise PlanError(f"{network_name}/{host}: invalid address") from e
            require(
                usable(address) and address not in used,
                f"{network_name}/{host}: duplicate, reserved or unusable address",
            )
            assigned[host] = address
            used.add(address)
        # Use sorted membership for repeatable initial assignments.
        # Explicit assignments preserve addresses across topology membership changes.
        candidate = int(subnet.network_address) + (
            10 if subnet.num_addresses > 16 else 1
        )
        for host in sorted(members):
            if host in assigned:
                continue
            while candidate < int(subnet.broadcast_address):
                address = type(subnet.network_address)(candidate)
                candidate += 1
                if usable(address) and address not in used:
                    assigned[host] = address
                    used.add(address)
                    break
            require(
                host in assigned,
                f"{network_name}: no free host address; use a larger subnet",
            )
        presentation = network.get("presentation", "bridge")
        require(
            presentation in ("bridge", "direct"),
            f"{network_name}: unsupported presentation",
        )
        unnumbered = network.get("unnumbered", [])
        require(
            isinstance(unnumbered, list) and set(unnumbered) <= set(members),
            f"{network_name}: unnumbered must name members",
        )
        for host in members:
            target = bridge if presentation == "bridge" else vx
            tunnel = {
                "mode": "vxlan",
                "id": vni,
                "local": str(underlays[host]),
                "port": 4789,
                "mtu": mtu,
                "mac-learning": True,
                "link-local": [],
                "optional": True,
            }
            net = {"version": 2, "tunnels": {vx: tunnel}}
            # Set renderer on each owned object, not globally.
            tunnel["renderer"] = "networkd"
            addresses = (
                [] if host in unnumbered else [f"{assigned[host]}/{subnet.prefixlen}"]
            )
            if presentation == "bridge":
                net["bridges"] = {
                    bridge: {
                        "renderer": "networkd",
                        "interfaces": [vx],
                        "addresses": addresses,
                        "mtu": mtu,
                        "link-local": [],
                        "optional": True,
                        "parameters": {"stp": False, "forward-delay": 0},
                    }
                }
            else:
                tunnel["addresses"] = addresses
            filename = f"/etc/netplan/80-lab-fabric-{fabric}-{network_name}.yaml"
            plans[host]["files"][filename] = yaml.safe_dump(
                {"network": net}, sort_keys=False
            )
            peers = [str(underlays[p]) for p in sorted(members) if p != host]
            fdb = "\n".join(
                "[BridgeFDB]\nMACAddress=00:00:00:00:00:00\nDestination="
                + peer
                + "\nAssociatedWith=self\n"
                for peer in peers
            )
            plans[host]["files"][
                f"/etc/systemd/network/10-netplan-{vx}.network.d/80-lab-fabric.conf"
            ] = fdb
            plans[host]["interfaces"].extend(
                [vx, bridge] if presentation == "bridge" else [vx]
            )
            plans[host]["networks"][network_name] = {
                "type": "vxlan",
                "vni": vni,
                "vxlan": vx,
                "interface": target,
                "address": None if host in unnumbered else str(assigned[host]),
                "cidr": str(subnet),
                "mtu": mtu,
                "peers": peers,
            }
    recovery = f"""[Unit]
Description=Recover an unconfirmed lab fabric transaction
After=systemd-networkd.service
Wants=systemd-networkd.service
ConditionPathExists=/var/lib/lab-fabric/{fabric}/pending.json

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 /var/lib/lab-fabric/{fabric}/agent.py recover /var/lib/lab-fabric/{fabric}

[Install]
WantedBy=multi-user.target
"""
    for host_plan in plans.values():
        host_plan["files"][
            f"/etc/systemd/system/lab-fabric-recover-{fabric}.service"
        ] = recovery
    result = {"version": 1, "name": fabric, "hosts": plans}
    result["digest"] = hashlib.sha256(
        json.dumps(result, sort_keys=True).encode()
    ).hexdigest()
    return result
