# HA follow-up — 6 December 2026

**Single-node fault tolerance was demonstrated, but this was not a clean HA pass.** Two controlled host reboots exercised the public VIP owner and then the MySQL-primary/Juju-controller host. Ceph and workloads on surviving compute nodes remained available. The API suffered interruptions, Juju management disappeared with its single controller, and one VM required manual recovery after its host returned.

This follow-up uses the same unmodified Sunbeam 2024.1/stable deployment described in the [deployment report](README.md). It tests graceful scheduled reboots, not abrupt power loss, network partitions, simultaneous failures, or an availability SLA.

## Results at a glance

Each column below uses 64 recorded monitoring rounds after the successful baseline gate. The first test's initial volume-attachment preparation samples are excluded. HTTP success requires status 200, not merely curl exit 0. API success requires an authenticated nine-service catalog response.

| Probe | Reboot Rebbi, public VIP owner | Reboot Jasperoid, MySQL primary/controller |
|---|---:|---:|
| Authenticated API success | 61/64 | 42/64 |
| Public Keystone version endpoint HTTP 200 | 62/64 | 57/64 |
| Synced volume write and readback on Oogtar VM | 64/64 | 64/64 |
| SSH to each surviving original VM | 64/64 each | 64/64 each |
| Target host unreachable samples | 19 | 15 |
| Automatic target-VM recovery | Observed on Rebbi | Failed on Jasperoid; manual recovery required |

The longest complete volume probe, including SSH and fsync, was 13.01 seconds in the first test and 7.71 seconds in the second. Passing probes therefore do not imply unchanged latency. The tests used a newly created, otherwise unused 1 GiB test volume; no production volume or OS disk was written.

Machine-readable counts and failed sample timestamps are in [ha-summary.json](ha-summary.json). Raw per-probe results are in [ha-monitor.jsonl](ha-monitor.jsonl) and [ha-primary-monitor.jsonl](ha-primary-monitor.jsonl). Sampling normally starts every ten seconds, but a slow probe extends the round; API probes have a 25-second timeout. These are finite observations, not continuous packet capture or precise outage-boundary measurements.

## Test 1: public VIP owner reboot

Rebbi's reboot was scheduled for **21:04:39 UTC**. Before the test, the public API VIP `10.233.100.103` resolved to Rebbi's management-bridge MAC `e2:90:e8:85:cd:95`.

During the outage:

- The VIP moved to Jasperoid's MAC `82:b8:15:17:c5:81` and API access resumed.
- Ceph retained monitor quorum on Jasperoid and Oogtar with two OSDs up. Placement groups remained active but undersized/degraded, as expected with one of three replicas unavailable.
- Both surviving original VMs remained reachable, and every monitored durable volume write/readback succeeded.
- One authenticated API request timed out during failover. Failback to Rebbi produced additional API/HTTP failures; total counts are shown above.
- A new VM creation request was accepted on Oogtar while Rebbi was unreachable. It became ACTIVE only after Rebbi returned, so this does **not** prove uninterrupted provisioning during the outage. See [ha-outage-server.json](ha-outage-server.json).

Rebbi returned with a different boot ID. Its VM recovered without a manual start. Ceph returned to HEALTH_OK, RabbitMQ reported three running members with no partitions, and MySQL reported three online members.

The reservation-scoped native-Ceph-to-pod routing workaround did not survive reboot. It was restored at **21:10:07–21:10:11 UTC** using the same narrow rules from the initial deployment. This is manual host-side recovery, and is a reproducibility limitation. No physical interface, physical route, default route, or Sunbeam code was changed.

Evidence: [reboot event](ha-reboot-event.json), [cluster timeline](ha-cluster-watch.jsonl), [routing restoration](rebbi-ha-restore-pod-routing-result.json), [RabbitMQ membership](ha-rabbitmq_cluster.json), [MySQL membership](ha-mysql-cluster-status.json).

## Test 2: MySQL primary and single Juju controller reboot

Jasperoid's reboot was scheduled for **21:18:34 UTC**. It hosted MySQL primary `mysql-0`, the only Juju controller pod, and one of the three original VMs. Observations came from Ziptoad and Oogtar so they did not depend on the failed host.

### Database and API failover

Authenticated API probes failed from the round starting **21:19:40 UTC** through the round starting **21:22:10 UTC**; the next round, at approximately **21:22:20 UTC**, succeeded while Jasperoid was still unreachable. This gives an approximately **2 minute 40 second sampled initial failure window**, with additional intermittent API errors during node and service rejoin.

MySQL logs reported intermittent loss of contact between the remaining members and blocked updates. At **21:22:15 UTC**, Group Replication recorded that `mysql-0` had left and elected **`mysql-2` on Rebbi** as the new primary. A later DNS/TCP probe between the surviving database pods succeeded. The evidence establishes delayed election and API interruption; it does not fully establish why membership convergence took that long.

After Jasperoid returned, MySQL reported all three members online, with `mysql-2` still primary. Several MySQL router charms temporarily disabled or failed to bootstrap their routers because `mysql-primary.openstack.svc.cluster.local` was unreachable during recovery. Later inspection showed that service selecting the elected primary. No forced database membership changes, password resets, or database restarts were used.

