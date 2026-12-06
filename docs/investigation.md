# Sunbeam networking investigation

Target: `2024.1/stable`, Ubuntu 24.04, amd64. Investigation started 2026-12-05.
This is an evolving source investigation, not a lab acceptance report. No product
repositories have been modified. Full commit identifiers are in
[`source-lock.json`](../evidence/source-lock.json); store responses are preserved
alongside it. Source trees are excluded from this repository.

See the [commit-pinned symbol index](source-index.md) for navigable file/function/line references.

## Release provenance

| Component | Published revision | Source inspected |
|---|---:|---|
| openstack snap | 1169 | d392d37a25481c28774eec70ab51d1652831fc4a |
| openstack-hypervisor snap | 752 | 10da9a4ba28bf7ea8466d4e05b4a704b8e29b13e |
| openstack-network-agents snap | 109 | ccb154a13a1bd327622e1715ec80f7a74fe90c9e |
| openstack-hypervisor charm | 507 | sunbeam-charms f784bf7b (full hash in lock) |
| openstack-network-agents charm | 162 | sunbeam-charms f784bf7b |
| MicroCeph charm | 331 | published squid/stable charm, SHA256 verified |
| Kubernetes charm | 1921 | published 1.32/stable charm, SHA256 verified |

The stable branch tips are newer than the published snaps. Initial exploration
used those tips; conclusions below are checked against the published source
commits. Charm revision selection must include base and architecture: the
22.04 and 24.04 releases are different. Channel contents may change before
deployment, so installed revisions must be recorded again.

## Management and manual-provider spaces

Paths below are relative to snap-openstack, unless another repository is named.

* `sunbeam-python/sunbeam/steps/clusterd.py`, `AskManagementCidrStep.prompt`
  reads `core.config.bootstrap.management_cidr` from the manifest.
  `ClusterInitStep.run` resolves an address in that CIDR and passes it to the
  cluster bootstrap API. This path does not require changing the default route.
* `sunbeam-python/sunbeam/utils.py`, `get_local_ip_by_cidr` enumerates NDB
  addresses and returns the first matching address. It does not filter interface
  kinds. Linux bridge, VXLAN, VLAN and veth addresses therefore pass this
  particular selection step. This does not establish downstream Juju support.
* `utils.get_local_ip_by_default_route` does use the physical default route;
  callers must be distinguished from the explicit-CIDR path.
* `provider/local/commands.py`, `join` calls
  `utils.get_local_cidr_matching_token`, which finds a local subnet containing a
  join-token address. Routability alone is insufficient for this test. A common
  overlay management subnet addresses that constraint.
* `provider/local/commands.py`, `get_juju_spaces_plans` creates the management
  space with the supplied CIDR and sets the model's default space.
* `provider/local/deployment.py`, `LocalDeployment.get_space` returns
  `management` for **every** logical network. The same limitation exists at the
  recorded development tip. Separate traffic groups are not exposed through
  this provider's space mapping.
* `steps/juju.py`, `AddJujuSpaceStep` waits for Juju to report subnets; it does
  not itself discover kernel interfaces. Juju manual-provider discovery still
  needs tracing and a live check for the chosen presentation.

Classification: management on a virtual interface is supported by address
selection, with downstream validation pending. Separate automatic manual-provider
space mapping is blocked by `LocalDeployment.get_space`; charm-specific
configuration or external rebinding may offer workarounds. Reconciliation must
be tested before treating rebinding as durable.

## External interface presentation

In snap-openstack-network-agents:

* `openstack_network_agents/core/nics.py`, `filter_candidate_nics` excludes
  virtual interfaces except `bond` and `vlan`, and excludes bond slaves.
  It computes the configured flag but does not actually exclude configured NICs.
  No VLAN-parent-kind validation occurs here.
* `core/bridge_datapath.py`, `resolve_bridge_mappings` parses
  `bridge:physnet:interface` mappings and rejects duplicates. It does not call
  NIC discovery or filter interface kinds.
* `core/external_networking.py`, `configure_ovn_external_networking` adds the
  selected interface to OVS and brings it up. Ports it creates carry
  `external_ids:microstack-function=ext-port`. Reconciliation checks that marker
  before removing ports and preserves bridges carrying unmanaged interfaces.
