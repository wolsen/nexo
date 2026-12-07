# Three-node manual Sunbeam with jumbo frames

Deployment and functional acceptance **passed** on 7 December 2026. The first
controlled HA reboot demonstrated service failover and retained data, with
availability interruptions. **Vlacq has not returned after the reboot request.**
The planned second fault is blocked until the three-node baseline is restored.
See [HA results](HA-RESULTS.md) for the measurements and current limitation.

This run used Nexo commit `53d0978cbcf545f31b5c787afdafaa54f68e4073` and
Sunbeam `2024.1/stable`, revision 1169. Sunbeam, charm, and Nexo source code were
not patched. The operational adjustments below were required; this was not an
unattended deployment using entirely default service configuration.

## Machines and reservations

Live inventory verified amd64 and **64 physical cores on each cloud member**.
Beldam is a separate test/access node and is not part of the three-node cloud.

| Host | Role | Physical cores | SSH address | Selected VTEP address / link |
|---|---|---:|---|---|
| Vlacq | Control, compute, storage | 64 | 10.241.5.38 | 10.241.5.38 / eno5, 1 Gbit/s |
| Parakarry | Control, compute, storage | 64 | 10.241.5.30 | 10.241.5.30 / eno5, 1 Gbit/s |
| Rebbi | Control, compute, storage | 64 | 10.241.22.12 | 10.241.56.11 / enp37s0f0, 100 Gbit/s |
| Beldam | Test, access, external gateway | 40 | 10.241.6.12 | 10.241.6.12 / eno1, 1 Gbit/s |

The selected links were usable addressed links. Parakarry's faster ports lacked
carrier; Beldam's faster ports lacked an existing address. No physical addresses
or default routes were changed. This is not an all-10-Gbit/s fabric. Lubbock was
cancelled during slow provisioning and replaced by Vlacq; it was not used.

All reservations imported `lp:billy-olsen` and requested six hours. They remain
allocated for inspection until their automatic expiry:

| Host | Expiry UTC, 8 December | Expiry MST, 7 December |
|---|---|---|
| Rebbi | 01:55:27 | 18:55:27 |
| Beldam | 01:57:38 | 18:57:38 |
| Parakarry | 01:58:25 | 18:58:25 |
| Vlacq | 02:25:39 | 19:25:39 |

[jobs.json](jobs.json) records job IDs. After expiry, these addresses and saved
host keys must not be treated as access to the same reserved systems.

## Disk preparation

The operating-system disk on each member was `/dev/nvme0n1`. Fresh inventory and
pre-join guards excluded that disk, mounted devices, partitions, holders,
active MD/LVM use, and identity changes. Only these spare devices were selected:

| Host | Persistent disk identifier | Capacity |
|---|---|---:|
| Vlacq | `/dev/disk/by-id/wwn-0x600508b1001cfb75d2123c400b210715` | 12 TB |
| Parakarry | `/dev/disk/by-id/wwn-0x600508b1001c4e11a5e6f9afcd101dcb` | 12 TB |
| Rebbi | `/dev/disk/by-id/wwn-0x600062b20c0cc9002f21eb1c2f7f78e8` | 960 GB |

The stock manifest's destructive wipe flag was true for all three. Juju recorded
three successful `add-osd` actions with `wipe: true`; see
[microceph-wipe-actions.json](microceph-wipe-actions.json). This is OSD preparation,
not secure full-media erasure. A future reservation needs fresh disk validation.

## Jumbo-frame and functional results

[topology.yaml](topology.yaml) omits MTU overrides and therefore exercises Nexo's
jumbo defaults. Cloud external ports were handed to Sunbeam unnumbered; Beldam
owns the external gateway address and scoped forwarding/NAT.

| Path | IP MTU | Result |
|---|---:|---|
| Selected physical underlay | 9000 | All 12 directed paths passed, including a post-deployment recheck |
| Nexo IPv4 VXLAN management/external | 8950 | All numbered overlay paths passed before Sunbeam handoff |
| Nested Kubernetes pod network | 8900 | All six directed paths passed; 8901-byte probes rejected |
| Native OVN Geneve tenant network | 8942 | All six guest paths passed, 20 full-size DF packets per direction |

Rebbi's native default-route NIC also needed MTU 9000 because native OVN uses
that path rather than its selected 100-Gbit/s VTEP. The separate
[native-path topology](native-paths.yaml) applied Nexo's guarded MTU ownership to
that NIC. Physical addresses and default routes were retained.

Bootstrap, sequential joins, `sunbeam cluster resize --topology multi`, and
`sunbeam configure` all exited successfully. Before HA, all seven infrastructure
applications and all 25 OpenStack applications were active; all 91 pods were
ready. MySQL, RabbitMQ, and OVN replicas were distributed across the three nodes.
Ceph had three OSDs up/in, all seven pools at size 3/minimum 2, and all 385 placement
groups active+clean.

[functional-test-results.json](functional-test-results.json) records:

- One ACTIVE VM on each selected hypervisor, with matching guest identity.
- Floating-IP SSH, completed cloud-init, and Internet HTTPS on all three VMs.
- Six successful 8942-byte guest packet paths.
- A guarded write to a new 1 GiB test volume on Vlacq's VM, followed by matching
  readback after detaching and attaching it to Rebbi's VM.