A planned new-volume creation during this outage was **not executed**: its precondition check found Jasperoid already responding and aborted before creating a resource. Existing-volume I/O did run continuously and passed.

Evidence: [election log](ha-primary-mysql-election-later.log), [survivor connectivity](ha-primary-survivor-connectivity.json), [post-return MySQL membership](ha-primary-after-mysql-cluster-status.json), [primary service/labels](ha-primary-mysql-service-recovery.json), [skipped creation check](ha-primary-volume-create-skipped.json).

### Juju management is not HA

The same Juju status query succeeded before the reboot, timed out during the outage and early recovery, and succeeded again at **21:26:21 UTC**. Cloud workload and storage availability continued independently, but management availability did not.

A Cinder update-status hook also recorded a controller connection reset. It cleared during normal recovery. A subsequent attempted `juju resolved` returned “not in an error state,” so no manual hook retry was applied. This should not be represented as a recovery fix.

Evidence: [baseline query](ha-primary-before-juju-access.json), [outage query](ha-primary-during-juju-access.json), [early recovery query](ha-primary-recovering-juju-access.json), [successful recovery query](ha-primary-after-juju-access.json), [no-op hook retry result](ha-cinder-hook-retry.txt).

### Jasperoid VM did not recover automatically

The two surviving original VMs remained accessible throughout. Jasperoid's own VM stayed powered off and entered Nova `ERROR`. At **21:27:30 UTC**, Nova logged a failed automatic resume caused by a refused connection to `nova-mysql-router-service`.

The ordinary start attempt was not executed because the VM was in ERROR rather than SHUTOFF. Once API service recovered, an explicit **Nova hard reboot at 21:33:27 UTC** restored this owned test VM. This is manual recovery, not automatic evacuation or automatic compute HA.

Evidence: [resume failure](ha-vm-recovery-failure.txt), [powered-off hypervisor state](ha-primary-libvirt-vms.txt), [Nova state before intervention](ha-primary-vm-before-manual-restart.json), [manual recovery operation](ha-primary-vm-manual-restart.json).

## Recovery and retained resources

At **21:34:52 UTC**, all three original VMs passed SSH and instance-identity checks. Both the original pre-HA marker and the final HA marker matched their expected SHA-256 hashes. The test volume was detached and returned to `available`. See [ha-final-guest-results.json](ha-final-guest-results.json).

Subsequent authenticated checks passed all six API queries: service catalog, compute services, hypervisors, volume services, images, and networks. Ceph returned to HEALTH_OK with all three OSDs up, all three Kubernetes nodes returned Ready, and all 84 pod namespaces had the expected route MTU. See [API health](ha-final-api-health.json), [Ceph](ha-final-ceph-status.json), [nodes](ha-final-kubernetes-nodes.json), and [pod MTUs](ha-after-primary-cni-mtu.json). At the final check (21:38 UTC), all **7 machine-model and 25 OpenStack-model applications were active**. Snapshots: [machine model](ha-final-openstack-machines.json), [OpenStack model](ha-final-openstack.json). All 91 pods were ready or completed and all compute services were up.

The original three VMs, the detached test volume, and the additional Oogtar VM created during the first test remain in the reserved cloud for inspection. Testflinger reservations still expire today, starting with Ziptoad at **21:50 UTC / 14:50 MST**. Access details are in the [deployment report](README.md).

## What this establishes

- Storage and existing workloads on surviving compute hosts tolerated each single-node reboot in these samples.
- Public VIP failover and MySQL primary election occurred, with observable interruptions.
- The single Juju controller is a management availability gap.
- Recovery is not fully automatic: Rebbi needed its temporary routing rules restored, and Jasperoid's VM needed a manual hard reboot after a database-router-related resume failure.
- A reliable HA claim needs further work on controller redundancy, database/router recovery timing, persistent routing configuration, and VM recovery policy, followed by abrupt-failure and repeated lifecycle tests.

No Sunbeam product code was patched to obtain these results. No simultaneous two-node outage, automatic evacuation, live migration, network partition, gateway-role-specific failure, workstation access, or sudden power-loss test was performed.

## Probe reproduction

[ha-monitor.py](ha-monitor.py) and [ha-primary-monitor.py](ha-primary-monitor.py) run on the test node using uv and its protected admin openrc. They require the saved fixture state, guest key, and the owned 1 GiB volume attached to the Oogtar VM. They validate disk serial, exact size, absence of partitions and mountpoints before writing a 4 KiB marker at offset 2 MiB. They never wipe a disk.

```bash
source ~/nexo64/admin-openrc
uv run --no-project --python /usr/bin/python3 ~/nexo64/ha-monitor.py
# Use ha-primary-monitor.py for the Jasperoid observation pass.
```

Each script refuses to overwrite an existing timeline. Start it and verify a healthy baseline before introducing a fault. The scripts only monitor; host reboots were separate, explicitly recorded operations. After monitoring ends, [ha-verify-recovery.py](ha-verify-recovery.py) checks guest identities and both retained volume markers, then detaches the owned volume. Do not run the final verifier while a monitor is still writing.
