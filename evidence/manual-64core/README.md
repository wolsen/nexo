# Three-node manual Sunbeam test — 6 December 2026

**Passed the three-node deployment and functional smoke test, with three documented operational workarounds.** Stock Sunbeam `2024.1/stable` snap revision 1169 (`2024.1-d392d37a`) bootstrapped, joined both additional nodes, resized to `multi`, and configured successfully on Ubuntu 24.04. No Sunbeam source, deployed snap, or charm code was patched. This was not an unattended deployment and does not establish full-stack HA acceptance.

The user explicitly approved forced MicroCeph disk preparation after the initial disk-admission failure. The selected spare disks on Jasperoid and Oogtar were admitted using the stock wipe flag; Rebbi's pristine spare was admitted without it. OS disks and Jasperoid's alternative spare were excluded. This was OSD preparation, not verified secure erasure.

A subsequent [HA follow-up](HA-RESULTS.md) tested two controlled node reboots. Surviving workloads and storage remained available, but API interruptions, loss of Juju management, and manual recovery requirements prevent a clean full-stack HA claim.

## Machines and traffic placement

| Machine | Role | Physical cores / threads | SSH address | Fabric VTEP | Existing link speed |
|---|---|---:|---|---|---:|
| Jasperoid | control, compute, storage | 128 / 256 | 10.241.4.44 | 10.241.4.44 | 1 Gbit/s |
| Rebbi | control, compute, storage | 64 / 128 | 10.241.22.12 | 10.241.56.11 | 100 Gbit/s |
| Oogtar | control, compute, storage | 128 / 256 | 10.241.4.30 | 10.241.4.30 | 1 Gbit/s |
| Ziptoad | separate test/access node | 16 / 32 | 10.241.6.26 | 10.241.6.26 | 20 Gbit/s |

All three cloud nodes are amd64 and meet the minimum of 64 **physical** cores. Ziptoad is not a cloud member. Kernel: `6.8.0-155-generic`. Faster links on Jasperoid and Oogtar were unaddressed and were not reconfigured.

All recorded physical NICs were configured with MTU 1500, including the 25/100 Gbit/s NICs. The probes were explicitly limited by the source interface MTU; they verified delivery at 1500 but did not test the switches or routers for jumbo-frame support. This is not evidence that the physical lab infrastructure has a 1500-byte ceiling.

The fabric uses management `10.233.100.0/24` (VNI 4110100) and external `10.233.106.0/24` (VNI 4110106), both MTU 1450. The external VXLAN interface is handed directly to the product's OVS bridge. Ziptoad provides scoped forwarding/NAT for the external subnet through `test-gateway.sh`.

Ceph monitors use native addresses: Jasperoid `10.241.4.44`, Rebbi `10.241.56.11`, and Oogtar `10.241.4.30`. Both Ceph public and cluster network settings select the corresponding native CIDRs. Nova reports native host addresses `10.241.4.44`, `10.241.22.12`, and `10.241.4.30`. With `use-data-binding: false`, Rebbi's compute networking does not automatically use its 100 Gbit/s fabric VTEP. Link selection does not establish a throughput result.

Final inventory comparisons found physical IPv4/IPv6 addresses, physical routes, and interface MTUs unchanged on all four hosts. Policy rules changed through Cilium and the explicitly described Rebbi workaround; they are recorded separately in [deployment-network-preservation.json](deployment-network-preservation.json).

## Results

