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
lifecycle tests have passed; reboot recovery remains untested. It writes only owned virtual-device configuration, arms a 120-second
host-local rollback, then confirms a fresh SSH connection before committing.
It deliberately refuses topology interface-set migrations and drift overwrites.
Teardown refuses interfaces still attached to product bridges.

Initial tests cover planning constraints and rollback file ownership. Netplan
syntax generation passes locally. See [lab results](docs/lab-results.md) for the limited forwarding and restart
evidence. Sunbeam deployment, WireGuard and performance are not yet validated. `validate` currently covers numbered-network unicast, MTU boundary and drift only.
`benchmark` is not implemented yet. `pmtu` records directed underlay probes.

Deterministic automatic allocation sorts network membership. Pin explicit
addresses before changing membership to preserve existing host addresses.
Reserved ranges are excluded from automatic and explicit host assignments;
assign a gateway explicitly rather than putting its address in a reserved range.

`tools/testflinger` is a local launcher workaround for this workstation's
snap-confine failure. Its paths are environment-specific; normal installations
should use the standard `testflinger` command. Reservations use `lp:billy-olsen`.
