# Sunbeam virtual lab fabric

Target: Sunbeam `2024.1/stable` on Ubuntu 24.04 amd64.
This repository is an in-progress implementation, not an accepted lab result.

Read [source findings](docs/investigation.md), [provisional design](docs/design.md),
and [decisions](docs/adr/). Original requirements are in [OBJECTIVE.md](OBJECTIVE.md).
Published versions and lab reservation IDs are recorded under `evidence/`.

Requires Python 3.10+, PyYAML, SSH and Ubuntu hosts with Netplan/networkd/iproute2.
From this directory:

```sh
python3 -m lab_fabric plan examples/topology.yaml
python3 -m lab_fabric apply examples/topology.yaml --dry-run
python3 -m unittest discover -s tests -v
```

The example uses documentation addresses and illustrative PMTU values. Do not
apply it to real hosts. Replace addresses, measure all-pairs PMTU, and inspect the
plan first. `discover`, `apply`, `status` and `destroy` take a topology path.
The apply agent is experimental. Timed rollback and two-host Netplan/networkd
lifecycle tests, a committed-configuration reboot and reboot during an
unconfirmed transaction have passed. It writes only owned virtual-device configuration, arms a 120-second
host-local rollback, then confirms a fresh SSH connection before committing.
It deliberately refuses topology interface-set migrations, VNI/underlay changes
and drift overwrites. Runtime checks include VTEP identity, tunnel/bridge MTUs,
address prefix and required replication peers.
Teardown refuses interfaces still attached to product bridges.

Initial tests cover planning constraints and rollback file ownership. Netplan
syntax generation passes locally. See [lab results](docs/lab-results.md) for the limited forwarding and restart
evidence. Sunbeam bootstrap is in progress; HA cloud acceptance remains pending.
[Preliminary performance results](docs/performance.md) include matched-host UDP
trials and repeated TCP measurements on the faster path. Complete CPU, latency
and nested-encapsulation characterization remains pending.
WireGuard is optional and requires `remote_access.enabled: true` plus explicit
WireGuard commands. Logging into the test node is sufficient for CLI tests.
See [remote access](docs/remote-access.md) for browser-access options and its
current validation limits. `validate` currently covers numbered-network unicast, MTU boundary and drift only.
`benchmark` runs sequential iperf trials and records raw host CPU/network counters;
its initial smoke test reproduced native loss and is not an overhead comparison.
`pmtu` records directed underlay probes.

Deterministic automatic allocation sorts network membership. Pin explicit
addresses before changing membership to preserve existing host addresses.
Reserved ranges are excluded from automatic and explicit host assignments;
assign a gateway explicitly rather than putting its address in a reserved range.

`tools/testflinger` is a local launcher workaround for this workstation's
snap-confine failure. Its paths are environment-specific; normal installations
should use the standard `testflinger` command. Reservations use `lp:billy-olsen`.

A low-rate diagnostic comparison (requires iperf3 on both hosts):

```sh
python3 -m lab_fabric benchmark examples/reserved-three.yaml \
  --source gadomski --target blades --networks underlay management external \
  --protocol udp --rates 1000000 --sizes 1200 --streams 1 \
  --duration 10 --repeats 3 --output evidence/diagnostic.json
```

Rates are bits/second **per stream**. TCP ignores offered rate and uses `sizes`
as write-buffer lengths. Trials run sequentially; `--reverse` reverses traffic.
Host-wide counters include background activity. Optional `--perf` records
host-wide cycles and instructions; it requires working `sudo perf` on both hosts.
The command does not yet collect task-level cycles attribution, per-queue
profiles, tail latency, or controlled offload
comparisons. A completed iperf trial can still have packet loss. Partial results
are saved after every trial.

Generate the candidate network-only Sunbeam manifest with `sunbeam-inputs`; see
[Sunbeam inputs](docs/sunbeam-inputs.md) for validation and deployment limits.
`apply`, `status` and `destroy` accept repeated `--host NAME` selectors for
explicit per-host lifecycle operations. Unselected hosts are never deleted
automatically when removed from a topology.

Discovery prefers existing active physical links negotiated at 10 Gbit/s or
faster. See [underlay selection](docs/underlay-selection.md) for speed ranking,
route checks, slower fallbacks and keeping SSH on a separate address.
