# Sunbeam virtual lab network fabric

## Objective

Design, implement and validate a lightweight virtual network fabric that enables multi-node Sunbeam deployments on machines that do not share physical L2 connectivity.

The lab provides L3 connectivity between machines in the same datacenter, but L2 connectivity is generally limited to machines within the same rack. The machine reservation system does not provide a mechanism to guarantee that machines are allocated within the same rack.

Sunbeam currently requires L2 connectivity for certain aspects of the deployment, particularly control plane endpoint advertisement using MetalLB and Neutron external networks providing floating IP connectivity.

The intent is to work around these limitations using a virtual network fabric that is independent of Sunbeam. The resulting environment should be suitable for functional testing, lifecycle testing, failure scenario testing and performance characterization, with the overhead of the virtual network fabric understood and quantified.

## Requirements

- Support machines that have only a single physical network interface.
- Support machines distributed across multiple routed subnets.
- Provide L2 adjacency between participating machines without requiring changes to the physical network infrastructure.
- Support multiple independent logical networks.
- Minimize CPU utilization and networking overhead introduced by the fabric.
- Do not encrypt inter-node traffic.
- Avoid centralized forwarding of inter-node traffic.
- Preserve the existing physical network configuration, default routes and SSH connectivity.
- Support a separate test node that participates in the virtual networks but is not part of the Sunbeam deployment.
- Provide secure remote access from a Linux workstation to selected lab networks.
- Support both native underlay and virtual overlay networks within the same deployment.
- Make the environment reproducible and configurable so that it can be used with subsequent machine reservations.
- Do not introduce dependencies on the virtual lab fabric into Sunbeam itself.

The initial target is three Sunbeam nodes and one test node. The implementation should not be limited to this topology.

## Phase 1: Investigate Sunbeam networking

Before implementing the fabric, examine the current source code of the following repositories:

- https://github.com/canonical/snap-openstack
- https://github.com/canonical/snap-openstack-hypervisor
- https://github.com/canonical/snap-openstack-network-agents
- https://opendev.org/openstack/sunbeam-charms

Record the branches and commit hashes examined. Where behavior differs between the current development branch and the intended deployment channel, investigate the version that will actually be deployed.

Trace the networking configuration from the Sunbeam CLI and deployment manifest through the charms and into the snaps and underlying services.

Specifically investigate:

### Management and control plane networking

- Management CIDR selection during bootstrap and cluster join.
- Node address discovery and selection.
- How the manual provider discovers interfaces and subnets.
- How Juju spaces and network bindings are created and consumed.
- How sunbeamd and Juju select their addresses.
- How Kubernetes selects its node IP, API endpoint and CNI interfaces.
- How MetalLB selects interfaces for L2 advertisement.
- Whether Linux bridges, VXLAN interfaces, VLAN interfaces and veth interfaces are accepted.
- Whether any components implicitly select addresses based on the default route.
- Whether the management network can be placed on a virtual interface while the existing physical network retains the default route.

### Hypervisor networking

- How the hypervisor charm configures the snap-openstack-hypervisor snap.
- How `node.ip-address` and `network.ip-address` are determined.
- Whether OVN encapsulation endpoints can use the native routed network independently of the management network.
- Whether OVN tunnel endpoints can reside in different routed subnets.
- How OVS and MicroOVN are configured.
- How network MTUs are discovered, configured and propagated.

### External networking

Examine the NIC discovery and bridge configuration logic in snap-openstack-network-agents.

Determine:

- Which interface types are accepted during automatic NIC discovery.
- Whether explicitly configured interfaces bypass discovery filtering.
- Whether explicit bridge mappings can reference VXLAN or veth interfaces.
- Whether VLAN interfaces are accepted when their parent is a virtual device.
- Whether bridge configuration moves IP addresses, routes or other configuration from the supplied interface.
- Whether the networking agent modifies persistent network configuration.
- How interface ownership and configuration are handled during service restarts, upgrades and reconciliation.

Investigate the following potential interface arrangements:

1. Attach a kernel VXLAN interface directly to an OVS provider bridge.
2. Attach a VXLAN interface to a Linux bridge and present a veth interface to Sunbeam.
3. Present a VLAN interface backed by a virtual network fabric.
4. Use another supported interface arrangement if the source investigation identifies a better approach.

Do not assume that an interface arrangement works simply because Linux or OVS supports it. Verify that Sunbeam and its associated charms and snaps accept and correctly manage it.

### Storage networking

Investigate how MicroCeph and the relevant charms determine the public and cluster network addresses.

Determine whether:

