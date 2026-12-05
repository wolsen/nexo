# ADR 006: Terminate remote access at the test node

Status: proposed; WireGuard reachability and return paths untested.

Use routed WireGuard to the independent test node and advertise only selected
lab CIDRs to the workstation. Direct inter-node VXLAN must remain unencrypted
and must function without the workstation. A full-tunnel workstation route or
central encrypted fabric would confound measurements and is rejected.

Prefer explicit return routing; evaluate narrowly scoped SNAT where adding
return routes is inconvenient. SNAT hides workstation sources. Floating-IP
networks need the test node as external gateway or another explicit return path.
Keep keys in root-only excluded files. Optional VXLAN-over-WireGuard adds L2
membership only for selected tests; account for its extra MTU cost and BUM load.
