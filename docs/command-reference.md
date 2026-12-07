# Nexo command and configuration reference

Commands accept a YAML topology path. In a source checkout use
`uv run --locked nexo`; the installed snap exposes `nexo` directly. The [usage guide](usage.md) gives the operating
sequence; [developer reference](development.md) describes internal contracts.

## Commands

| Command | Effect and output |
|---|---|
| `plan TOPOLOGY` | Local validation and deterministic per-host configuration; no remote calls. |
| `discover TOPOLOGY` | SSH inventory, physical link speeds and source-specific peer routes; recommends existing addresses without changing networking. |
| `pmtu TOPOLOGY` | Directed host-to-host DF ICMP size probes with raw output. |
| `apply TOPOLOGY` | Preflight, parallel guarded preparation, directed MTU verification, fresh SSH connections and commit. |
| `status TOPOLOGY` | Reports installation, pending transaction, owned-file/runtime drift, links, addresses, routes and FDB. Compares installed state, not a proposed replacement plan. |
| `destroy TOPOLOGY` | Removes recorded owned fabric resources, subject to drift/attachment checks. |
| `validate TOPOLOGY` | Numbered VXLAN all-pairs unicast, interface MTU boundaries, neighbor/FDB snapshots and installed-state drift. |
| `sunbeam-inputs TOPOLOGY` | Emits network-only Sunbeam manifest YAML; does not deploy anything. |
| `benchmark TOPOLOGY` | Sequential iperf matrix with raw host CPU/network counters; JSON output required. |
| `latency TOPOLOGY` | Randomized ICMP RTT matrix with raw replies, loss and quantiles; JSON output required. |

All commands accept `--output PATH`. Without it, commands other than benchmark
and latency print results to stdout. Output is JSON except `sunbeam-inputs`, which
emits YAML. Parent directories must already exist; output files are overwritten.

`apply`, `status` and `destroy` accept repeatable `--host NAME` selectors. `apply`
and `destroy` accept `--dry-run`, which returns the compiled topology plus any
selected target names without SSH. Destroy dry-run does not enumerate live
resources or run actual teardown refusal checks.

All commands compile the complete topology first, including status and destroy.
A selector restricts contacted hosts, not schema validation. A host removed from
a file is never automatically contacted or cleaned up.

## Measurement options

Both measurement commands require `--source NAME`, `--target NAME` and
`--output PATH`. `--networks NAME [NAME ...]` defaults to `underlay`. Other names
must have numbered membership on both endpoints; source and target must differ.

| Benchmark option | Default | Meaning |
|---|---|---|
| `--protocol tcp\|udp` | `udp` | Traffic protocol. |
| `--duration SECONDS` | `10` | Duration per trial; 1–3600. |
| `--repeats N` | `3` | Repetitions per matrix combination; 1–100. |
| `--rates BPS [BPS ...]` | `1000000` | Positive UDP offered rates per stream. TCP ignores rate, although each supplied value still creates a matrix combination. |
| `--sizes BYTES [BYTES ...]` | `1200` | UDP payload or TCP write buffer; 1–65507. |
| `--streams N [N ...]` | `1` | Parallel streams per trial; 1–128. |
| `--reverse` | false | Reverse data direction; source still initiates the client connection. |
| `--port PORT` | `25003` | Target listener port; 1024–65535. |
| `--perf` | false | Host-wide cycles and instructions via `sudo -n perf`. |

| Latency option | Default | Meaning |
|---|---|---|
| `--sizes BYTES [BYTES ...]` | `56 1200` | ICMP payload bytes, excluding headers; 0–65507. |
| `--count N` | `1000` | Requested probes per trial; 1–10000. |
| `--interval SECONDS` | `0.02` | Probe interval; 0.002–10. Very short intervals may need additional remote privileges. |
| `--repeats N` | `5` | Repetitions per path/size combination; 1–100. |
| `--seed N` | `0` | Reproducible local trial-order shuffle seed. |

Benchmark records `completed` per finished trial and saves it before rejecting a
failed iperf result. Failures before a trial completes may leave only earlier
trials. Latency retains ping return codes and stderr; its normal exit does not
assert zero loss. RTT quantiles use the nearest rank among exact received samples.
Duplicates are excluded; `time<...` replies are counted separately.

## Topology schema

| Field | Type and default | Meaning |
|---|---|---|
| `version` | integer, required `1` | Schema version. |
| `name` | string, required | Fabric identifier; lowercase letter followed by up to 31 lowercase letters, digits or hyphens. Host/network identifiers use the same rule. |
| `hosts` | nonempty mapping | Host name to connection settings. |
| `networks` | nonempty mapping | Network name to fabric definition. |
| `underlay_mtu` | integer, `9000` | Fabric-wide physical IP MTU, 1280–65535. Apply manages and verifies it; VXLAN inherits this value minus encapsulation overhead. |
| `underlay_preferences.preferred_min_speed_mbps` | positive integer, `10000` | Negotiated-speed preference for discovery, not a minimum required to apply. |
| `sunbeam` | optional mapping | Inputs consumed only by `sunbeam-inputs`. |

Host settings:

| Field | Type and default | Meaning |
|---|---|---|
| `underlay_address` | IP string, required | Existing unique VTEP source address. All fabric underlays use one address family. |
| `ssh_address` | IP string, defaults to underlay | Existing SSH administration destination. |
| `ssh_user` | string, `ubuntu` | SSH username; validated by the transport before connection. |
| `roles` | list of strings, optional metadata | Labels for readers; does not install roles or drive lifecycle selection. Sunbeam nodes are listed separately. |

Network settings:

