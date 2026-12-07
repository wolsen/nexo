# Configurable jumbo-default lifecycle validation

Validated on December 6, 2026 (America/Phoenix), using fresh Ubuntu Noble
reservations of Ziptoad (TOR3-DH1/I6) and Belome (TOR3-DH1/H6).

The topology deliberately omits both top-level and per-network MTU settings.
Nexo selects a **9000-byte physical underlay** and **8950-byte IPv4 VXLAN
interfaces**. A single top-level `underlay_mtu: 1500` changes those defaults to
1500 and 1450. The test uses one numbered bridged network and one numbered
direct VXLAN network, plus a native underlay reference.

## Results

| Check | Result |
| --- | --- |
| Unit, documentation and import-safety suite | 49 tests passed; Ruff and formatting checks passed. |
| Physical preflight | Selected dedicated networkd configuration and verified NIC limits and peer routes. |
| Injected verification failure | Both real hosts reached 9000 while pending. Missing probe evidence was then injected in the coordinator; both rolled back to 1500 and removed newly created virtual interfaces. |
| Normal CLI apply | Both committed, after three successful 9000-byte DF underlay requests per direction. |
| Overlay validation | 8950-byte packets passed on both networks in both directions; 8951-byte boundary probes were rejected locally as expected. |
| Idempotent reapply | Both reported unchanged, with successful fresh underlay probes. |
| Reboot persistence | Ziptoad returned with a new boot ID; physical MTU 9000, virtual MTU 8950 and forwarding persisted without reapply. |
| Independent watchdog | Belome was intentionally prepared at 1500 without commit. Its 120-second host-local timer restored the previous committed 9000/8950 state with no drift. |
| Configurable standard MTU | CLI apply with `underlay_mtu: 1500` and 1450-byte overlay validation passed. |
| Return to jumbo | CLI apply restored 9000/8950 and overlay validation passed again. |
| Destroy | Both original physical MTUs restored to 1500; fabric state removed. |
| Preservation | Physical addresses, NIC properties, routes, policy rules and original Netplan file hashes match the initial inventory. |
| Read-only PMTU after destroy | Correctly reported source-interface ceiling 1500; did not enable jumbo frames. |
| Final strict snap | Local artifact installation, help, jumbo plan defaults and matching apply dry-run passed. |

A capture after reboot shows 8950-byte inner IPv4 packets inside complete
9000-byte VXLAN UDP packets, with fragment offset zero and no More Fragments
flag. This checks the actual encapsulation budget as well as endpoint settings.

## Finding resolved during validation

The first attempt triggered the existing default-route guard while Belome's
physical NIC was reconfigured. Both hosts rolled back successfully. Networkd's
journal shows carrier loss and recovery during the MTU change. The updated
agent waits for up to 20 samples at half-second intervals for the exact original
default routes to return, retaining all differing samples. The successful normal
apply recorded nine empty-default-route samples on Belome before recovery.
Persistent route differences still cause failure and rollback; the guard does
not ignore changed gateways, interfaces, metrics or flags.

The MTU change therefore causes a short interruption on this NIC. An unchanged
reapply does not reconfigure the interface. Workloads already using the fabric
need their own MTU/lifecycle handling; this test did not deploy Sunbeam or validate
existing Cilium/OVN workload adaptation.

## Scope

The remote lifecycle test ran the uv source CLI. The final snap contains the
same runtime source bytes, but its confined remote SSH lifecycle was not rerun;
its installed smoke checks were local planning operations. No Snap Store release
was made. IPv6 overhead and probe headers were covered by unit tests, not by a
live IPv6 cross-rack test. This is not throughput, HA or full Sunbeam acceptance.

The watchdog test calls the standalone agent with 120 seconds intentionally.
Normal coordinated CLI apply uses a peer-count-scaled window of at least 300
seconds so all hosts can prepare, probe and commit before their timers expire.

## Evidence

- [Default topology](topology.yaml), [standard-frame override](standard-topology.yaml), [compiled plan](plan.json).
- [Pending injected-failure state](injected-failure-pending.json), [failure](injected-failure-error.txt), [restored state](injected-failure-restored.json).
- [Normal apply and underlay probes](apply.json), [overlay validation](validation.json), [idempotent reapply](idempotent.json).
- [Post-reboot status](after-reboot-status.json), [validation](after-reboot-validation.json), [VXLAN capture](after-reboot-vxlan-capture.txt).
- [Watchdog arm record](belome-watchdog-armed.json), [pending status](belome-watchdog-pending-status.json), [restored status](belome-watchdog-restored-status.json).
- [Standard-MTU apply](lower-apply.json), [validation](lower-validation.json), [jumbo reapply](raise-apply.json), [validation](raise-validation.json).
- [Destroy](destroy.json), [restoration comparison](final-restoration-check.json), [read-only PMTU](readonly-pmtu-after-destroy.json).
- [Networkd transitions](belome-networkd-mtu-transitions.txt), [snap smoke checks](snap-smoke.json), [reservation cancellation](release.json).
