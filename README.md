# Nexo

Connect existing lab machines with a virtual network fabric.

Target: Sunbeam `2024.1/stable` on Ubuntu 24.04 amd64.
This repository is an in-progress implementation, not an accepted lab result.

Start with the [usage report](docs/usage.md) and [command reference](docs/command-reference.md).
For maintenance, see the [developer reference](docs/development.md).

Read [source findings](docs/investigation.md), [provisional design](docs/design.md),
and [decisions](docs/adr/). Original requirements are in [OBJECTIVE.md](OBJECTIVE.md).
Published versions and lab reservation IDs are recorded under `evidence/`.

Use uv for source development and the [snap package](docs/packaging.md) for
delivery. The project pins Python 3.12 for development and supports Python 3.10+
at runtime. Managed Ubuntu hosts need SSH, Netplan/networkd and iproute2.
From this directory:

```sh
uv sync --locked
uv run --locked nexo plan examples/topology.yaml
uv run --locked nexo apply examples/topology.yaml --dry-run
uv run --locked python -m unittest discover -s tests -v
```

The example uses documentation addresses. Replace them and inspect the plan
before applying. The fabric defaults to `underlay_mtu: 9000`, giving VXLAN MTU
8950 over IPv4 or 8930 over IPv6. Set `underlay_mtu: 1500` for standard-frame
networks; individual networks can still choose smaller MTUs. Apply configures
the selected physical NIC MTU and verifies directed peer paths before commit. `discover`, `apply`, `status` and `destroy` take a topology path.
The apply agent is experimental. Timed rollback and two-host Netplan/networkd
lifecycle tests, a committed-configuration reboot and reboot during an
unconfirmed transaction have passed. It writes owned virtual-device configuration and a dedicated networkd MTU
drop-in for each selected physical NIC. Host-local rollback remains armed during
peer verification; fresh SSH connections check convergence before commit.
Failure before commit restores previous settings, and destroy restores the
pre-install physical MTU. No physical addresses, routes or bridge membership
are configured by Nexo.
It deliberately refuses topology interface-set migrations, VNI/underlay changes
and drift overwrites. Runtime checks include VTEP identity, tunnel/bridge MTUs,
address prefix and required replication peers.
Teardown refuses interfaces still attached to product bridges.

Initial tests cover planning constraints and rollback file ownership. Netplan
syntax generation passes locally. See [lab results](docs/lab-results.md) for the limited forwarding and restart
evidence. A [three-node manual deployment and functional smoke test](evidence/manual-64core/README.md) passed on amd64 hosts with 64–128 physical cores, using documented operational workarounds and unmodified Sunbeam code. Follow-up [controlled HA tests](evidence/manual-64core/HA-RESULTS.md) found API interruptions and manual recovery requirements; full-stack HA acceptance remains incomplete.
A [jumbo-frame rerun](evidence/manual-jumbo-ha/README.md) passed deployment and functional checks on three amd64 hosts with 64 physical cores each. It exposed policy-routing and unequal-disk CRUSH placement issues requiring documented configuration adjustments. The [first jumbo HA fault](evidence/manual-jumbo-ha/HA-RESULTS.md) demonstrated service failover with interruptions, but the rebooted host did not return during observation; the second fault remains blocked.
[Preliminary performance results](docs/performance.md) include matched-host UDP
trials and repeated TCP measurements on the faster path. Complete CPU, latency
and nested-encapsulation characterization remains pending.
Log into the test node for CLI tests. For workstation browser/API access, run
sshuttle separately through that node for the selected lab subnets.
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
uv run --locked nexo benchmark examples/reserved-three.yaml \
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
