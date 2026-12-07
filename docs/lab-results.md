# Lab evidence ledger

This is a historical experiment ledger. WireGuard was subsequently removed from
Nexo; current workstation access uses [sshuttle](remote-access.md). Recorded
WireGuard measurements below do not describe a supported Nexo feature.

Target: Ubuntu 24.04, Sunbeam 2024.1/stable. The [6 December 2026 three-node manual test](../evidence/manual-64core/README.md) passed deployment, per-host VM creation, cross-host networking and volume persistence with three documented operational workarounds. Full HA/failover acceptance remains pending. Earlier entries below describe their historical state; machine reservations and raw results are in `evidence/`.

## HA follow-up on 6 December 2026

The [two-reboot HA test](../evidence/manual-64core/HA-RESULTS.md) demonstrated VIP failover, MySQL primary election, and continuous I/O on surviving VMs. It also exposed API interruptions, single-controller management downtime, and manual routing/VM recovery requirements. This is not a clean full-stack HA pass.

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

## Pending at this historical stage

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

## Host reboot persistence

Jasperoid was rebooted using a one-shot systemd timer. SSH became available
after its hardware boot sequence. `jasperoid-post-reboot.json` confirms a new
boot ID, identical routes, no enhanced fabric drift, and 20/20 full-MTU ICMP
replies to blades. This verifies an ordinary committed-configuration reboot;
reboot during an uncommitted transaction remains untested.

## Routed WireGuard access

The user activated `lfwgsunbeam` on the workstation. The gateway handshake
succeeded, but the initial MTU 1380 caused large packets and SSH key exchange
to stall. A gateway echo size sweep delivered 3/3 packets at each tested size
through 1280 bytes and 0/3 at each tested size from 1308 through 1380 bytes.
These are inner IP sizes, not raw UDP payload lengths. The existing workstation
VPN interface reported MTU 1500, illustrating why configured link MTU was
insufficient evidence. Raw checks: `wireguard-size-sweep.json` and
`wireguard-forwarding-diagnostic.json`.

The owned gateway was destroyed/recreated at MTU 1280; the user applied that
MTU to the active workstation interface. Authenticated SSH then succeeded to
blades and jasperoid over both management and external networks. The recorded
SSH source was the gateway's corresponding fabric address, confirming scoped
SNAT (`workstation-wireguard-access.json`). Packet capture also showed the
translation and reverse traffic.

Initial UDP tests lacked an explicit server-readiness check. The harness now
waits for a unique readiness marker and records endpoint timestamps. The
controlled repeat delivered 10/10 management and 9/10 external 1280-byte
packets; the receiver observed the gateway source address. A 1281-byte packet
was locally rejected with `Message too long`. This demonstrates routed access
and the configured MTU boundary, **not loss-free access**. Earlier failed
samples are retained; readiness timing and handshake timing were not controlled
in those samples. No OpenStack endpoint or optional L2 access is claimed.

## Approved physical offload comparison

The user explicitly approved a temporary test on gadomski `eno3` with a
host-local restoration watchdog. Baseline packet losses were 5%, 2%, 4%; with
checksum/segmentation/GRO offloads disabled, 7%, 2%, 4%; after restoration,
2%, 5%, 3% (100 packets per run). Offload disabling did not remove the loss.
Raw flags and probes: `offload-experiment-result.json`.

Restoring TSO also enabled dependent `tx-tcp-mangleid-segmentation`, which had
originally been off. This was detected, explicitly restored to off, and the
entire feature map then matched the original (`offload-final-restoration.json`).
The experiment helper now restores dependent differences as well as requested
flags. No physical addresses or routes were changed.

## Four-host mesh and stock CLI input validation

Rebbi joined the management and external fabric; apply committed on all four
hosts. Runtime status found no drift. The 100-packet all-pairs soak delivered
100/100 in both directions on both networks among blades, jasperoid and rebbi.
Some paths involving gadomski still lost packets (`four-host-mesh-soak.json`).
The short PMTU probe on rebbi→gadomski lost one 1500-byte packet and its binary
search returned an ambiguous smaller size; a subsequent full-size run delivered
18/20. This is intermittent loss, not evidence of an exact 1463-byte PMTU.

Lubbock provisioning ended in MAAS deployment failure after roughly one hour.
Buzzar was reserved as a replacement test-node candidate.

Stock openstack revision 1169 (`2024.1-d392d37a`) was installed on the three
cloud-node candidates. No cluster bootstrap has run. Generated network-only
manifest inputs passed the `Manifest.model_validate` model from that installed
snap, with explicit virtual external NICs, native Ceph network CIDRs, native
OVN address selection and separate provider/Geneve MTU inputs. This validates
the manifest schema; charm deployment and service behavior remain unverified.
The candidate Sunbeam topology is **not applied**: cloud external interfaces
remain numbered for independent testing until handoff.

