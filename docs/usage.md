# How to use Nexo

This guide builds an independent VXLAN network between already provisioned lab
machines. It covers the fabric tool, measurements and optional workstation access.
Sunbeam deployment is a separate step; this tool does not reserve machines,
install OpenStack or provide VM Internet egress. It manages the MTU of the
selected physical underlay NIC; existing addresses and routes remain configured
by their original network manager.

Use [command and topology reference](command-reference.md) for fields, defaults,
outputs and exit codes. Review [current limitations](limitations.md) and
[recorded lab results](lab-results.md) before relying on an experimental feature.

## 1. Install the local tool

From a checkout, use uv. The development interpreter is pinned to Python 3.12;
the runtime package supports Python 3.10 or newer:

```sh
uv sync --locked
uv run --locked nexo --help
mkdir -p evidence
```

All source-checkout commands below run through the locked uv environment.
For snap delivery, see [snap packaging](packaging.md); installed snaps use
`nexo` directly and do not require uv on the operator workstation. Keep a stable
working directory: SSH known-host records live in `.private/`
relative to it. Never commit that directory.

On each Ubuntu host, provide working key-based SSH, noninteractive sudo, Python 3,
Netplan with networkd, iproute2 and ping. Performance tests also require iperf3
and `ss`; `--perf` requires a working privileged perf installation. Workstation browser access uses sshuttle separately.

Reserve and provision machines with your normal authenticated Testflinger CLI.
Rackhound can help choose candidates; a machine name maps to its Testflinger
agent. Check the locally installed CLI help for reservation syntax and limits.
The repository's `tools/testflinger` launcher is specific to the original
workstation and is not a portable installation method.

## 2. Prepare a topology and choose fast links

Copy the documentation example, then edit it before contacting hosts:

```sh
cp examples/topology.yaml lab.yaml
```

Replace all documentation IP addresses with real, already assigned addresses.
Choose unused overlay CIDRs and VNIs; avoid existing host, workload and workstation
networks. Update the host names, memberships and explicit overlay assignments.
The checked-in `reserved-*.yaml` files describe past reservations, not machines
available for arbitrary reuse.

To retain an administration path while selecting a fast VTEP address:

```yaml
underlay_preferences:
  preferred_min_speed_mbps: 10000
hosts:
  node1:
    ssh_user: ubuntu
    ssh_address: 192.0.2.11
    underlay_address: 198.51.100.11
```

Those addresses are illustrative. `underlay_address` selects the existing source
IP for VXLAN, while `ssh_address` selects how the tool logs in. It does not assign
either address to a physical NIC.

Run discovery against the edited file:

```sh
uv run --locked nexo discover lab.yaml --output evidence/discovery.json
```

For each host, inspect `underlay_selection.recommended_address`, `candidates` and
`warnings`. The default preference is **10,000 Mbit/s (10 Gbit/s)**. Discovery ranks
active physical NICs by negotiated speed and checks that routes to every listed
peer use the candidate NIC. A slower known-speed candidate can be recommended;
unknown speed never counts as fast.

If you choose a recommendation, edit `underlay_address` explicitly and rerun
discovery for the complete peer set. Check that SSH still reaches every host.
See [underlay selection](underlay-selection.md) for scope and migration limits.

## 3. Choose the fabric MTU and review the plan

The default is a 9000-byte physical underlay and the largest untagged VXLAN MTU
that fits: 8950 bytes over IPv4 or 8930 over IPv6. This setting applies to the
whole topology, including native storage/data interfaces:

```yaml
underlay_mtu: 9000
```

Omit per-network `mtu` and `underlay_pmtu` to inherit that budget. If the lab only
supports standard frames, set `underlay_mtu: 1500`; overlays then default to
1450/1430. Explicit per-network values remain supported for smaller budgets.
The separate `sunbeam.data_path_mtu` also defaults to the fabric underlay value.

The selected source address must belong to an unenslaved physical NIC managed
by networkd with a dedicated Name or MAC match. Bonds, VLAN devices and shared
wildcard networkd matches are rejected before changes. Apply checks driver limits,
persists only the MTU through an owned drop-in, and probes every directed peer
path at the requested size before committing. A failed probe aborts apply rather
than silently reducing MTU: loss or filtering can resemble an MTU limit.

For a read-only view of current packet-size reachability:

```sh
uv run --locked nexo pmtu lab.yaml --output evidence/pmtu.json
```

This command does not raise NIC MTUs. A result capped by a source NIC currently
set to 1500 does not establish a 1500-byte network limit. Apply's privileged DF
probes run after raising endpoint MTUs and bypass cached PMTU values.

```sh
uv run --locked nexo plan lab.yaml --output evidence/plan.json
uv run --locked nexo apply lab.yaml --dry-run --output evidence/apply-preview.json
```

Review generated virtual interfaces, files, addresses and flood peers. Pin explicit
addresses before changing membership; automatic allocation depends on sorted
membership. For Sunbeam handoff, keep cloud external ports unnumbered and direct,
and give the test/external node an address on that network.

## 4. Apply and check the fabric

```sh
uv run --locked nexo apply lab.yaml --output evidence/apply.json
uv run --locked nexo status lab.yaml --output evidence/status.json
uv run --locked nexo validate lab.yaml --output evidence/validation.json
```