- Separate storage client and replication networks can be configured.
- These networks can use virtual interfaces.
- Native routed networks spanning multiple subnets can be used.
- Storage traffic can remain on the physical underlay while control plane traffic uses the virtual fabric.

### Investigation deliverable

Produce a report describing the relevant code paths, including repository, file, function and commit references.

For each networking requirement, identify whether it is:

- Supported without changes.
- Supported through existing configuration that is not exposed by Sunbeam.
- Possible through an external workaround.
- Blocked by a limitation in Sunbeam or one of its components.

Do not make product changes during this phase.

## Phase 2: Design the virtual network fabric

The initial design hypothesis is to use kernel VXLAN with static full-mesh VTEPs and Linux bridges where required.

Evaluate this approach against the findings from Phase 1. If another approach is more appropriate, document the rationale and supporting evidence.

The preferred design characteristics are:

- Kernel-based forwarding.
- Unencrypted inter-node traffic.
- Static VTEP membership.
- Head-end replication for broadcast, unknown unicast and multicast traffic.
- Normal MAC learning for known unicast traffic.
- Direct host-to-host forwarding.
- Independent VXLAN VNIs for separate L2 networks.
- No dependency on multicast support in the physical network.
- No additional distributed control plane.
- No additional OVS or OVN deployment underneath Sunbeam.

Use Netplan for persistent network configuration wherever possible. Where Netplan cannot express the required configuration, investigate the smallest additional mechanism necessary, such as a systemd-networkd drop-in or an idempotent systemd service.

Ensure that the configuration is restored after a reboot and remains correct following a Netplan apply or networking service restart.

### Logical networks

The implementation should support arbitrary logical networks, including:

| Network | Purpose |
|---|---|
| Management | Sunbeam, Juju and node management |
| Internal | Internal control plane endpoints |
| Public | Public control plane endpoints |
| Storage | Ceph client traffic |
| Storage cluster | Ceph replication and recovery traffic |
| Data | OVN encapsulation traffic |
| External | Neutron provider networks and floating IPs |

It should be possible to combine traffic groups onto a single logical network or separate them.

It should also be possible to use the native physical network for individual traffic groups. In particular, investigate keeping OVN encapsulation and Ceph traffic on the native network to avoid unnecessary encapsulation overhead.

Logical separation over a shared physical NIC should not be represented as physical bandwidth or failure-domain isolation.

### MTU

Determine the actual path MTU between all participating machines.

Account for:

- VXLAN encapsulation.
- IPv4 and IPv6 underlays where applicable.
- VLAN tagging.
- Nested OVN Geneve encapsulation.
- Kubernetes CNI encapsulation, where applicable.
- WireGuard and additional encapsulation for remote access.

Do not assume that the configured physical interface MTU represents the end-to-end path MTU.

Ensure that the resulting MTU is propagated appropriately into Sunbeam, Kubernetes and Neutron.

### Remote access

Use the test node as the remote access gateway.

Initially implement routed access over WireGuard from a Linux workstation to selected lab networks. This should provide access to:

- Sunbeam and Juju management interfaces.
- OpenStack API endpoints.
- Horizon.
- Instances through floating IPs.
- Other explicitly selected networks.

Ensure that return routing is handled correctly, and document any NAT required.

Additionally, investigate optional L2 access from the workstation using VXLAN over WireGuard. This should allow the workstation to participate in a selected broadcast domain when required for testing.

The workstation must not become a dependency for lab inter-node connectivity. Encryption must be limited to remote access traffic and must not affect inter-node performance measurements.

Do not expose WireGuard private keys in logs, reports or repository contents.

## Phase 3: Implement the provisioning tooling

Create a small, reusable provisioning tool for configuring the fabric across reserved lab machines.

The implementation should consume a declarative topology definition rather than hard-code machine names, addresses, interface names or network roles.

A possible configuration format is:

```yaml
hosts:
  node1:
    underlay_address: 192.168.10.11
    roles: [control, compute, storage]

  node2:
    underlay_address: 192.168.20.12
    roles: [control, compute, storage]

  node3:
    underlay_address: 192.168.30.13
    roles: [control, compute, storage]

  test:
    underlay_address: 192.168.40.14
    roles: [test, gateway]

networks:
  management:
    type: vxlan
    vni: 100
    cidr: 10.100.0.0/24

  internal:
    type: vxlan
    vni: 101
    cidr: 10.101.0.0/24

  storage:
    type: vxlan
    vni: 103
    cidr: 10.103.0.0/24

  data:
    type: underlay

  external:
    type: vxlan
    vni: 106
    cidr: 10.106.0.0/24

remote_access:
  type: wireguard
  gateway: test
  networks:
    - management
    - external
```

