# ADR 008: Prefer verified high-speed paths while retaining management access

Status: selected; live speed/route discovery and VTEP migration verified.
End-to-end capacity is measured separately.

The user requested a preference for links of at least 10 Gbit/s. Selecting the
reservation's default SSH address had placed all initial VTEPs on 1G paths,
although rebbi also had already-addressed 100G interfaces. Conversely,
jasperoid's 10G-capable port was actually negotiated at 1G. Advertised capability
and the administration address are therefore insufficient selection criteria.

Discovery ranks existing physical addresses using carrier, negotiated link
speed and source-specific routes to the configured peer addresses. The default
preference is 10,000 Mbit/s and is configurable. Unknown and slower speeds are
reported; they do not prevent functional use when faster paths are unavailable.
The recommendation requires every inspected peer route to leave through the
candidate interface. On rebbi, one 100G address routed through the other 100G
port, demonstrating why address ownership alone does not establish path choice.

Keep the original administration address in optional `ssh_address` and select
the validated VTEP address in `underlay_address`. Validate bidirectional traffic
and PMTU before applying. Existing VTEP-source changes remain explicit
recreation operations; discovery does not silently move running fabrics. No
physical address, route or offload is changed by speed selection.

Alternatives were always using the reservation's management IP, ranking by
advertised NIC capability, or changing physical configuration automatically.
The first wastes existing faster paths, the second misclassifies negotiated
links, and the third conflicts with the preservation requirement.

This approach does not guarantee routed-path bandwidth, automatically provision
unaddressed ports, or select bonds/VLANs. Source-specific route checks use the
configured peer address set; moving an entire group to a different network may
require another candidate topology and validation pass. Native Sunbeam traffic
that selects its own default-route address requires separate validation.
