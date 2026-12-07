# Fabric design under evaluation

This design is provisional pending the baseline experiments. It does not claim
performance or HA acceptance.

Each network has a VNI and a per-host kernel VXLAN device. The management network
uses a Linux bridge with host addresses. The external network initially uses a
bare VXLAN handed to Sunbeam's provider bridge on cloud nodes, and a Linux bridge
with the gateway address on the test node. An optional veth handoff will be tested
if lifecycle behavior requires an ownership boundary beyond the VXLAN device.
Every VTEP has one all-zero destination-MAC FDB entry per other network member;
normal dynamic learning should select direct unicast destinations. No lab traffic
passes through the test node unless it is routed workstation/external traffic.

Netplan describes only new virtual interfaces. Persistent networkd drop-ins add
static FDB entries, using `[BridgeFDB]` with `MACAddress=00:00:00:00:00:00`,
`Destination=<peer>` and `AssociatedWith=self`. This capability exists in
[systemd 255](https://www.freedesktop.org/software/systemd/man/255/systemd.network.html).
Multiple identical MAC entries with distinct destinations were verified on
three Ubuntu 24.04 hosts; the two-host fabric also survived Netplan apply and
networkd restart. Committed configuration survived a host reboot; a separate
unconfirmed scratch transaction rolled back successfully during boot.
Netplan supports VXLAN learning and explicit destination port; see the
[Netplan reference](https://netplan.readthedocs.io/en/stable/netplan-yaml/).
Nexo now manages the selected physical NIC MTU through an owned `[Link]`
`MTUBytes=` drop-in attached to its existing dedicated networkd configuration.
Physical interfaces are not enslaved, renumbered or given new routes.

Use a timed rollback before installing virtual-network configuration. Apply only
owned files, configure the selected physical MTU and reconfigure owned virtual devices. Confirm physical SSH
connectivity through a new connection before disarming rollback. Record hashes
of all managed files; refuse to overwrite conflicting or manually modified files.
Destroy deletes only recorded files and interfaces, never a wildcard namespace.
Product OVS bridges remain owned by Sunbeam and must be detached through its
configuration before fabric teardown.

Default to a 9000-byte underlay and verify every directed peer path before commit.
Set the top-level `underlay_mtu` to choose a different fabric-wide budget.
For untagged IPv4 VXLAN, subtract 50 bytes from IP PMTU; IPv6 needs 70 bytes.
An inner VLAN costs another four bytes. Outer physical VLAN tags do not normally
subtract from an already measured IP PMTU. OVN Geneve options and CNI tunnels
require their own measured/configured budget. Configure Neutron path and physical
network MTUs separately.
The configured NIC MTU alone is not evidence of path MTU.

The baseline should preserve native OVN through its default-route endpoint and
configure MicroCeph with the actual routed underlay CIDR list before bootstrap.
Both behaviors require runtime confirmation. A management-overlay fallback must
be recorded if a component cannot use the underlay. Sharing one physical NIC does
not provide independent bandwidth or failure domains.

Users SSH to the test node for CLI testing. Workstation browser/API access uses
sshuttle outside Nexo, scoped to explicit lab CIDRs reachable from that node.
The test node originates proxied connections, so remote services see its address.
No workstation access service, keys, forwarding rules or tunnel MTU are managed
by Nexo. Inter-node VXLAN traffic remains independent of the workstation.
See [access decision](adr/006-remote-access.md) and [access guide](remote-access.md).