Apply preflights selected hosts before making changes, then prepares them in
parallel with independent host-local rollback timers. The rollback window is
scaled to the peer count (at least 300 seconds, at most one hour). Directed
underlay probes run while every changed host remains pending. Only after all
probes pass does the tool reconnect and commit the hosts in parallel. Prepare/probe failure
rolls back new transactions; an SSH failure during commit can leave earlier
hosts committed. Errors identify those hosts and any rollback failures; local
timers recover unreachable pending hosts. Inspect status before retrying.
An MTU change can briefly flap a NIC. The route guard allows up to 20 samples
at half-second intervals for the exact original defaults to return; persistent
changes still abort. Do not remove recovery records to bypass a pending transaction.

An initial MTU increase should target the complete topology. With `--host`,
only selected hosts are changed/contacted over SSH and used as probe sources;
they still probe every configured peer, which must already support the target MTU.
Destroy removes the owned drop-in and restores the original physical MTU.

Confirm `installed: true`, `pending: false` and an empty `drift` list in each status
record. Validation tests numbered overlay peers and MTU boundaries; it skips
unnumbered external handoff ports. A successful validation is not a test of
OpenStack services, HA, storage, floating IPs or migration.

For an intentional per-host operation, repeat `--host` as needed:

```sh
uv run --locked nexo status lab.yaml --host node1 --host node2
```

The topology is still validated in full. Removed hosts are not automatically
cleaned up. VTEP, VNI and interface-set changes need deliberate migration;
ordinary apply refuses them.

## 5. Access the lab through the test node

For CLI testing, SSH to the test node's administration address and run the
OpenStack client there with your separately provisioned credentials.

For browser/API access from your workstation, install sshuttle and proxy only the
lab subnets reachable from that node. Replace `test-node` and these example CIDRs:

```sh
uv tool install sshuttle
sshuttle -r ubuntu@test-node 10.231.100.0/24 10.231.106.0/24
```

Keep sshuttle running, then open the actual Horizon URL advertised by Sunbeam.
Stop it with Ctrl-C before releasing the reservation. No Nexo topology access
section or gateway service is needed. See [remote access](remote-access.md) for
SSH setup, DNS, privileges and protocol limits.

## 6. Generate Sunbeam network inputs

Add a `sunbeam` section with cloud nodes, discovered hostnames, gateway, address
pools and storage CIDRs. Use [Sunbeam inputs](sunbeam-inputs.md) and the
`sunbeam` section of `examples/sunbeam-baseline.yaml` as field references.
Do not reuse its host addresses or OSD device selections for a new reservation.

```sh
uv run --locked nexo sunbeam-inputs lab.yaml --output evidence/sunbeam-network-inputs.yaml
```

Review and merge these network-only settings into the deployment manifest for
`2024.1/stable`. The command does not bootstrap, join, resize or configure a cloud.
The native data-path setting also means fabric VTEP selection does not alone
force every Sunbeam service to use that same physical interface.

## 7. Measure throughput and latency

Choose two distinct hosts with numbered membership in each requested network.
Start with management and underlay; cloud external ports handed to OVS are
unnumbered and cannot be used by the host-address benchmark.

```sh
uv run --locked nexo benchmark lab.yaml --source node1 --target node2 \
  --networks underlay management --protocol tcp --sizes 32768 \
  --streams 1 4 --duration 10 --repeats 3 --output evidence/tcp.json

uv run --locked nexo benchmark lab.yaml --source node1 --target node2 \
  --networks underlay management --protocol udp --rates 1000000 100000000 \
  --sizes 128 1200 --streams 1 --duration 10 --repeats 3 \
  --output evidence/udp.json

uv run --locked nexo latency lab.yaml --source node1 --target node2 \
  --networks underlay management --sizes 56 1200 --count 1000 \
  --interval .02 --repeats 5 --seed 42 --output evidence/latency.json

uv run --locked python tools/report_benchmark.py evidence/udp.json --output evidence/udp-summary
```

Add `--reverse` to benchmark the reverse traffic direction. UDP rates are
bits/second **per stream**; TCP ignores them. Benchmark runs sequential trials;
latency randomizes its trial order using the recorded seed. Each saves partial
results after a finished trial. Inspect completion, loss and raw errors, not only
throughput or process exit status.

The reporting script writes CSV; `--plot` additionally writes PNG and PDF and
uses the locked reports extra:

```sh
uv run --locked --extra reports python tools/report_benchmark.py evidence/udp.json \
  --output evidence/udp-summary --plot
```

CPU counters are host-wide and include the traffic generator
and background activity. RTT is not one-way or application latency. See
[performance results](performance.md) for the existing evidence and its limits.

## 8. Tear down deliberately

Stop any workstation sshuttle session with Ctrl-C.

Detach or remove product workloads and their bridge attachments using the product's
own lifecycle procedure before fabric teardown. Then preview and destroy:

```sh
uv run --locked nexo destroy lab.yaml --dry-run
uv run --locked nexo destroy lab.yaml
```

The preview is the compiled desired plan, not a live inventory of deletion
operations. Actual destroy uses each host's recorded ownership, refuses modified
files and attached product bridges. Release Testflinger reservations separately.
