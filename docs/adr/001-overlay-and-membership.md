# ADR 001: Evaluate kernel VXLAN with static membership

Status: proposed; forwarding and performance experiments pending.

The lab offers routed connectivity without guaranteed shared L2. Sunbeam join
address matching and L2 VIP/provider traffic motivate a common broadcast domain.
The source review found explicit virtual-interface configuration paths, so no
product-specific overlay implementation is necessary at this stage.

Candidates: kernel VXLAN; static GRETAP mesh; an additional OVS/OVN or EVPN
control plane; a central bridge gateway. Test kernel VXLAN first because Linux
provides learning and multiple remote FDB destinations while retaining direct
host forwarding. GRETAP would need per-peer links and more loop-management
configuration. A new distributed control plane is disproportionate for four
hosts. Central forwarding conflicts with the required performance topology.

Proposed membership: full mesh, one all-zero FDB entry per remote network member,
plus learned MAC destinations. No multicast underlay or inter-node encryption.
Unknown-unicast/BUM replication scales quadratically across membership and must
be measured. A spoofed VTEP or overlapping VNI is a trust/isolation concern;
restrict UDP ingress to declared peers if the lab host firewall permits it.

Acceptance: captures must show BUM fanout, learned direct unicast, MAC mobility,
isolated VNIs and continued forwarding when the test node is offline. Until then
this remains a design hypothesis.
