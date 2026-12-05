# Prefer high-speed underlay paths

Run discovery before choosing VTEP addresses:

```sh
python3 -m lab_fabric discover examples/reserved-five.yaml --output evidence/discovery.json
```

Discovery inventories existing physical interfaces, carrier state, negotiated
link speed and global addresses. It ranks active interfaces by negotiated speed
and recommends the fastest address whose routes to every configured peer use
that interface. The default preference is at least **10,000 Mbit/s** (10 Gbit/s).
A slower path remains usable and is reported as a fallback; unknown speed does
not count as meeting the preference. Advertised hardware capability is not used
as negotiated speed.

Override the preference in a topology when needed:

```yaml
underlay_preferences:
  preferred_min_speed_mbps: 25000
hosts:
  node1:
    ssh_address: 192.0.2.10
    underlay_address: 198.51.100.10
```

`ssh_address` preserves an existing administration path while `underlay_address`
selects the fabric VTEP source. Omitting `ssh_address` uses the underlay address
for SSH, as before. Neither setting readdresses a physical interface or changes
its routes. A recommendation does not automatically migrate a running fabric.
Existing VTEP-source changes require deliberate teardown/recreation; ordinary
apply refuses them.

Route lookup is not a reachability test. Validate both directions and PMTU
before applying a new choice. Candidates on a separate high-speed network may
need coordinated peer-address selection: discovery checks the peer addresses
in the supplied topology. A high-speed NIC does not prove that the routed path
provides that bandwidth; measure achieved throughput. Current automatic ranking
covers addressed physical NICs, not bonds, VLANs or unaddressed ports. Those
remain explicit configuration choices.

Machine selection should prioritize candidates with suitable high-speed NICs,
then verify active links after reservation. Catalogue capability alone is
insufficient: the current jasperoid port supports 10G but negotiates at 1G.
Read-only discovery found an existing 100G addressed path on rebbi and a 20G
active link on ziptoad. Repeated four-flow TCP measurements reached 9.10–9.58
Gbit/s on the native path and 8.91–9.18 Gbit/s over VXLAN; see
[performance results](performance.md#faster-existing-path-repeated-tcp-trials).
These are measured results for this pair, not a link-capacity guarantee. Blades,
jasperoid and gadomski currently have only 1G addressed candidates.

This selects fabric underlay paths. Sunbeam services that independently choose
the physical default-route address still require separate placement validation.