* This path does not migrate the supplied interface's addresses or routes and
  does not write Netplan configuration. Never supply the physical management
  interface. The localnet path separately adds a bridge IP and iptables NAT.

In snap-openstack, `provider/local/steps.py`,
`LocalSetExternalNetworkUnitsOptionsStep.prompt` reads
`core.config.external-networks.<physnet>.nics.<host>` and explicitly bypasses
candidate validation when the manifest supplies a NIC. It builds bridge mappings
for the charm action. In sunbeam-charms,
`charms/openstack-network-agents/src/charm.py`,
`_set_network_agents_local_settings_action` persists the mapping through snap
settings; `configure_snap` applies general configuration.

| Arrangement | Source result | Remaining experiment |
|---|---|---|
| Kernel VXLAN directly in provider OVS bridge | Explicit mapping bypasses discovery | Kernel datapath, restart, reconciliation, MTU |
| VXLAN → Linux bridge → veth → OVS | Explicit veth mapping bypasses discovery | Ownership and peer survival after reboot/apply |
| VLAN backed by a virtual interface | Candidate filter accepts VLAN without checking parent | Actual tagged forwarding and lifecycle |

These are accepted configuration paths, not proof of working forwarding. The
smallest direct VXLAN arrangement should be tested before adding a veth handoff.

## Hypervisor and OVN data traffic

In sunbeam-charms, `charms/openstack-hypervisor/src/charm.py`, `data_address`
uses the `data` binding only when `use-data-binding` is enabled (default false).
`configure_unit` resolves `network.ip-address` as data binding, then charm
`ip-address`, then default-route address. `node.ip-address` uses charm
`ip-address` or the default-route address. These are independently configurable
paths, but the default does not mean all service addresses follow management.

In snap-openstack-hypervisor, `openstack_hypervisor/hooks.py`, the OVN setup
paths read `network.ip-address`, falling back to `node.ip-address`, then set
OVS `ovn-encap-type=geneve` and `ovn-encap-ip`. External OVS handling recognizes
MicroOVN and defers setup until its socket exists.

`snap-openstack/.../steps/hypervisor.py`,
`DeployHypervisorApplicationStep.extra_tfvars` supplies data/migration/storage
bindings, but the local provider maps them all to management. Native routed
encapsulation is a candidate through defaults or binding configuration; actual
OVS external IDs and packet source addresses must be captured. The inspected
endpoint-setting code contains no same-subnet restriction. End-to-end routed
Geneve operation is still unverified.

## Kubernetes and API advertisement

`cloud/etc/deploy-k8s/variables.tf` selects charm channel `1.32/stable`.
The downloaded charm pins its amd64 k8s snap to **revision 5279** in
`templates/snap_installation.yaml` (arm64: 5280). The charm channel alone
does not identify the Kubernetes snap revision. Runtime installation still
needs confirmation.
`steps/k8s.py`, `DeployK8SApplicationStep.extra_tfvars` supplies default management
and cluster/internal bindings. Published k8s charm 1921 `src/charm.py`,
`_get_node_ips` uses `node_address.by_relation_preferred` for the cluster relation.
`src/config/extra_args.py`, `craft` sets kubelet `--node-ip`. The charm passes the
first selected address to the k8sd bootstrap/join endpoint.

Sunbeam `steps/k8s.py` interface lookup chooses an interface whose Juju space
matches the requested logical network. CiliumNodeConfig reconciliation sets
`devices`, while MetalLB L2Advertisement reconciliation writes `interfaces`.
Therefore successful local address lookup alone does not establish VIP behavior:
Juju must report the overlay interface in the management space. CNI tunnel and
MTU behavior still requires inspection of the shipped Kubernetes snap and
runtime configuration. The charm does not expose an obvious general MTU option
in the downloaded config schema.

## Storage and MTU

