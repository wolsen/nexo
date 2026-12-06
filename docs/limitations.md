# Observed product integration limitations

## Existing pod MTUs after Cilium interface selection

Verified with stock OpenStack snap 1169 (`d392d37a`), k8s charm 1921,
k8s snap 5279 and Cilium 1.17.12. The host's physical path MTU is 1500 and
Sunbeam's selected management bridge MTU is 1450.

New pods correctly receive a default-route MTU of 1400 after Sunbeam selects
that bridge for Cilium. Some system pods created earlier retain a route MTU
of 1450 and a veth MTU of 1500. The two-node inventory found five such pods:
metrics-server, MetalLB controller, rawfile CSI controller and both rawfile CSI
node pods. All other inventoried pods had the correct route MTU.

From the old CSI controller pod, a 1401-byte DF probe lost all five replies,
while 1450-byte probes delivered all five through fragmentation. Packet headers
show fragmentation in both encapsulated and reply traffic. The exact reason
for the small-fragment loss has not been isolated; the observed stale MTU and
fragmentation are established independently of that remaining question.

The source ordering explains the stale state: local-provider `get_k8s_plans`
deploys Kubernetes before `EnsureCiliumDeviceByHostStep`. That step applies
per-node device configuration and `_restart_cilium_on_node` recreates the Cilium
agent only. It does not recreate existing workload pods. Relevant source:
`sources/snap-openstack/sunbeam-python/sunbeam/provider/local/commands.py`
and `sunbeam/steps/k8s.py` in the same checkout. This is a general issue when
Cilium's selected network changes to a smaller MTU after pod creation.

### Tested external workaround

Inventory pod **route** MTUs after device selection and restart affected
workloads using their normal controllers. In this lab, rolling restarts of
metrics-server, MetalLB controller and the rawfile CSI controller succeeded.
The CSI DaemonSet allows `maxUnavailable: 100%`, so its affected pods were
restarted individually, waiting for each replacement on the same node to be
Ready before continuing. Persistent volumes were not deleted.

Afterward, all 37 inventoried pods had route MTU 1400. The recreated CSI
controller delivered all five 1400-byte packets in each direction, rejected
larger DF packets locally, and produced no captured fragments. Test-node API
authentication, the Juju API VIP and workstation Horizon access passed afterward.
No Cilium MTU override or product code change was applied. Repeat the inventory
after additional node joins; newly bootstrapped system pods may need the same
workaround. Do not blindly restart unrelated workloads or assume a rolling
strategy permits only one unavailable pod.

Evidence: `cni-pod-mtu-inventory-before.json`,
`cni-existing-pod-packet-sizes.json`, `cni-stale-pod-restart-plan.json`,
`cni-stale-pod-restarts.json`, `cni-pod-mtu-inventory-after.json`,
`cni-restarted-pod-packet-sizes.json`, `cni-workaround-service-check.json`.
Session-specific experiment scripts are retained alongside these datasets.

### Candidate product improvement

Arrange device/MTU selection before initial workload creation, or explicitly
check and reconcile existing pod network state when Cilium's device selection
changes the effective MTU. Any workload restart policy must account for
availability and persistent storage. This proposal does not require awareness
of the lab fabric and has not been implemented in product repositories.