| Check | Observed result | Evidence |
|---|---|---|
| Verified underlay packet size | All 12 directed paths deliver 1500-byte IP packets; source-interface ceiling, larger sizes untested | [pmtu.json](pmtu.json) |
| Fabric connectivity and MTU | 48 checks passed; no owned configuration drift | [fabric-validation.json](fabric-validation.json) |
| Fabric soak | 2,400/2,400 full-MTU packets across 24 directed overlay paths | [fabric-soak.json](fabric-soak.json) |
| Stock bootstrap retry | Exit 0 at 19:32:15 UTC | [bootstrap result](jasperoid-bootstrap-retry-result.json) |
| Rebbi join | Exit 0 at 20:00:42 UTC | [join result](rebbi-join-result.json) |
| Oogtar join | Exit 0 at 20:29:54 UTC | [join result](oogtar-join-result.json) |
| Resize to multi | Exit 0 at 20:36:46 UTC | [resize result](jasperoid-resize-result.json) |
| Configure retry | Exit 0 at 20:51:03 UTC | [configure result](jasperoid-configure-retry-result.json) |
| Cluster membership | Three nodes, control/compute/storage active on each | [cluster membership](final-cluster.yaml) |
| Juju | 7 machine-model and 25 OpenStack-model applications active | [machine model](openstack-machines-latest.json), [OpenStack model](openstack-latest.json) |
| Kubernetes | Three Ready nodes; 91 pods ready or completed | [nodes](final-kubernetes-nodes.json), [pods](final-kubernetes-pods.json) |
| Ceph | HEALTH_OK; three OSDs up/in; all seven pools size 3, min_size 2 | [health](final-ceph-status.json), [OSDs](final-ceph-osds.json), [pools](final-ceph-pools.json) |
| Pod networking | Six directed paths deliver 1400-byte packets and locally reject 1401 bytes; 84 namespaces have current route MTUs after resize | [packet checks](after-restarts-cni-packet-checks.json), [post-resize inventory](three-node-cni-mtu.json) |
| Authenticated API from Ziptoad | All six catalog/resource queries passed; three hypervisors up; five subsequent catalog requests passed | [API health](three-node-api-health.json), [repeatability](final-api-repeatability.json) |
| Horizon from Ziptoad | Login redirect followed to HTTP 200 | [repeatability](final-api-repeatability.json) |
| Instance creation | One ACTIVE Ubuntu VM on each requested compute host | [resource state](instance-test-state.json) |
| Guest access | SSH, expected instance identity, cloud-init completion, and Internet HTTPS 200 on all three | [functional results](functional-test-results.json) |
| Guest east-west traffic | 20/20 packets on each of six directed paths, DF, 1442-byte IP size: 120/120 total | [functional results](functional-test-results.json) |
| Volume persistence | New 1 GiB volume written on Jasperoid VM, detached, attached/read on Rebbi VM; SHA-256 matched | [functional results](functional-test-results.json) |
| Volume final state | Detached and available | [volume](final-test-volume.json) |

VM creation completed at 20:54:13 UTC and the functional test completed at 20:55:25 UTC. The volume test validated its exact size, serial matching the new volume ID, absence of partitions and mountpoints before writing its marker.

## Failures and required workarounds

### Disk admission and approved force wipe

Initial bootstrap failed at 16:16:23 UTC: MicroCeph rejected Jasperoid's selected spare as non-pristine. Empty `wipefs --no-act` output had not proved that the disk was pristine. Read-only checks found nonzero data at offset 1 MiB on the selected Jasperoid and Oogtar disks. The user then approved force wiping.

The installed manifest schema accepted [sunbeam-deployment-wipe-proposed.yaml](sunbeam-deployment-wipe-proposed.yaml), which became the approved deployment manifest. Its destructive flag is true only for Jasperoid's `/dev/disk/by-id/nvme-eui.00a07501500e79d3` and Oogtar's `/dev/disk/by-id/wwn-0x31402ec013a1ebed`. Rebbi uses `/dev/disk/by-id/wwn-0x600062b20c0cc9002f21eb1c2f7f78e8` without a wipe override. See [wipe approval](wipe-approval.json) and the original [bootstrap failure](jasperoid-bootstrap-result.json).

Upstream MicroCeph `common/storage.go` at examined commit `1f671a20596d9c2ca58480903f8d5b0f52089786` checks selected zero-byte offsets and BlueStore labels. This explains the signature-only preflight gap; that main-branch source is not claimed to be the exact installed binary source.

### 1. Rebbi Cilium device-selection ordering

Rebbi's initial Cilium agent detected four addressed physical NICs and failed with `unable to determine direct routing device`. The installed join code waits for Kubernetes readiness before applying its intended per-host Cilium device selection; see [installed join ordering](installed-join-k8s-order.txt).

A temporary CiliumNodeConfig selected only the virtual management bridge `lfbf03f9d064` on Rebbi, matching Sunbeam's intended setting. Recreating the failed Cilium pod allowed join to proceed. After stock Sunbeam installed its own configuration and node label, the temporary object was removed. The final [CiliumNodeConfig inventory](final-cilium-node-configs.json) contains only the three stock per-host objects.

### 2. Stale routes in early pod namespaces

Some early system pods retained 1450-byte routes after Cilium selected the management bridge; current nested-CNI routes require 1400. A measured stale pod silently lost 1401/1450-byte packets. Normal Kubernetes restarts refreshed the affected system workloads: four on Jasperoid and two on Oogtar; two other CoreDNS pods refreshed during reconciliation. See [Jasperoid restart script](refresh-stale-pod-routes.sh) and [Oogtar restart script](refresh-oogtar-pod-routes.sh). Follow-up route and packet checks passed. No custom Cilium MTU setting or physical MTU change was made.

### 3. Rebbi's existing source routing conflicted with local pod replies

The first configure attempt failed with HTTP 504 uploading the Ubuntu image through Glance on Rebbi. Ceph received no image data. All three Glance pods could reach the other native Ceph hosts, but Rebbi's Glance pod could not reach its own host's `10.241.56.11` address.

`ip route get 10.1.1.42 from 10.241.56.11` selected the pre-existing source-policy table 1 default gateway on the physical NIC rather than Cilium's existing main-table route. [Routing evidence](rebbi-glance-native-routing.json) and [pod probes](glance-to-ceph-pings.json) retain the failure.

