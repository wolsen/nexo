# HA results: jumbo-frame manual Sunbeam

**Partial result: service failover and data retention were demonstrated, with
interruptions. Host recovery failed to complete during observation.** Vlacq was
still unreachable at **23:29 UTC on 7 December 2026**. The second planned reboot
was not performed because only two healthy members remained.

The deployment and pre-fault functional acceptance passed. See the
[run report](README.md) for hardware, disk wipes, jumbo MTUs, operational
workarounds, access details, and reservation expiry.

## Fault and baseline

The target was selected from live state, not assumed from bootstrap order.
Vlacq simultaneously held:

- The public ingress VIP, `10.233.110.105`.
- MySQL primary `mysql-0`.
- The single Juju controller and a control/compute/storage role.

Before the fault, all 91 pods were ready, all 7 infrastructure and 25 OpenStack
applications were active, all three OSDs were up/in, and Ceph was HEALTH_OK with
385 active+clean placement groups. Every pool had size 3/minimum size 2. Three
healthy monitor rounds preceded the reboot request.

A systemd timer accepted a graceful reboot request at
**23:08:09 UTC / 16:08:09 MST**, with a ten-second delay. This tests a controlled
single-node reboot, not abrupt power loss, a network partition, fencing, or
automatic VM evacuation. No second fault overlapped it.

The owned 1 GiB persistence-test volume was attached to Parakarry's surviving VM.
Each volume probe validated its serial, exact size, and absence of mounts or
partitions before a 4 KiB write, fsync, and readback at offset 2 MiB. The original
pre-HA marker at offset 1 MiB was retained.

## Availability window

The independent Beldam monitor collected **65 rounds from 23:07:41 to 23:19:35
UTC**. Rounds target ten-second spacing but take longer when probes time out.
Counts describe sampled checks, not a continuous uptime percentage.

| Check | Successful rounds | Observation |
|---|---:|---|
| Authenticated catalog, exactly nine services | 50/65 | Intermittent failures; first at 23:09:06, last at 23:13:14 |
| Keystone HTTP response, status 200 required | 59/65 | Six failures between 23:09:16 and 23:11:12 |
| Surviving-volume write/fsync/readback | 64/65 | One probe exceeded its 15-second limit at 23:08:31 |
| Rebbi VM SSH | 65/65 | Reachable throughout the sampled window |
| Parakarry VM SSH | 65/65 | Reachable throughout the sampled window |
| Vlacq VM SSH | 5/65 | Unreachable from 23:08:31 through the end |
| Vlacq physical-address ping | 9/65 | Unreachable from 23:09:16 through the end |

The volume timeout establishes an availability interruption; it does not by
itself distinguish storage latency from another delay inside that bounded SSH
probe. Later successful probes and the final marker checks establish retained
data, not uninterrupted I/O.

[Raw monitor records](ha-vip-monitor.jsonl) and the
[machine-readable summary](ha-vip-summary.json) retain the outcomes.

## Failover and provisioning

- Beldam's neighbor entry for the public VIP changed from Vlacq's bridge MAC to
  Parakarry's by the **23:09:06** sample.
- Both surviving MySQL error logs recorded election of `mysql-2` on **Rebbi at
  23:09:54 UTC**. The Kubernetes primary endpoint was stale or empty while the
  original controller host was absent; it is not used to infer election timing.
  See [structured election observations](ha-vip-mysql-election.json).
- Ceph retained a **two-monitor quorum and two up OSDs** after losing Vlacq. Its
  HEALTH_WARN state reflects degraded replication; the surviving pool minimum
  remained two.
- The first new-volume request, submitted at **23:09:21** after two failed host
  probes, returned **HTTP 500**. The ambiguous request was not repeated.
- A distinct, explicitly named post-failover request required three healthy
  authenticated catalog probes first. It created volume
  `1f643afa-bd3a-41fc-ad0a-5399a28f5f6d`, which became available while Vlacq was
  still unreachable. This demonstrates recovered provisioning, not availability
  of the original failed request. See
  [post-failover creation](ha-vip-after-failover-volume-create.json).

At **23:22:45 UTC**, read-only verification on Parakarry's VM confirmed both the
original 64 KiB marker and the last successful HA marker matched their expected
SHA-256 hashes. The volume remains attached. See
[retained-volume verification](ha-vip-retained-volume.json).

## Unresolved host recovery

Vlacq did not return on its physical IPv4 address, Nexo management address, or
previously observed IPv6 link-local addresses. Parakarry, on the same physical
subnet, could not resolve its neighbor entry. Testflinger still reported the
machine in `reserve`, and no serial output was available for that reservation.

A console/BMC check is required to distinguish a boot failure from a host-network
problem. No cause is established, and this report does **not** attribute the
failure to jumbo frames. There is no post-reboot boot ID, MTU verification, or
successful automatic VM restart for Vlacq.

The planned second fault would have targeted the new MySQL primary on Rebbi and
checked the persistent routing rules after reboot. It remains **not run**. Taking
another member down before recovery would remove the current two-member quorum.
Rebbi's routing rules survived networkd reconciliation, but reboot persistence
remains unverified in this run.

The surviving cloud still returned all nine catalog services and exposed the
three server records in the final API snapshot. API `ACTIVE` state must not be
mistaken for guest reachability: Vlacq's VM remained unreachable in direct probes.
Ceph remained degraded with two OSDs. No claim of restored three-node health is
made. Reservations were left allocated for inspection; earliest expiry is
**01:55 UTC on 8 December / 18:55 MST on 7 December**.

## Evidence and collection limits

The 12-minute availability monitor exited successfully. A separate count-based
quorum observer continued longer, and the coordinator's wait for it timed out;
the completed monitor evidence was retrieved separately. This collection issue
did not truncate the 65 availability samples. See
[orchestration note](ha-vip-orchestration.json) and
[quorum observations](ha-vip-cluster-watch.jsonl).

Raw deployment logs, controller credentials, join tokens, and private keys remain
private. Public evidence includes the baseline, timestamps, statuses, packet
checks, resource identifiers, and test-data hashes. The read-only final snapshots
are named `ha-survivors-*`, reflecting the degraded state rather than implying a
successful full recovery.
