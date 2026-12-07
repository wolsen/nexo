# Adding multiple networks to manual Sunbeam deployments

This is a source-based implementation assessment, not an implemented Sunbeam
feature. The inspected local source matches this lab's snap revision:
`snap-openstack` commit `d392d37a25481c28774eec70ab51d1652831fc4a`.
The upstream `main` source retrieved during this review also maps all local
network roles to management.

## Existing capability

The local provider's `LocalDeployment.get_space()` returns `management` regardless
of the requested role. Its `get_juju_spaces_plans()` creates that one space from
the management CIDR and makes it the model default. The MAAS provider instead
looks roles up in a `network_mapping`.

Sources: [local provider](https://github.com/canonical/snap-openstack/blob/d392d37a25481c28774eec70ab51d1652831fc4a/sunbeam-python/sunbeam/provider/local/deployment.py),
[local orchestration](https://github.com/canonical/snap-openstack/blob/d392d37a25481c28774eec70ab51d1652831fc4a/sunbeam-python/sunbeam/provider/local/commands.py),
[MAAS provider](https://github.com/canonical/snap-openstack/blob/d392d37a25481c28774eec70ab51d1652831fc4a/sunbeam-python/sunbeam/provider/maas/deployment.py).

The shared deployment code already distinguishes `management`, `internal`,
`public`, `data`, `storage` and `storage-cluster`. Hypervisor bindings assign data
and migration to DATA, Ceph access to STORAGE, and service relations to INTERNAL.
MicroCeph separately binds its public/client and replication networks. K8s binds
its cluster endpoint to INTERNAL. These paths provide useful existing machinery;
they do not prove every payload will use the intended path in a new topology.

Sources: [network roles](https://github.com/canonical/snap-openstack/blob/d392d37a25481c28774eec70ab51d1652831fc4a/sunbeam-python/sunbeam/core/deployment.py),
[hypervisor bindings](https://github.com/canonical/snap-openstack/blob/d392d37a25481c28774eec70ab51d1652831fc4a/sunbeam-python/sunbeam/steps/hypervisor.py),
[Ceph bindings](https://github.com/canonical/snap-openstack/blob/d392d37a25481c28774eec70ab51d1652831fc4a/sunbeam-python/sunbeam/steps/microceph.py),
[K8s bindings and device selection](https://github.com/canonical/snap-openstack/blob/d392d37a25481c28774eec70ab51d1652831fc4a/sunbeam-python/sunbeam/steps/k8s.py).

Juju's manual provider supports spaces through progressive subnet discovery:
provisioned machines contribute discovered networks to alpha. `reload-spaces`
does not replace that discovery process. Consequently this is not inherently
blocked on MAAS, but reconciliation must follow machine admission.
[Juju manual-provider reference](https://canonical.com/juju/docs/juju-cli/3.6/reference/cloud/list-of-supported-clouds/manual/).

## Proposed initial scope

Support already configured, addressed networks on fresh manual deployments.
The operator or an external fabric tool owns physical links, VLANs, bonds,
addresses and routes. Sunbeam consumes a declared role-to-space mapping and
space-to-CIDR lists, validates them, and places services appropriately.

Several roles may intentionally share one space. Preserve management fallback
when the new configuration is absent, so existing single-network users retain
current behavior. Reject partial or ambiguous explicit mappings with actionable
errors instead of silently choosing a physical interface by name or speed.
Allow multiple routed subnets in one space; do not assume every node shares one
CIDR or that equivalent interfaces have the same name.

A separate migration role is not necessary for the initial feature: existing
code maps migration and tenant data to DATA. A distinct migration network would
need an additional role/schema and corresponding binding changes.

## Required changes

1. **Configuration and persisted deployment state.** Add a validated local
   network mapping and CIDR inventory to manifest/preseed handling. Persist it
   in shared deployment state so joins, retries, resize and refresh consume the
   same choices. Include export/display support and retain old defaults.
2. **Discovery and admission.** Wait for the manual machine's discovered subnet
   inventory. Create/reconcile the requested spaces, move newly discovered
   subnets from alpha, and reject subnet ownership conflicts. Validate only the
   networks needed by that node's roles before adding its application units.
   Existing `AddJujuSpaceStep` needs auditing for expansion of an already existing
   space; creation alone is not a complete idempotent reconciliation algorithm.
3. **Use the mapping throughout deployment.** Replace the hard-coded local
   `get_space()` and single-space orchestration. Reuse shared Terraform endpoint
   bindings. Validate actual Juju binding addresses and workload configuration;
   explicit overrides such as this lab's `use-data-binding: false` must not
   silently defeat requested placement.
4. **Kubernetes and API networking.** Audit local assumptions around Cilium's
   internal-space interface, K8s control-plane addresses, API VIP pools, L2
   advertisements, endpoint URLs and certificates. The MAAS path already
   reconciles internal/public/storage advertisements separately; local currently
   advertises its internal pool on management. Public/internal API separation
   therefore requires more than changing one Python lookup.
5. **Preflight and lifecycle checks.** Check local address availability, ambiguous
   multiple addresses in a space, role-specific reachability, route source
   selection, effective MTU, VIP/address-pool ownership and required L2 adjacency.
   Keep SSH/control access independent. Validate join retries, reboot, scaling
   and upgrades, including the selected Juju version's subnet discovery behavior.

Unnumbered external/provider interfaces remain a separate explicit handoff to
OVS; they are not interchangeable with an addressed Juju application binding.
A declared Juju space also does not create physical routing or firewall isolation.

## Acceptance and risk

Start with a three-node fresh deployment that separates management, data and
storage while sharing other roles where supported. Verify actual OVN tunnel
source addresses, Ceph public/cluster endpoints, migration addresses, API VIPs
and observed traffic paths. Exercise VM networking, volumes, migration, a node
reboot and join/retry. Then cover full internal/public separation and mixed
routed subnets, as well as unchanged single-network deployment behavior.

This lab already exposed an MTU ordering issue: some pods created before Cilium
interface selection retained older route MTUs. A supported implementation must
configure the intended network early enough or reconcile old pod network state
with availability-aware behavior. See [recorded limitation](limitations.md).

Juju-version-specific discovery and duplicate-subnet cases also need targeted
coverage. Do not promise that no Juju or charm change will be necessary until
those cases and every payload's binding consumption have been validated.

My assessment is that a fresh-deployment proof of concept is a modest orchestration
change; supported end-to-end behavior is a medium feature with substantial
integration testing. An estimate in engineering days would be speculative until
a short spike verifies admission ordering and real binding addresses. Live
readdressing of existing clouds is a separate, higher-risk project involving
service restarts, storage membership, certificates and rollback planning.