[rebbi-pod-reply-routing.sh](rebbi-pod-reply-routing.sh) adds three rules at priorities 900–902. Each matches only source `10.241.56.11/32` and one of this cluster's pod subnets (`10.1.0.0/24`, `10.1.1.0/24`, `10.1.2.0/24`), selecting the existing main-table Cilium route before the physical source-policy rules. Physical interfaces, physical routes, and default routes were unchanged. The failed path then delivered 5/5 probes, and the configure retry uploaded an active Ubuntu image.

These rules are reservation-scoped, not reboot-persistent, and are not currently generated by Nexo. The script includes exact removal commands. A general solution needs destination-aware handling of existing host policy routing, plus lifecycle tests; this run establishes the workaround only.

Two API checks encountered connection resets while deployment/configuration was changing. Both hosts subsequently passed ten direct ingress probes each, and the final six API queries plus five repeated authenticated catalog requests succeeded. No independent root cause is claimed for those resets.

## Access while this reservation is active

Reservations expire on **6 December 2026**, starting with Ziptoad at **21:50 UTC / 14:50 MST**, then Rebbi at 21:52, Oogtar at 21:53, and Jasperoid at 21:59 UTC. Twelve-hour reservations were rejected; these are six-hour Testflinger reservations. After expiry, stop using these addresses and obtain fresh reservations and host keys. Job IDs are in [jobs.json](jobs.json).

Log into the test node:

```bash
ssh ubuntu@10.241.6.26
source ~/nexo64/admin-openrc
~/.local/bin/openstack server list
```

The OpenStack client on Ziptoad was installed with uv. Its protected credentials and guest key remain under `~/nexo64/`, not in this report. Guest access from Ziptoad:

```bash
ssh -i ~/nexo64/instance-key ubuntu@10.233.106.155  # Jasperoid VM
ssh -i ~/nexo64/instance-key ubuntu@10.233.106.185  # Rebbi VM
ssh -i ~/nexo64/instance-key ubuntu@10.233.106.117  # Oogtar VM
```

For workstation browser access, the documented standalone workflow is:

```bash
uv tool install sshuttle
sshuttle -r ubuntu@10.241.6.26 10.233.100.0/24 10.233.106.0/24
```

Then open `http://10.233.100.103/openstack-horizon/`. Workstation sshuttle activation was **not tested in this run**; HTTP access was verified from Ziptoad. Use the protected demo openrc on Jasperoid or the protected admin openrc on Ziptoad for account details. Do not paste credentials into the report. Stop sshuttle before the reservation expires.

## Reproduction and limits

The numbered fabric topology is [topology.yaml](topology.yaml); [sunbeam-topology.yaml](sunbeam-topology.yaml) removes cloud external-interface addresses for product handoff. [sunbeam-network-inputs.yaml](sunbeam-network-inputs.yaml) records derived inputs. The approved wipe manifest is specific to these reserved spare disks: resolve and verify disk IDs again for future reservations.

Use the project's uv workflow (`uv sync --locked`, then `uv run nexo ...`; see the [main README](../../README.md)). After stock bootstrap, sequential joins, `sunbeam cluster resize --topology multi`, and `sunbeam configure`, the owned acceptance fixture and checks run on the test node with its protected admin openrc:

```bash
source ~/nexo64/admin-openrc
uv run --no-project --python /usr/bin/python3 ~/nexo64/create-test-instances.py
uv run --no-project --python /usr/bin/python3 ~/nexo64/exercise-test-instances.py
```

The fixture records resource IDs. Inspect its state before resuming an interrupted run. The exercise script creates a new test volume; do not blindly rerun it after a partial failure. The [fixture](create-test-instances.py) and [exercise](exercise-test-instances.py) use typed function signatures and documented parameters/returns. Full deployment logs and credentials are retained in the protected per-run directory; shareable evidence is linked above.

This test does not establish controller HA, VIP/gateway failover, live migration, node reboot recovery, persistence of the routing workaround, workstation access, or sustained throughput/CPU overhead. The `database: single` manifest setting means a shared database application, not a single MySQL unit: resize created multiple units. Three cloud members and replicated services alone are not a full-stack HA test. No WireGuard components were used.

## Subsequent cross-rack jumbo-frame check

A fresh [TOR3-DH1 cross-rack test](../tor3-jumbo/README.md) on December 6, 2026 (MST), verified unfragmented 9000-byte IPv4 packets in both directions between Ziptoad (I6) and Belome (H6) after temporarily raising their physical endpoint MTUs. Thus the 1500-byte measurement in this deployment was not evidence of a TOR3-wide infrastructure ceiling. The later test used different reservations and does not retroactively change this deployment’s network configuration or results.
