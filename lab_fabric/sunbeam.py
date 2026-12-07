"""Generate network-only Sunbeam manifest inputs; never deploy or edit products."""

import ipaddress
import re


def render(topology, plan):
    """Render network-only inputs for the supported Sunbeam deployment.

    Requires explicit discovered hostnames, native storage CIDRs, reserved VIP/FIP
    pools and unnumbered direct provider ports. Does not deploy Sunbeam.

    Raises:
        ValueError: Required bindings, addresses, ranges or MTUs are invalid.

    Args:
        topology (dict[str, object]): Parsed version-1 topology; see docs/command-reference.md for fields.
        plan (dict[str, object]): Compiled fabric plan from compile_topology, with per-host networks and files.

    Returns:
        dict[str, object]: Manifest core/config/software mapping suitable for YAML serialization.
    """
    cfg = topology.get("sunbeam", {})
    nodes = cfg.get("nodes", [])
    if (
        not nodes
        or len(set(nodes)) != len(nodes)
        or not set(nodes) <= set(topology["hosts"])
    ):
        raise ValueError("sunbeam.nodes must list distinct topology hosts")
    management = cfg.get("management_network", "management")
    external = cfg.get("external_network", "external")
    gateway = cfg.get("gateway")
    if gateway not in plan["hosts"] or gateway in nodes:
        raise ValueError("Sunbeam gateway must be a separate topology host")

    def network(host, name):
        """Resolve one required VXLAN network from the enclosing compiled plan.

        Raises:
            ValueError: The host lacks the required VXLAN membership.

        Args:
            host (str): Topology host name.
            name (str): Required management or external network name.

        Returns:
            dict: Matching compiled network record.
        """
        n = plan["hosts"][host]["networks"].get(name, {})
        if n.get("type") != "vxlan":
            raise ValueError(
                "initial Sunbeam inputs require VXLAN management/external membership"
            )
        return n

    management_net = network(nodes[0], management)
    external_net = network(gateway, external)
    if not external_net["address"]:
        raise ValueError("external gateway needs an address")

    def pool(field, net):
        """Validate a Sunbeam address range against its subnet and host assignments.

        Raises:
            ValueError: The range is malformed, reversed, out of subnet or overlaps a host.

        Args:
            field (str): Configuration key holding a first-last address range.
            net (dict): Compiled network record containing cidr.

        Returns:
            str: Original validated range.
        """
        value = cfg.get(field, "")
        try:
            first, last = map(ipaddress.ip_address, value.split("-"))
        except ValueError as e:
            raise ValueError(field + " must be first-last") from e
        subnet = ipaddress.ip_network(net["cidr"])
        if not (first in subnet and last in subnet and int(first) <= int(last)):
            raise ValueError(field + " must be ordered and contained in its network")
        for h in plan["hosts"].values():
            for n in h["networks"].values():
                if n.get("address") and int(first) <= int(
                    ipaddress.ip_address(n["address"])
                ) <= int(last):
                    raise ValueError(field + " overlaps a host address")
        return value

    vips = pool("vip_range", management_net)
    fips = pool("floating_ip_range", external_net)
    hostnames = cfg.get("hostnames", {})
    if set(hostnames) != set(nodes) or len(set(hostnames.values())) != len(nodes):
        raise ValueError(
            "sunbeam.hostnames must explicitly map every cloud node to its discovered Sunbeam hostname"
        )
    if any(
        not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", h) for h in hostnames.values()
    ):
        raise ValueError("invalid Sunbeam hostname")
    nics = {}
    for node in nodes:
        m = network(node, management)
        e = network(node, external)
        if not m["address"] or m["cidr"] != management_net["cidr"]:
            raise ValueError("cloud nodes need common numbered management membership")
        if e["address"] is not None or e["interface"] != e["vxlan"]:
            raise ValueError(
                "cloud external interfaces must be unnumbered direct VXLAN before product handoff"
            )
        nics[hostnames[node]] = e["interface"]
    cidrs = [
        ipaddress.ip_network(x, strict=True)
        for x in cfg.get("storage_underlay_cidrs", [])
    ]
    if not cidrs or any(
        not any(
            ipaddress.ip_address(topology["hosts"][n]["underlay_address"]) in c
            for c in cidrs
        )
        for n in nodes
    ):
        raise ValueError(
            "storage_underlay_cidrs must cover each cloud underlay address"
        )
    overlays = [
        ipaddress.ip_network(n["cidr"])
        for n in topology["networks"].values()
        if n["type"] == "vxlan"
    ]
    if any(c.overlaps(n) for c in cidrs for n in overlays):
        raise ValueError("storage underlay CIDRs must not overlap overlay networks")
    data_mtu = cfg.get("data_path_mtu", topology.get("underlay_mtu", 9000))
    if type(data_mtu) is not int or not 576 <= data_mtu <= topology.get(
        "underlay_mtu", 9000
    ):
        raise ValueError(
            "data_path_mtu must be an integer within the configured underlay_mtu"
        )
    physnet = cfg.get("physnet", "physnet1")
    if not re.fullmatch("[a-zA-Z][a-zA-Z0-9_-]*", physnet):
        raise ValueError("invalid physnet")
    storage = ",".join(map(str, cidrs))
    return {
        "core": {
            "config": {
                "bootstrap": {"management_cidr": management_net["cidr"]},
                "k8s-addons": {"loadbalancer": vips},
                "user": {"remote_access_location": "remote", "physnet": physnet},
                "external-networks": {
                    physnet: {
                        "nics": nics,
                        "cidr": external_net["cidr"],
                        "gateway": external_net["address"],
                        "range": fips,
                        "network_type": "flat",
                    }
                },
            },
            "software": {
                "charms": {
                    "microceph": {
                        "config": {
                            "ceph-public-network": storage,
                            "ceph-cluster-network": storage,
                        }
                    },
                    "openstack-hypervisor": {"config": {"use-data-binding": False}},
                    "neutron-k8s": {
                        "config": {
                            "global-physnet-mtu": data_mtu,
                            "path-mtu": data_mtu,
                            "physical-network-mtus": physnet
                            + ":"
                            + str(external_net["mtu"]),
                        }
                    },
                }
            },
        }
    }