Published MicroCeph charm 331 `src/charm.py`, `_get_network_config` parses
multiple CIDRs. `_get_bootstrap_params` prefers explicit `ceph-public-network`
and `ceph-cluster-network` over the first subnet in the public/cluster binding;
the admin binding selects the MicroCeph management address. `src/microceph.py`
passes network arguments to MicroCeph bootstrap/join. The public-network option
must be set before bootstrap: changing it afterward blocks the charm. Cluster
network changes have a separate update path. No virtual-interface-kind exclusion
appears in these network-config paths.

This is evidence for an existing configuration workaround to the manual
provider's space limitation, including multiple routed underlay CIDRs. Actual
Ceph daemon addresses, routing and recovery traffic remain unverified.

Sunbeam charms expose Neutron `global-physnet-mtu`, `path-mtu` and
`physical-network-mtus`; `charms/neutron-k8s/src/templates` renders these into
Neutron/ML2 config. Values must come from measured underlay PMTU and the chosen
encapsulation stack. All directed pairs among the three ready hosts passed
1500-byte native probes; the independent VXLAN baseline uses MTU 1450.
Nested product MTUs remain unverified. See the lab-results ledger, including
the native/overlay packet-loss blocker.

## Outstanding investigation and acceptance evidence

Live Juju discovery/controller selection; complete k8sd/CNI source paths; MicroOVN
address selection; live interface acceptance; exact per-service source IPs; all fabric lifecycle tests; all OpenStack
acceptance tests; workstation routing; performance and fault injection remain
open. Limited independent fabric checks are lab-verified in `lab-results.md`;
no Sunbeam deployment requirement is yet lab-verified.

## Additional discovery and ownership findings

Juju 3.6.29 release source (`0e1f039383930a8ce633d2c0d10c3974447a32b2`),
matched by the installed client version:
`core/network/source_netlink.go`, `netlinkNIC.Type` explicitly recognizes bridge,
VLAN, bond and VXLAN; veth falls back to Ethernet. `core/network/discovery.go`,
`GetObservedNetworkConfig` includes all discovered interfaces and their global
addresses, marking the default-route device rather than excluding other devices.
`internal/worker/machiner/machiner.go` consumes this observed configuration.
`internal/provider/manual/environ_network.go` advertises space support but does
not provide provider-side subnet/interface enumeration. Runtime observation is
therefore important. Live Juju admission remains unverified.

The default OVN provider is `ovn-k8s`, per `core/ovn.py`, not MicroOVN.
The normal compute-node external-network path runs through the hypervisor snap.
Its `cli/pci_devices.py`, `filter_candidate_nics`, and `bridge_datapath.py`,
`resolve_bridge_mappings`, have the same relevant discovery/explicit-mapping
separation. But `hooks.py`, `_configure_ovn_external_networking`, removes obsolete
bridges and ports without the newer standalone agent's unmanaged-port guards;
it also deletes addresses from the OVS external bridge in external-net mode.
Its DPDK path edits Netplan; the ordinary kernel path does not. DPDK is outside
this fabric baseline. The fabric must never put its management address on a
Sunbeam-owned OVS bridge, or add unrelated ports to it.

The hypervisor action can set `network.ip-address` per unit, but subsequent
`configure_unit` computes that key again. A one-time action override is not
proven durable. With `use-data-binding=false`, the default-route fallback is the
candidate mechanism for native underlay OVN. Inspect the deployed snap values
and repeat after reconciliation before accepting it.

The downloaded Kubernetes address library `charms/node_base/address.py`,
`by_relation_preferred`, uses ingress addresses and egress subnets from the
cluster binding; it falls back to relation data when needed and selects one
address per IP version. Its source is preserved with the downloaded charm.

## Bootstrap controller location

The shipped `commands/prepare_node.py` bootstrap template creates the LXD bridge
`sunbeambr0` with an automatically allocated IPv4 subnet, and bootstraps Juju on
localhost/LXD. This is a separate bootstrap-controller network, not the selected
overlay management CIDR. Avoid collision with that automatically chosen subnet;
inspect it after prepare-node. The local deployment later has controller/model
migration paths, whose runtime advertised endpoints still need checking.

## Kubernetes snap artifact and CNI defaults

