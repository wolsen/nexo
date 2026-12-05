# ADR 002: Keep management outside product-owned OVS bridges

Status: accepted ownership rule; external handoff arrangement still proposed.

Source evidence in investigation.md shows that the hypervisor snap clears
provider bridge addresses and removes obsolete provider bridges. The standalone
network-agent snap has additional unmanaged-port protections, but the default
OVN provider uses the hypervisor path. Physical NIC/default-route preservation
therefore requires a strict ownership boundary.

The fabric owns only its prefixed kernel virtual devices and explicitly recorded
Netplan/networkd files. Sunbeam owns provider OVS bridges. Management addresses
live on a separate fabric Linux bridge. External handoff devices are unnumbered
on cloud nodes. No physical NIC is attached to a product bridge.

Alternatives: directly attach a disposable kernel VXLAN, or use a Linux bridge
and disposable veth peer. Both bypass discovery when manifest NIC mappings are
supplied. Start the direct-handoff experiment first; use veth only if measured
lifecycle behavior warrants the extra devices/forwarding stage. VLAN-on-virtual
is another source-accepted discovery candidate, but adds tagging complexity.

Consequences: teardown must refuse a handoff still enslaved to a product bridge.
A product refresh, Netplan apply, reboot and interface recreation need explicit
tests. Source acceptance does not yet establish datapath/lifecycle acceptance.
