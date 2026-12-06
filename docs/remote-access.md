# Optional routed workstation access

WireGuard is optional and disabled unless explicitly enabled. Normal fabric
planning, apply, validation, benchmarking and teardown do not require a
workstation tunnel or the WireGuard command-line tools. Users can log into the
test node to run CLI and functional tests.

Opt into WireGuard when direct workstation access is useful, especially for
browser testing of Horizon or other lab endpoints. A targeted SSH local port
forward can also serve a single endpoint; WireGuard is convenient when the
browser needs several endpoints or direct floating-IP access. Neither access
method is required for inter-node connectivity. The test node reaches management
VIPs and floating IPs through its own fabric interfaces. WireGuard provides
workstation ingress only; it is not the external network's Internet egress
configuration. Any external routing/NAT must be configured independently.

The gateway is a reserved lab node. The current deployment uses gadomski for
optional workstation access and ziptoad as the test/external node. Inter-node VXLAN traffic does not enter
WireGuard. The current implementation supports selected IPv4 overlay networks,
one workstation peer, and scoped SNAT to gateway fabric addresses. SNAT provides
return routing without modifying cloud-node routes, but hides the workstation
source. It does not route a workstation default through the lab.

## Prepare and activate the gateway

Omit `remote_access` for the default fabric-only setup. To opt in, set
`remote_access.enabled: true` as in `examples/reserved-remote-access.yaml`, then run:

```sh
python3 -m lab_fabric wireguard-prepare examples/reserved-remote-access.yaml
python3 -m lab_fabric wireguard-apply examples/reserved-remote-access.yaml
python3 -m lab_fabric wireguard-status examples/reserved-remote-access.yaml
```

Preparation writes the workstation private key and configuration beneath
`.private/wireguard/<fabric>/`, with restricted permissions. The gateway key is
generated on the gateway in `/var/lib/lab-fabric/<fabric>/wireguard/`; it never
leaves that host. Public metadata can be recorded in evidence; private files
must not be copied into reports or Git.

Gateway apply creates its own wg-quick unit, firewall table and forwarding
service. It records previous IPv4 forwarding state and file hashes. Conflicting
resources are rejected. Handshake status does not expose private keys.

## Activate the workstation

Run `sudo wg-quick up <absolute-workstation-config-path>` in a terminal with
administrative rights, using the path returned by preparation. Then check:

```sh
sudo wg show lfwgsunbeam latest-handshakes
ping -c 3 10.231.254.1
ping -c 3 10.231.100.11
ping -c 3 10.231.106.15
```

These addresses and interface name are from the current lab example. Substitute
the prepared values for other reservations. This execution environment retains
no-new-privileges, so workstation activation must run outside it. This workstation uses MTU 1280 after a size sweep: 1280-byte packets passed,
whereas all tested packets of 1308 bytes and above failed. The initial 1380
setting was unsuitable. This is a verified working size, not an exact path-MTU
measurement. Measure subsequent workstation paths independently.

## Remove access

Setting `enabled: false` does not silently remove a running gateway. Explicitly
bring down the workstation interface first with `sudo wg-quick down` and the
same configuration path. Then run:

```sh
python3 -m lab_fabric wireguard-destroy examples/reserved-remote-access.yaml
```

Destroy stops the owned services, deletes owned network configuration and table,
and restores recorded IPv4 forwarding state. Use an exclusive test-node gateway;
that restoration assumes no other administrator has repurposed forwarding in
the meantime. Private keys are retained for deliberate reuse and can be removed
separately. The fabric refuses teardown while an owned gateway remains installed.

Optional workstation L2 access via VXLAN-over-WireGuard is not implemented or
validated. Authenticated dashboard interaction remains pending.

Initial ingress checks returned HTTP 404 from the advertised Traefik VIPs
`10.231.100.103`–`10.231.100.105` from both ziptoad and the workstation. This
confirms HTTP transport to the ingress services; API authentication and Horizon
page access still require the cloud services to finish deployment. Evidence:
`evidence/initial-ingress-http-access.json`.

Horizon subsequently became active. Both paths loaded its login page at
`http://10.231.100.105/openstack-horizon` (HTTP 200) and six CSS/JavaScript
assets, including a 1,757,971-byte bundle. Asset hashes matched between the test
node and workstation. This verifies anonymous dashboard delivery over the
1280-byte WireGuard path, not authenticated browser interaction. See
`evidence/horizon-login-page-access.json`.

Authenticated workstation API access also passed: Keystone returned HTTP 201,
then the service-list request returned HTTP 200 with nine services. Issued tokens
and credentials are not included in `evidence/workstation-authenticated-api.json`.