The exact pinned amd64 snap 5279 was downloaded without installing it. Its
build manifest reports Kubernetes v1.32.13 and it ships Cilium chart 1.17.12.
The shipped chart defaults `MTU` to zero (automatic detection), with VXLAN
and tunnel routing as documented defaults. Raw manifest, file inventory and
chart values are in `k8s-5279-*` evidence. These chart defaults alone do not
prove the final values supplied by k8sd.

Additional release-1.32 source was inspected at the commit in source-lock. It
is **not proven to match revision 5279**: no VCS revision was recovered from
the embedded binary metadata. Its `pkg/k8sd/features/cilium/network.go`,
`ApplyNetwork`, derives the node subnet from k8sd's node address, passes selected
devices and tunnel port to Helm, and switches to native routing for IPv6-only
pod CIDRs. `checkAndSanitizeCiliumVXLAN` rejects another VXLAN using Cilium's
chosen destination port. The fabric's 4789 port must remain distinct from
Cilium's configured tunnel port. Nested CNI MTU and final Helm overrides still
require runtime verification; do not assume auto-detection handles this lab.

## Generic charm configuration through the manifest

`core.software.charms.<charm>.config` carries MicroCeph public/cluster CIDRs
and Neutron MTU options. `core/terraform.py`, `TerraformHelper` configuration
merging preserves manifest charm values over computed overrides. Native Ceph
selection therefore has a source-supported generic Sunbeam manifest path; it
does not require editing a charm or deployed snap. The generated inputs passed
the stock revision-1169 manifest model. Runtime daemon addresses and durable
reconciliation behavior remain unverified.

## Candidate Cilium MTU override (not needed in the two-node test)

Cilium 1.17.12 documents per-node configuration overriding agent options, with
pod recreation required to take effect. Its option parser recognizes `mtu` as
the underlying-network MTU. A separate lab-owned CiliumNodeConfig is therefore
a candidate external configuration workaround, not a demonstrated deployment
result. Use 1450 as the candidate Cilium underlay MTU when its tunnel endpoints
use the fabric, then verify the resulting pod MTU and encapsulated traffic.
Do not subtract encapsulation twice by assuming this option is the pod MTU.
See [versioned per-node configuration](https://github.com/cilium/cilium/blob/v1.17.12/Documentation/configuration/per-node-config.rst)
and [versioned MTU option](https://github.com/cilium/cilium/blob/v1.17.12/pkg/option/config.go).

Runtime testing subsequently found a stock pod default-route MTU of 1400,
despite a veth MTU of 1450. Full boundary packets passed both directions and
oversized DF packets were rejected locally. The proposed override was not
applied; see [MTU decision](adr/004-mtu.md).

Sunbeam's `steps/k8s.py` creates device-selection CiliumNodeConfig resources with
its own managed-by label. A separate resource without that label should avoid
that specific reconciliation inventory, but multiple-resource merging and
restart persistence still need testing. Do not patch Sunbeam's generated object
and assume the setting survives reconciliation.

The local-provider bootstrap sequence in `deploy_and_migrate_juju_controller`
first creates the manual model and management space, deploys Kubernetes, then
bootstraps a Kubernetes Juju controller and migrates the model.
`get_juju_bootstrap_plans` requests `controller-service-type=loadbalancer` and
`secret-backend=internal`, then applies the controller external-traffic-policy
workaround. This explains why the temporary LXD subnet is separate from the
intended externally reachable controller endpoint. Capture the actual service
VIP and Juju API addresses after migration; source intent is not runtime proof.

## Installed Juju release versus the inspected 3.6 branch

The relevant interface classifier, observed-network discovery, machiner and
manual provider network files are identical between release `v3.6.29` and the
previously inspected 3.6 branch commit. Two nearby differences need runtime
attention: the branch deduplicates discovered subnet CIDRs within one
`updateMachineLinkLayerOp.Build` transaction, and manual SSH provisioning now
uses explicit private keys for its initial probe and preserves existing
`authorized_keys` during user initialization. These changes are absent in the
installed 3.6.29 release. The full source diff is retained in
`evidence/juju-3.6.29-networking-diff.patch`; none of these product changes have
been applied. Rebbi has two physical interfaces in the same subnet, making the
subnet-discovery difference relevant to its eventual admission test.
