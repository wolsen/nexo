# Generate Sunbeam network inputs

The initial integration targets stock `openstack` snap revision 1169 on
`2024.1/stable`. Generated inputs use virtual management and external networks,
with candidate native underlay placement for Ceph and OVN. This is a partial
network manifest, not a complete unattended deployment configuration.

```sh
uv run --locked nexo sunbeam-inputs examples/sunbeam-baseline.yaml \
  --output examples/sunbeam-network-inputs.yaml
```

The `sunbeam` section supplies explicit cloud-node membership, discovered
Sunbeam hostnames, VIP and floating-IP ranges, the separate external gateway,
underlay storage CIDRs and measured Geneve path MTU. Generation rejects numbered
cloud external interfaces, host-address/pool collisions and overlay CIDRs used
as native storage networks. It writes no credentials and never deploys services.

The current generated manifest passed the model in the installed revision-1169
snap (`evidence/sunbeam-manifest-schema-validation.json`). This confirms schema
acceptance, not end-to-end charm or service behavior. After independent fabric
validation, the topology was applied with unnumbered cloud external interfaces
for product handoff (`evidence/sunbeam-handoff-apply.json`). The separate
`sunbeam-deployment.yaml` adds explicitly verified unused OSD devices and has
also passed the installed schema. Stock bootstrap is in progress; see
[deployment results](lab-results.md#stock-node-preparation-and-initial-bootstrap).

`core.software.charms` supplies native Ceph public/cluster CIDRs, disables the
hypervisor data-binding preference so the default-route fallback can select the
underlay, and sets provider MTU separately from Neutron's tunnel-path MTU.
Neutron must calculate the final tenant MTU; inspect it and verify data packets
after deployment. Kubernetes/Cilium's nested MTU requires a separate runtime
check and is not established by these Neutron settings.

The recorded candidate used ziptoad as the test/external gateway and rebbi's
existing 100G address for its VTEP and Ceph CIDR. These reservations have expired;
use current hosts and sshuttle through the test node for workstation access.
Native OVN still uses
the default-route selection path; a faster VTEP does not establish faster OVN
placement.

Before cloud bootstrap, confirm the replacement test-node topology, external
routing/NAT policy, discovered hostnames, unused OSD disks and product revisions.
Apply the unnumbered external handoff only after independent fabric validation.
Keep disk selection and generated cloud credentials explicit and separate from
this network-only manifest. Do not silently modify deployed snaps or charms.

After Kubernetes interface selection, inventory existing pod route MTUs. Initial
system pods can retain stale routes even though new pods are configured
correctly; the [tested lifecycle workaround](limitations.md) uses targeted
workload restarts. No custom Cilium MTU setting was needed in the two-node test.
