# Lab evidence ledger

Target: Ubuntu 24.04, Sunbeam 2024.1/stable. No OpenStack deployment has yet been
validated. Machine reservations and raw results are in `evidence/`.

## Two-host routed baseline

Hosts: blades `10.241.26.11/24`, gadomski `10.241.1.34/24`.
Existing physical default routes were retained. Only the existing routed NIC
carries fabric traffic; additional NICs were not configured for the fabric.

| Check | Observed result | Evidence |
|---|---|---|
| Directed underlay IP PMTU | 1500-byte nonfragmenting probes, 3/3 replies both ways | baseline-pmtu.json |
| Direct VXLAN full-size unicast | 1450-byte IP packets, 5/5 replies both ways | *-direct-vxlan-ping.txt |
| Bridged management and direct external unicast | 3/3 replies each direction/network | baseline-validation.json |
| Oversize IP packets | Local rejection at MTU+1 each direction/network | baseline-validation.json |
| ARP and MAC learning | Neighbor and FDB snapshots retained after pings | baseline-validation.json |
| Broadcast/multicast/unknown unicast | Identifiable raw Ethernet frames received on intended VNI | baseline-l2-probes.json |
| VNI isolation | Zero matching test frames on other VNI during captures | baseline-l2-probes.json |
| Netplan apply | Connectivity, MTU checks and drift checks passed afterward | after-netplan-apply.json |
| networkd restart | Connectivity, MTU checks and drift checks passed afterward | after-networkd-restart.json |

These finite packet samples are not exhaustive isolation or multicast protocol
coverage. MAC learning snapshots are not yet proof of direct-only unicast in a
three-or-more-host mesh. No throughput or CPU claims follow from these pings.

## Recovery experiment

An isolated temporary VNI was applied without sending commit confirmation. The
host-local timer subsequently removed its interfaces and pending journal while
the established baseline remained present. See `rollback-experiment-start.json`
and `rollback-experiment-result.json`. A reboot during the transaction remains
unverified.

## Problems found and corrected

Initial networkd drop-ins were mode 0600. networkd did not load the VXLAN network
configuration. Changing only the owned drop-ins to 0644 restored configuration;
the generator now emits readable systemd config while keeping Netplan and state
files private. Initial status parsing expected `dev`; this iproute2 JSON uses
`ifname`. The parser now accepts both. The corrected checks report no drift.

A normal Netplan generation rewrites unchanged runtime files, causing networkd
reload to reconfigure physical interfaces too. Source Netplan and default routes
were unchanged in the experiment. The apply implementation now preserves runtime
file timestamps when contents are unchanged, to avoid that unnecessary work.
This optimization still needs verification in a subsequent apply.

## Still pending

Reboot recovery; full four-host mesh; failover/GARP
and MAC movement; membership removal/re-addition; product handoff; WireGuard;
three-node Sunbeam deployment; performance characterization; fault injection.

## Three-host extension

Added jasperoid at `10.241.4.44/24`. Every directed underlay pair passed
1500-byte probes (`three-host-pmtu.json`). Apply committed all three hosts,
including repeated all-zero FDB entries with two destinations per VNI.

The synthetic MAC `02:77:88:99:aa:bb` was learned at the test node first with
blades' VTEP address, then with jasperoid's after frames were emitted there
(`mac-mobility.json`). With both test-node VXLAN devices down, blades still
received 5/5 replies from jasperoid (`test-node-disconnected-ping.txt`).

The first three-host all-pairs run overlapped intentional test-node link-down
and recovery work. It contains two failed checks and is retained as
`three-host-validation.json`; it must not be used as a steady-state pass.
A separate undisturbed run is being collected.
