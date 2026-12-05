# ADR 006: Optional workstation access through the test node

Status: accepted for the optional access design; cloud GUI and optional L2
validation remain pending.

## Problem and alternatives

CLI tests can run by logging into the test node. Browser testing is more
convenient when a workstation can directly reach Horizon and other lab endpoints.
Making a workstation tunnel mandatory would add setup unrelated to inter-node
fabric testing. Alternatives are test-node SSH alone, targeted SSH port forwards,
and routed WireGuard for selected networks.

## Decision and evidence

WireGuard is an explicitly enabled optional feature, following the user's
clarification. The default fabric configuration omits it. Setting
`remote_access.enabled: true` permits separate preparation and gateway commands;
normal fabric apply never activates it automatically. Turning the flag off does
not silently destroy an active tunnel; teardown is explicit.

The independent test node terminates WireGuard and advertises selected lab CIDRs.
Inter-node VXLAN remains unencrypted and independent of the workstation. The lab
uses scoped SNAT to gateway fabric addresses for the return path. Authenticated
SSH over management and external networks verified that translation. A measured
working workstation tunnel MTU of 1280 replaced an unsuccessful 1380 setting.
See the raw size sweep, packet captures and access checks in the lab-results
ledger. Controlled full-size UDP tests still observed occasional packet loss.

## Consequences and remaining limits

Users who only need CLI tests can use SSH to the test node. Targeted SSH forwards
remain an option for a single GUI endpoint; WireGuard is convenient for browser
workflows involving several endpoints or direct floating-IP access. It is not a
prerequisite for fabric functionality.

SNAT hides workstation sources. Keys remain in protected, excluded files.
The workstation requires a privileged activation step outside this execution
environment. Subsequent workstation paths need independent MTU measurements.
Horizon, OpenStack API and floating-IP access are not yet validated because the
cloud has not been deployed. VXLAN-over-WireGuard for optional L2 access remains
unimplemented and would require a separate MTU and broadcast-domain budget.