The acceptance programs use the project's **uv** workflow. On Beldam, the
OpenStack client was installed with uv, and scripts run with:

```bash
source ~/nexojumbo/admin-openrc
/snap/bin/astral-uv.uv run --no-project --python /usr/bin/python3 \
  ~/nexojumbo/exercise-test-instances.py
```

That script creates a new owned test volume; it is not a general rerun/resume
command for an existing partially completed fixture. The saved state files and
resource IDs must be checked before repeating mutations.

## Operational adjustments and findings

### Cilium startup and pod routes

Rebbi initially failed with `unable to determine direct routing device`. A
Rebbi-only temporary CiliumNodeConfig selected the management bridge, allowing
Kubernetes readiness. After Sunbeam installed its own per-node configuration,
the temporary object was removed. Final pre-HA configuration contains only the
three stock Sunbeam objects.

Some early system pods retained routes for the pre-selection MTU. Normal workload
restarts refreshed the measured stale pods after Cilium selected the management
bridge. No custom Cilium MTU or product source patch was used.

### Source-policy routing and the selected jumbo NIC

Rebbi's existing source policies sent native Ceph replies to local pods through a
physical default gateway. Three narrowly scoped reply rules restored the failed
path. A first oneshot implementation was subsequently removed by host network
reconciliation; it was replaced with networkd-owned rules.

The same reconciliation reordered equal-priority policies so traffic from the
selected VTEP address used table 2 and **enp37s0f1 at MTU 1500**, rather than table 1
and the selected **enp37s0f0 at MTU 9000**. Packet headers confirmed this egress.
Pod ICMP still passed, but TLS handshakes from Rebbi's ingress pod to remote
Kubernetes APIs timed out. One peer-specific rule restored TLS immediately;
after all peer rules were installed, all 36 TLS probes passed.

This exposes a Nexo gap: generated VXLAN devices are not bound to the selected
physical interface, so later policy changes can move their traffic to another
NIC. Nexo source was not changed in this run.

[80-nexojumbo-policy.conf](80-nexojumbo-policy.conf) installs six rules on Rebbi's
**virtual** management bridge at:

```text
/etc/systemd/network/10-netplan-lfb2f4069903.network.d/80-nexojumbo-policy.conf
```

Three match source `10.241.56.11/32` and the three peer host addresses, selecting
existing table 1. Three match that source and the actual pod CIDRs, selecting
the existing main table. Physical addresses, route tables, and default routes
are unchanged. The rules survived another virtual-bridge reconciliation.
**Reboot persistence is not yet verified**, because the second fault is blocked.
Removal requires deleting this owned drop-in, reloading/reconfiguring the virtual
bridge, and verifying that the six owned rules are absent.

### Unequal disk capacities and CRUSH placement

With all three OSDs up/in, 42 placement groups mapped to only the two large OSDs.
The roughly 12:1 capacity imbalance exposed CRUSH's finite placement-attempt
limit. Offline simulation of the actual `microceph_auto_host` rule produced
130,821 undersized mappings in 1,048,576 trials at the default 50 attempts.
Changing only `choose_total_tries` to 500 produced three replicas in every trial.

The live map was compared with its backup before applying the candidate.
Weights, failure domains, pool size 3, and minimum size 2 were retained. Ceph then
reached HEALTH_OK with all 385 placement groups active+clean. See the
[before](crush-before-rule2-test.txt), [candidate](crush-tries500-rule2-test.txt),
and [guarded application](apply-crush-placement-limit.sh) evidence. The offline
method follows [Ceph's placement troubleshooting guidance](https://docs.ceph.com/en/squid/rados/troubleshooting/troubleshooting-pg/#crush-gives-up-too-soon).

This is an explicit Ceph configuration adjustment. Original binary and text maps
are retained for comparison; an old full map must not be blindly restored after
later topology changes.

### Transient initialization errors

Hypervisor installation initially reported an unconfigured file-transfer TLS
certificate. Stock automatic retries and relation configuration recovered every
enabled service. Ingress hooks recovered automatically after the routing fix;
the targeted retry check found no remaining failed hooks. One catalog query
encountered a connection reset after configure; all six repeated API queries
subsequently passed. No independent cause is claimed for that single reset.

## Access while reservations remain active

```bash
ssh ubuntu@10.241.6.12
source ~/nexojumbo/admin-openrc
~/.local/bin/openstack server list
```

From a workstation, optional browser/GUI access can use sshuttle:

```bash
uvx sshuttle -r ubuntu@10.241.6.12 10.233.110.0/24 10.233.116.0/24
```

There is no WireGuard configuration. Protected credentials and the guest key stay
under `~/nexojumbo/` on Beldam and `.private/manual-jumbo-ha/` locally. Guest IPs:
Vlacq `10.233.116.182` (currently unreachable), Rebbi `10.233.116.133`, and
Parakarry `10.233.116.153`. The owned persistence-test volume remains attached
to Parakarry's VM for inspection and potential continuation.

Collected text and shell artifacts have trailing whitespace normalized for Git; substantive output is unchanged.