This is illustrative rather than a prescribed schema. Adjust it based on the investigation and implementation requirements.

The tooling should provide operations equivalent to:

```bash
lab-fabric plan topology.yaml
lab-fabric apply topology.yaml
lab-fabric status
lab-fabric validate
lab-fabric benchmark
lab-fabric destroy
```

The implementation should:

- Discover physical interfaces and underlay routes.
- Validate connectivity between VTEPs.
- Detect overlapping address ranges and interface naming conflicts.
- Allocate addresses deterministically, with support for explicit assignments.
- Reserve address ranges for VIPs, gateways and floating IPs.
- Support per-host network membership.
- Generate persistent network configuration.
- Configure VXLAN forwarding database entries.
- Generate the relevant Sunbeam deployment manifest and configuration inputs.
- Generate workstation remote access configuration.
- Be idempotent.
- Support dry-run operation.
- Detect configuration drift.
- Clean up only resources that it owns.
- Preserve existing network configuration.
- Provide meaningful error messages.

Implement automated rollback or another recovery mechanism for network configuration changes that could interrupt SSH connectivity.

Do not remove or modify the existing default route or physical interface configuration without explicit approval.

Avoid building an unnecessarily complicated orchestration framework. Prefer existing Linux networking mechanisms and standard tooling.

## Phase 4: Validate the fabric independently of Sunbeam

Validate the virtual network fabric before deploying OpenStack.

At a minimum, test:

- Unicast connectivity between all participating nodes.
- ARP resolution.
- Broadcast and multicast propagation.
- Unknown unicast flooding and subsequent MAC learning.
- Gratuitous ARP propagation.
- Movement of a virtual IP between nodes.
- Movement of a MAC address between nodes.
- Isolation between logical networks.
- Path MTU and fragmentation behavior.
- Connectivity following a host reboot.
- Connectivity following a networking service restart.
- Connectivity following a Netplan apply.
- Removal and re-addition of a participating host.
- Routed workstation access.
- Optional L2 workstation access.

Use packet captures and interface counters where appropriate to verify the actual forwarding behavior.

Verify that known unicast traffic is sent directly between hosts and is not forwarded through the test node.

## Phase 5: Deploy and validate Sunbeam

Start with the simplest configuration that addresses the lab limitations:

- A virtual management/control plane network.
- A virtual external network.
- Native underlay connectivity for other traffic groups wherever supported.

If Sunbeam does not support this combination, establish a working configuration using the virtual networks and document the limitation.

Deploy a three-node HA Sunbeam cluster.

Validate:

- Bootstrap and cluster join.
- Juju and Kubernetes cluster formation.
- Control plane endpoint connectivity.
- MetalLB VIP advertisement.
- Control plane VIP failover.
- OpenStack API access from the test node.
- OpenStack API access from the workstation.
- Instance creation.
- East-west instance connectivity across compute nodes.
- North-south instance connectivity.
- Floating IP allocation and connectivity.
- Floating IP connectivity following gateway failure.
- Live migration.
- Volume creation and attachment.
- Storage connectivity.
- Node reboot and recovery.
- Persistence of networking configuration.

Confirm which interfaces and source addresses are actually used by each service. Do not rely solely on the intended configuration.

After establishing the initial working deployment, expand the topology to include separate internal, public, storage, storage-cluster and data networks where supported.

Test the manual provider's ability to consume these networks.

If a limitation is encountered, identify the exact code path and configuration responsible. Investigate external workarounds before proposing changes to Sunbeam.

Any proposed product changes should be generally applicable and should not introduce awareness of this lab fabric into Sunbeam.

Do not silently patch deployed snaps or charms to make a test pass. Clearly distinguish unmodified product behavior from behavior requiring experimental changes.

## Phase 6: Performance characterization

Quantify the overhead introduced by the virtual network fabric.

The objective is not simply to demonstrate that the network works, but to understand how much of the available CPU and networking capacity is consumed by the fabric.

Compare at least the following configurations:

1. Native routed underlay.
2. Kernel VXLAN.
3. Kernel VXLAN with a Linux bridge.
4. Kernel VXLAN with a Linux bridge and veth handoff.
5. Any alternative interface arrangement required by Sunbeam.
6. OVN Geneve over the native underlay.
7. OVN Geneve over the VXLAN overlay.

Where applicable, compare configurations with hardware tunnel offloads enabled and disabled.

Characterize:

- TCP throughput.
- UDP throughput and packet loss.
- Packet rate.
- Latency, including tail latency.
- CPU utilization on transmitting and receiving hosts.
- CPU cycles per packet and per byte transferred.
- Softirq utilization.
- Per-core CPU distribution.
- NIC queue utilization.
- Retransmissions and drops.
- MTU sensitivity.
- Single-flow and multi-flow performance.
- Bidirectional traffic.
- Concurrent traffic across multiple logical networks.

Use a range of packet sizes, connection counts and offered loads. Include small-packet workloads as well as bulk transfers.

Investigate the available NIC offload capabilities using ethtool and establish which offloads are actually effective for each configuration.

Pay particular attention to nested encapsulation and whether it prevents effective segmentation, checksum or receive offload.

Use appropriate tooling, including iperf3, perf, mpstat, ethtool, nstat, interface counters and packet captures.

Record the hardware, NIC model, firmware, driver, kernel version, CPU topology, MTU and offload configuration for each test environment.

Use repeated measurements and report variability. Avoid drawing conclusions from a single benchmark run.

Where performance differences are significant, investigate the cause rather than simply reporting the difference.

Produce a machine-readable dataset and a report containing comparative curves showing throughput, packet rate, latency and CPU consumption as a function of offered load.

Do not subtract overlay overhead from application benchmarks and present the result as equivalent to bare-metal performance. Document the limitations of the environment.

## Phase 7: Network fault injection

Once the basic fabric and Sunbeam deployment have been validated, investigate providing controlled fault injection on individual logical networks.

Potential scenarios include:

- Increased latency.
- Packet loss.
- Bandwidth constraints.
- Packet reordering.
- Asymmetric connectivity.
- Network partitions between selected hosts.
- Loss of a logical network on an individual host.
- Loss of external network connectivity.
- Loss of storage network connectivity.

Prefer standard Linux mechanisms such as tc, netem and filtering rules.

Ensure that fault injection can be removed reliably and does not affect the physical management connection used to administer the machines.

This functionality should be usable independently of Sunbeam and potentially integrated into system integration testing in the future.

## Architectural decision records

Maintain ADRs for significant architectural decisions.

At a minimum, cover:

- Selection of the overlay technology.
- Static VTEP membership and forwarding model.
- Interface presentation and ownership boundary with Sunbeam.
- Persistent network configuration.
- MTU handling.
- Native versus overlay traffic placement.
- Remote workstation access.
- Performance measurement methodology.

Each ADR should describe the problem, alternatives considered, supporting evidence, decision, consequences and remaining limitations.

Do not write ADRs that merely justify decisions already made. Use the investigation and experimental results to inform the decisions.

## Deliverables

- Source-level investigation of Sunbeam networking.
- Architecture and design documentation.
- Architectural decision records.
- Reusable lab fabric provisioning tooling.
- Example topology definitions.
- Generated Sunbeam deployment configuration.
- Automated fabric validation tests.
- Sunbeam deployment and validation results.
- Performance characterization tooling.
- Raw benchmark datasets and comparative reports.
- Remote workstation configuration and instructions.
- Operational documentation, including recovery and teardown procedures.
- A list of identified Sunbeam limitations and proposed changes, where necessary.

## Acceptance criteria

The initial implementation is successful when:

- Three Sunbeam nodes in different routed subnets can form a working HA OpenStack deployment.
- Control plane VIPs and floating IPs function across the virtual fabric.
- The test node can exercise the deployed cloud.
- A workstation can securely access the deployed cloud.
- Multiple independent logical networks can be provisioned over a single physical NIC.
- Inter-node traffic does not require encryption or centralized forwarding.
- The fabric survives reboots and networking service restarts.
- The provisioning tooling can reproduce and remove the environment.
- The CPU, latency and throughput overhead of the fabric is measured and understood.
- Any limitations requiring changes to Sunbeam are supported by source-level and experimental evidence.

## Execution approach

Proceed incrementally. Establish a working baseline before adding complexity.

Do not assume the proposed architecture is correct. Use source investigation, small experiments and measured results to validate or revise it.

Where possible, use existing implementations and standard Linux facilities rather than writing new networking components.

Keep the implementation, test results and architectural decisions under version control.

Do not claim that a requirement has been satisfied without supporting evidence. Clearly distinguish between behavior verified in the lab, behavior established through source inspection and behavior that remains hypothetical.

If lab access, machine availability or permissions prevent an experiment from being performed, document the blocker and continue with work that can be completed independently.

Obtain approval before making changes to Sunbeam product repositories, performing destructive operations on existing deployments or modifying the physical lab networking infrastructure.