| Field | Type and default | Meaning |
|---|---|---|
| `type` | `vxlan` or `underlay`, required | Underlay records reference existing host addresses and create no interfaces. |
| `members` | unique nonempty host-name list, all hosts | Hosts participating in this network. |
| `vni` | integer, required for VXLAN | Unique fabric VNI, 1–16777215. UDP destination port is 4789. |
| `cidr` | canonical CIDR string, required for VXLAN | Overlay subnet; must not overlap another overlay or contain a configured underlay address. Apply also checks existing local interface subnets. |
| `mtu` | integer, defaults to `underlay_pmtu` minus overhead | Per-network interface MTU; minimum 576 for IPv4 overlay or 1280 for IPv6. Must fit its underlay budget. |
| `underlay_pmtu` | integer, defaults to top-level `underlay_mtu` | Optional per-network budget, 1280–`underlay_mtu`; must accommodate MTU plus 50 bytes for IPv4 underlay or 70 for IPv6. |
| `presentation` | `bridge` (default) or `direct` | Bridge plus VXLAN, or bare VXLAN for product handoff. |
| `addresses` | host-to-IP mapping, default empty | Explicit overlay assignments. Unspecified hosts receive deterministic allocations. |
| `reserved` | list of IP or `first-last` strings, default empty | Excluded inclusive ranges. Explicit assignments cannot use them either. |
| `unnumbered` | host-name list, default empty | Member ports receive no overlay IP. An internal allocation is still computed/reserved for these members. |

Do not reuse network/broadcast addresses for host assignments. Automatic allocation
starts at subnet offset 10 for subnets larger than 16 addresses, otherwise offset 1.
Interface names are `lfv`/`lfb` followed by nine SHA-256 hex digits derived from
`fabric/network`; Linux name limits are respected.

`sunbeam` fields:

| Field | Type/default | Meaning |
|---|---|---|
| `nodes` | nonempty unique host-name list | Cloud members. |
| `hostnames` | mapping covering exactly nodes | Actual discovered Sunbeam hostnames, unique across nodes. |
| `management_network` | string, `management` | Common numbered management VXLAN network. |
| `external_network` | string, `external` | Unnumbered direct VXLAN ports on cloud nodes. |
| `gateway` | host-name string | Separate numbered external-network host. |
| `vip_range` | `first-last` string | Management VIP pool, excluding planned host addresses. |
| `floating_ip_range` | `first-last` string | External floating-IP pool, excluding planned host addresses. |
| `storage_underlay_cidrs` | canonical CIDR list | Native storage networks covering every cloud underlay address, disjoint from overlays. |
| `data_path_mtu` | integer, defaults to `underlay_mtu` | Native Neutron data-path budget, 576–`underlay_mtu`. An explicit smaller value is supported. |
| `physnet` | string, `physnet1` | Neutron physical network name. |

Reserve VIP/FIP pools in the corresponding fabric networks as well as listing
them in `sunbeam`. The renderer checks host collisions but does not itself reserve
pool addresses for later topology edits. See [Sunbeam inputs](sunbeam-inputs.md).

## Exit status and persistent state

The CLI returns 0 for normal completion, 1 when `validate` reports failed checks,
and 2 for argparse errors or caught validation/runtime/OS/YAML errors. Unexpected
uncaught exceptions can also exit nonzero. Discovery, status, PMTU and latency
may return 0 while reporting warnings, drift or failed probes in their output.

| Location | Ownership and purpose |
|---|---|
| `.private/known_hosts` | Local SSH host-key records; first-seen keys accepted, changed keys rejected. |
| `/var/lib/lab-fabric/<fabric>/` | Root-owned installed/pending state and exact recovery-agent source. |
| `/etc/netplan/80-lab-fabric-<fabric>-*.yaml` | Owned virtual-interface Netplan configuration, mode 0600. |
| `/etc/systemd/network/10-netplan-lfv*.network.d/80-lab-fabric.conf` | Owned static flood-destination configuration. |
| `/etc/systemd/network/<active-file>.network.d/80-lab-fabric-<fabric>-mtu.conf` | Owned physical MTU-only `[Link]` override; original configuration is preserved. |
| `/etc/systemd/system/lab-fabric-recover-<fabric>.service` | Boot-time recovery of unconfirmed fabric transactions. |

Access through SSH or sshuttle is managed separately; see [remote access](remote-access.md).
The former top-level `remote_access` field is rejected with a migration message.
Lifecycle operations do not reserve/release Testflinger machines or remove
OpenStack deployments.

## MTU lifecycle

The top-level setting controls all selected underlay NICs. Values above a NIC's
reported maximum are rejected during preflight. The NIC must be physical,
unenslaved, and managed by a dedicated networkd Name/MAC match. Another fabric's
MTU drop-in on the same networkd file is a conflict. Addresses, routes, link
speeds and offloads are not configured. Physical MTU drift blocks updates and
teardown; restore the expected value or resolve ownership before retrying.

Apply retains raw exact-size DF probe evidence as `underlay_probes` per host.
Failed probes trigger rollback; they do not prove a smaller path maximum or
cause an automatic silent fallback. Read-only `pmtu` remains capped by current
source NIC MTUs. With `--host`, only selected sources are checked; an initial
jumbo deployment should apply to all hosts together.

Existing topology files with explicit network MTUs retain those overlay values.
Add `underlay_mtu: 1500` to retain their former physical MTU, or remove their
network MTU overrides to adopt jumbo defaults. Plans remain local and pure;
physical interface identity and its MTU drop-in path are resolved on the host
at preflight. Dry-run does not establish hardware or path support.
