# Developer reference

## Code layout and contracts

| Module | Responsibility |
|---|---|
| `plan.py` | Pure validation, deterministic addresses/names, Netplan/networkd rendering and plan digest. |
| `remote.py` | Quoted SSH transport, host-key storage, inventory and agent delivery. |
| `agent.py` | Standalone standard-library root agent: apply, commit, rollback, status and owned teardown. |
| `underlay.py` | Read-only sysfs/route inventory and negotiated-speed ranking. |
| `probe.py`, `validate.py` | Directed PMTU probes and limited live fabric validation. |
| `benchmark.py`, `latency.py` | Raw performance/RTT evidence, bounded trials and incremental output. |
| `sunbeam.py` | Pure network-only manifest rendering. |
| `lifecycle.py` | Parallel preflight/prepare, exact-size underlay probes, commit and token-scoped failure recovery. |
| `__main__.py` | CLI parsing, dispatch, serialization and exit codes. |

Every maintained function, including nested helpers and remote-program functions,
has a docstring describing parameter types, meanings and result type/meaning.
Units and side effects are included where relevant. Dictionaries remain the
existing JSON/YAML boundary representation; no new runtime modeling dependency
is required. Document observable contracts rather than every temporary local.

A compiled plan has `version`, `name`, `hosts` and `digest`. Each host record has
`underlay_address`, `underlay_mtu`, `underlay_peers`, `files` (absolute path to complete text), `interfaces` (creation
order) and `networks`. VXLAN network records contain `type`, `vni`, `vxlan`,
`interface`, `address` (or None), `cidr`, `mtu` and `peers`. Underlay records contain
only `type` and `address`. The agent resolves an additional `underlay` record
with physical interface, target/original MTU and owned networkd drop-in path. Input fields are in [command reference](command-reference.md).

## Remote execution and recovery

Remote Python programs are source strings sent with `python3 -c`; inputs travel
as JSON on stdin. They run with the remote host's Python and standard library,
not the workstation's package imports. The fabric agent is sent
as a complete standalone module; keep it free of package-relative imports.

The fabric agent saves its exact source before mutation so a rollback requires
neither the workstation nor working SSH. `pending.json` records token, backups,
created/existing links, previous/desired plans, immediate prior physical MTU and
default routes. Original pre-install physical MTU remains in the committed plan
across updates for eventual teardown. Successful
commit writes `state.json` after convergence and removes the pending transaction.
The timer and boot recovery handle unconfirmed changes. Keep ownership checks,
rollback ordering and the separate-SSH commit path intact when refactoring.

Embedded discovery/PMTU/validation scripts return JSON, preserving individual
command statuses and raw output. Benchmark results use gzip plus base64 over SSH
to reduce large counter snapshots; the public dataset remains ordinary JSON.
Do not log private keys, credentials or authentication tokens in these outputs.

## Tests and formatting

Use uv with the checked-in `uv.lock` and Python version. From the repository root:

```sh
uv sync --locked
uv run --locked ruff check lab_fabric tools tests
uv run --locked black --check lab_fabric tools tests
uv run --locked python -m unittest discover -s tests -v
uv run --locked python -m compileall -q lab_fabric tools tests
uv run --locked nexo plan examples/topology.yaml
uv run --locked nexo apply examples/topology.yaml --dry-run
```

Tests cover topology constraints, deterministic allocation, underlay ranking,
SSH-address separation, rollback ownership, FDB updates, runtime drift, manifest rendering and RTT parsing. Documentation tests also inspect
embedded Python and reject missing typed parameter/result descriptions. Diagnostic
imports are tested to reject argument parsing, process launches or remote calls.
These local tests do not replace live network, reboot or cloud acceptance checks.

Python code follows Black formatting and Ruff import/undefined-name checks.
Formatting tools are declared in the uv dev dependency group; the runtime
dependency remains PyYAML. `uv lock --check` detects stale dependency metadata.
Use `uv lock --upgrade-package PACKAGE` for intentional dependency upgrades and
review the lockfile diff. `uv build` produces the wheel and clean source archive.
The optional `reports` extra locks matplotlib for plotting. See
[snap packaging](packaging.md) for delivery builds.
Historical evidence programs in `evidence/` and external checkouts in `sources/`
are excluded from maintained-code cleanup so recorded experiments remain intact.

## Diagnostic tools

All maintained Python tools run through `main()` only when explicitly invoked.
Use the package CLI for portable routine operation.

| Tool | Purpose and prerequisites |
|---|---|
| `report_benchmark.py` | Offline JSON/JSON.gz to CSV; optional matplotlib PNG/PDF plots for UDP. |
| `mesh_soak.py` | Topology-driven 100-packet numbered-overlay mesh; concurrent source hosts. |
| `vip_movement.py` | Topology-driven temporary VIP/GARP experiment; requires iproute2, arping, tcpdump and sudo; removes its active VIP in finally. |
| `offload_experiment.py` | Explicit host/device inspection; `--apply` changes a physical NIC and requires prior operator approval. Records/restores offloads with a local watchdog. |
| `l2_probe.py` | Historical fixed-host Ethernet flooding/isolation check with raw sockets. |
| `capture_loss.py` | Historical fixed-host VXLAN/ICMP capture and packet-loss probe. |
| `loss_protocol_comparison.py` | Historical fixed-host native/direct/bridge iperf UDP comparison. |
| `port_experiment.py` | Historical fixed-host disposable VXLAN-port comparison; optional offload changes affect its virtual test interface. |
| `udp_baseline.py` | Historical fixed-host native UDP echo experiment. |
| `testflinger` | Workstation-specific shell launcher forwarding arguments to the installed snap's CLI. |

Fixed-host scripts embed original addresses, ports and output paths, and some
refer to provider ports that were numbered before Sunbeam handoff. Inspect and
adapt them before reuse; importing them now performs no experiment. They are
not general deployment commands and are not automatically run by `apply`.

## Naming compatibility

The project, primary CLI and snap are named Nexo (`nexo`). The Python module
remains `lab_fabric`, and the source package retains `lab-fabric` as a legacy
console alias. Existing on-host `lab-fabric` state paths, unit names and interface
prefixes are deliberately unchanged so a branding change does not orphan owned
resources or require a fabric migration. The snap exposes `nexo`.
