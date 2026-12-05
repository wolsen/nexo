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

Reboot recovery; full four-host mesh; membership removal/re-addition; product handoff; WireGuard;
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
The undisturbed run is retained as `three-host-validation-undisturbed.json`;
it also failed a unicast check, as detailed below.

## Overlay-loss investigation (acceptance blocker)

The undisturbed three-host run also lost a packet. A subsequent 100-packet
comparison delivered 100/100 native ICMP, 97/100 bridged VXLAN and 94/100 direct
VXLAN (`loss-investigation-100-pings.json`). No NIC, UDP checksum or qdisc drop
counter explained it in the collected snapshots.

Simultaneous endpoint captures reproduced 95/100 delivery. Sequence analysis
found all 100 requests at the sender's physical-interface capture, but sequences
4, 10, 22, 45 and 49 never appeared at the receiver's physical interface. Every
request observed at the receiver was decapsulated and answered. This localizes
loss between the capture points; it does not by itself distinguish transmitter
hardware, physical path or receiver hardware. Both tcpdump instances reported
zero capture drops. Raw captures are stored as text in `*-loss-capture.json`,
with sequence analysis in `capture-sequence-analysis.json`.

A disposable direct VXLAN on UDP 14789 also lost packets: 98/100, 98/100 and
96/100. Changing destination port alone is therefore not a demonstrated fix.
Ordinary UDP and checksummed VXLAN comparisons are the next discriminating tests.
Do not use the earlier short successful pings as evidence of a loss-free fabric.

Ordinary routed UDP echo on port 25001 delivered 200/200 full-size packets
(`native-udp-echo.json`). This argues against a general low-rate UDP loss problem
for that flow; the checked VXLAN comparison is still pending.

Checksummed disposable VXLAN also lost packets (98/100, 94/100, 96/100).
`*-checksummed-vxlan-link.txt` confirms `udpcsum` was applied. A size/pair
comparison delivered 99/100 small and 98/100 medium packets from gadomski to
blades, but 100/100 full-size packets from jasperoid to blades. These samples
suggest a host/path dependency; they are insufficient to identify a root cause.

Disabling TX/GSO/GRO/TSO on the disposable VXLAN devices did not fix loss:
94/100, 97/100 and 96/100 (`udp14789-software-comparison.json`). Physical
NIC configuration was not changed. Reverse-direction ICMP blades→gadomski
also lost 3/100; gadomski→jasperoid delivered 100/100. At two probes/second,
gadomski→blades delivered 56/60 (`slow-icmp-comparison.json`).

**Native UDP also reproduces loss.** Three 5-second iperf3 trials at 1 Mbit/s,
1200-byte payloads, delivered losses of 0%, 2.879% and 3.455% on the native
path; direct VXLAN gave 2.879%, 0%, 2.879%; bridged VXLAN gave 0%, 0%, 2.879%.
Each trial sent 521 datagrams. Raw client/server JSON is in
`loss-protocol-comparison.json`. This supersedes an overlay-specific diagnosis:
the earlier loss-free native echo flow does not establish an entirely healthy
underlay. Flow-dependent routing or endpoint processing are hypotheses, not
proven causes. These low-rate diagnostic runs are not performance benchmarks.
Host routing/filtering/qdisc snapshots are in `*-path-check.txt`.

## VIP movement and gratuitous ARP

`tools/vip_movement.py` moved temporary management VIP `10.231.100.250`
from blades to jasperoid. The gadomski observer captured all three unsolicited
ARP requests from each owner, changed its neighbor MAC from
`32:f8:3a:05:6d:d0` to `8e:ca:0c:fe:7c:8b`, and received 5/5 ICMP replies
after each move. The VIP was deleted in cleanup. `vip-movement.json` contains
packet text, neighbor state, owner links and ping results. This tests fabric
behavior, not MetalLB or OpenStack failover.

## Benchmark harness smoke check

Six sequential 3-second, 1 Mbit/s, 1200-byte UDP trials completed through the
new topology-driven `benchmark` command (`benchmark-harness-check.json`).
The two native runs lost 0% and 4.473%; management 0% and 0%; external 2.236%
and 1.278%. This checks the harness and reproduces the blocker. It is **not**
a controlled overhead comparison: source-inspection downloads and reboot work
overlapped parts of this diagnostic session. Raw CPU and network counters are
retained, with that limitation.

## Workstation access prerequisite

`wg` and `wg-quick` are installed on the workstation. Elevated tool execution
can read its routes, but `sudo -n true` fails because no-new-privileges remains
set. Actual workstation interface activation therefore requires a user-run
command outside this execution environment. No workstation networking was changed.