## Membership lifecycle correction

The first rebbi removal deleted its owned interfaces and files, but networkd
left obsolete all-zero static flood entries on the other VTEPs after reload.
The previous status check also missed extra entries. The raw first attempt is
retained in `three-host-after-removal-status.json`. This was a tooling defect.

Apply now removes only obsolete flood destinations from the recorded prior
plan, and status flags unexpected destinations. Rollback similarly removes
newly added destinations when restoring a previous plan. Unit tests verify
that foreign destinations are not deleted. A repeated removal found no rebbi
flood entries and no drift on the remaining three hosts
(`three-host-removal-fixed-status.json`); re-addition results are recorded
separately.

Buzzar's installer failed while clearing stale LVM state: curtin attempted to
wipe `/dev/default/LXDThinPool`, which was no longer present. No manual storage
repair was attempted. This is separate from the fabric packet-loss issue.

## Reboot during an unconfirmed transaction

An isolated scratch fabric was applied on rebbi without committing, then the
host rebooted. The new boot ID and current-boot journal show that the persistent
recovery service ran successfully. All recorded scratch configuration files and
interfaces were absent afterward, and the pending journal was cleared. The
separate committed Sunbeam fabric remained installed with no drift. Evidence:
`boot-rollback-start.json` and `boot-rollback-result.json`. This validates boot
rollback independently of the earlier transient timer rollback test.

## Replacement test-node reservation

Ziptoad provisioned successfully at `10.241.6.26`; discovery found one active
physical uplink (`eno5`) and a second port without carrier. Native DF probes
between ziptoad and rebbi delivered 100/100 full-size 1500-byte IP packets in
both directions (`ziptoad-rebbi-underlay.json`). Other peer paths and overlay
membership remain to be checked after the performance survey. Gadomski remains
the active optional WireGuard gateway during this transition.

## Faster VTEP and replacement test node

Discovery found existing 100G addressed interfaces on rebbi and a 20G active
link on ziptoad. Rebbi's VTEP was deliberately recreated using `10.241.56.11`,
with `ssh_address: 10.241.22.12` retaining the original administration path.
All five hosts committed the updated virtual-only fabric and reported no drift.

The 100-packet full-MTU overlay soak passed every directed management/external
path among blades, jasperoid, rebbi and ziptoad. Paths involving the separate
optional gadomski access node still showed loss. This establishes a four-host
functional baseline; it does not establish a loss-free five-host fabric or
workstation path. Evidence: `five-host-fast-apply.json`,
`five-host-fast-status.json`, `five-host-fast-mesh-soak.json`.

## Stock node preparation and initial bootstrap

All three nodes installed Juju 3.6.29 through the unmodified generated scripts.
Fresh sessions verified the required groups and snap SSH-key connection.
Physical addresses, physical routes and policy rules remained unchanged
(`sunbeam-prepare-network-preservation.json`). Blades uses an explicit
10.232.0.0/24 LXD subnet and a directory storage pool for the temporary controller.

Two launcher issues were corrected without product changes: a transient unit
interpreted a zero start timeout literally, and the custom service context
failed Juju snap cgroup tracking. The remaining bootstrap step ran from a normal
SSH session. LXD then encountered the known stale-mount-namespace symptom after
parallel snap installation was enabled following LXD initialization. With no
instances present, stopping LXD, discarding its snap namespace and starting it
again allowed stock `juju bootstrap localhost` to complete. Future preparation
should enable the stock parallel-instance setting before initializing LXD.
See [upstream issue](https://github.com/canonical/lxd/issues/12168); the observed
recovery is recorded in `lxd-namespace-recovery.json`.

The manifest with explicit, signature-free OSD devices passed the installed
Sunbeam schema. The cloud external VXLAN addresses were removed for provider
handoff; the test/access-node addresses remain. Self-SSH in the OpenStack snap
context succeeded on all three management addresses.

During Sunbeam manual-machine provisioning, an OS package upgrade stopped the
SSH listener for approximately 107 seconds (23:42:12–23:43:59 UTC). The original
bootstrap SSH session remained connected, but fresh connections were refused.
Physical SSH subsequently recovered; addresses and routes remained present.
The package history records an openssh-server upgrade from Ubuntu revision
3ubuntu13.19 to 3ubuntu13.20. This is a stock provisioning availability effect,
not a loss-free SSH acceptance result; see `blades-physical-ssh-diagnostic.json`
and `blades-bootstrap-ssh-recovery.json`.

The first Kubernetes node became Ready on management address `10.231.100.11`.
The Juju controller migrated to Kubernetes and received MetalLB VIP
`10.231.100.100`; ziptoad connected to its TCP API port 17070 from
`10.231.100.15`. This verifies initial cross-subnet VIP reachability, not HA
failover. Evidence: `initial-k8s-network-state.json` and
`initial-controller-vip-test-node.json`.

Cilium's generated device selector names the management bridge, but the initial
Cilium host/VXLAN devices have MTU 1450 and some existing pod-side host links
have MTU 1500. The lab overlay itself has MTU 1450. Cross-node pod packet-size
validation remains required before accepting nested CNI networking; no MTU
workaround has been applied.

The initial Ceph monitor advertises native address `10.241.26.11` on ports
3300/6789. Both `public_network` and `cluster_network` contain the three
configured native CIDRs, including rebbi's fast `10.241.56.0/21` subnet.
At this snapshot no OSDs had been added yet, so storage health and data transfer
are not established (`initial-ceph-network-state.json`).

Initial HTTP requests from both the test node and the workstation over optional
WireGuard reached all three Traefik VIPs (HTTP 404 at `/`). This verifies
ingress transport, not application readiness or authentication. The chosen
blades OSD was subsequently added successfully. OpenStack service integrations
were still converging at this stage.

Horizon login-page and six static-asset downloads passed from both access paths,
with matching asset hashes (`horizon-login-page-access.json`). The public
dashboard is `http://10.231.100.105/openstack-horizon`. Authenticated operations
and HA remain pending.

The initial hypervisor snap configuration selected `10.241.26.11` for both
`node.ip-address` and `network.ip-address`. At that snapshot its OVS database
socket was not yet present while service integrations initialized, so this is
configuration evidence rather than a verified running tunnel endpoint
(`initial-hypervisor-network-state.json`).

## First node bootstrapped

Stock `sunbeam cluster bootstrap --role control,compute,storage --topology multi`
completed on blades (`sunbeam-bootstrap-result.json`). Running OVS reports
`ovn-encap-ip=10.241.26.11`; `br-int` and `br-ex` exist. The provider VXLAN is
not yet attached to `br-ex`; that handoff still requires deployment configuration.
Ceph has an OSD and its remaining warning is the expected lack of pool replicas
on a single node. This is not HA acceptance.

The complete physical route table and physical addresses match the pre-bootstrap
snapshot. Stock bootstrap changed policy rules: the local-table lookup moved
from priority 0 to 100 and a priority-9 `fwmark 0x200/0xf00` lookup of table 2004
was added. These are recorded as changes, not counted as unchanged state.
Evidence: `blades-after-bootstrap.json` and
`blades-bootstrap-network-preservation.json`.

Authenticated API access passed from ziptoad with OpenStackClient 6.6.0: the
CLI retrieved a nine-service catalog. Workstation access over optional WireGuard
also passed Keystone password authentication (HTTP 201) and a service-list request
(HTTP 200, nine services). Credentials and issued tokens are excluded from
evidence. See `test-node-authenticated-catalog.json` and
`workstation-authenticated-api.json`. This does not establish VM or volume
functionality.

## Two-node Cilium packet boundary

Jasperoid joined Juju and Kubernetes on management address `10.231.100.13`.
New diagnostic pods on blades/jasperoid use default-route MTU 1400 with veth
MTU 1450. Both directions delivered 5/5 packets at 1400-byte IP size. Sizes
1401, 1450 and 1500 were rejected locally with `message too long, mtu=1400`;
these are expected size-limit failures, not unexplained network loss. Captured
Cilium packets at the valid boundary were 1450 bytes on the management bridge
and unfragmented. No product or Cilium MTU configuration was changed.

Evidence: `cni-mtu-probe-resources.json`, `cni-packet-sizes-stock.json`,
`cni-stock-route-mtu.json`. The diagnostic namespace is owned by this test and
retained temporarily for three-node checks. This does not yet validate old pod
routes or application MTUs inside OpenStack instances.

## Existing pod MTU workaround

Five pre-existing system pods retained route MTU 1450. The old rawfile CSI
controller lost 1401-byte probes and fragmented 1450-byte traffic. Targeted
controller restarts, with CSI node pods restarted one at a time, recreated their
network namespaces. All 37 inventoried pods then had route MTU 1400; the
formerly affected workload passed both 1400-byte boundary tests without captured
fragmentation and rejected oversized DF probes locally. Authentication, the
Juju VIP and Horizon remained accessible after the workaround.

This distinguishes working stock behavior for new pods from the external
restart workaround needed for existing pods. Product code was not changed.
See [limitation and candidate improvement](limitations.md) for source paths,
evidence and the remaining small-fragment-loss question.

## Second node joined

Jasperoid's stock join completed successfully (`jasperoid-join-result.json`).
Test-node API queries reported both Nova compute services and both Cinder volume
services enabled/up. Hypervisor host addresses are native `10.241.26.11` and
`10.241.4.44` (`two-node-cloud-services.json`). A third node and control-plane
resize are still required for HA validation.
