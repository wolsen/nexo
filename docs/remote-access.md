# Access lab services through the test node

Use SSH for CLI work on the test node. Use sshuttle on your workstation for
browser/API access to lab subnets reachable from that node. Nexo manages the
fabric; workstation access is a separate process.

## Prepare access

Use the current reservation's administration address or an SSH alias for it.
Confirm SSH works and that the test node can reach the desired service:

```sh
ssh ubuntu@test-node
curl -I http://LAB_HORIZON_VIP/openstack-horizon
exit
```

Replace the hostname and URL with your reservation's values. Install sshuttle
on the workstation using uv:

```sh
uv tool install sshuttle
```

The current sshuttle release requires Python 3.10+ locally and remotely, plus
local sudo/root access for its firewall rules. The remote SSH user does not
need sudo. The Linux default NAT method requires iptables; the nft method uses
nftables. See the [upstream requirements](https://sshuttle.readthedocs.io/en/latest/requirements.html).

## Open the browser connection

From your normal workstation account, run:

```sh
sshuttle -r ubuntu@test-node 10.231.100.0/24 10.231.106.0/24
```

Replace both example CIDRs with the management/API and external networks you
need. Keep the process running and accept its local sudo prompt if requested.
Use your usual SSH configuration for identity files or a jump host. Avoid `0/0`
when only lab access is needed. If a jump host lies inside a selected subnet,
exclude its address with `-x JUMP_HOST_IP`.

Open the deployment's advertised Horizon URL and API endpoints directly in your
browser or client. Connections originate from the test node, so it must already
reach those destinations. This does not configure VM Internet egress.

If lab endpoint hostnames require remote DNS, add `--dns` only when the test
node's resolver can resolve them. DNS forwarding is broader than the selected
TCP subnets. See the [sshuttle command reference](https://sshuttle.readthedocs.io/en/latest/manpage.html)
and [SSH configuration guidance](https://github.com/sshuttle/sshuttle/blob/master/docs/usage.rst).

## Verify and stop

Use an HTTP request or API authentication to check access. Common NAT/nft
backends proxy TCP and DNS; this is not a layer-2 tunnel, and ping or general UDP
is not a suitable acceptance check. Run fabric PMTU, UDP and performance tests
on the lab hosts through Nexo.

Stop sshuttle with Ctrl-C before releasing the Testflinger reservation. After a
reservation expires, provision a new test node and update the SSH destination;
old addresses and host keys cannot be assumed to identify the same machine.

## Existing checkouts

Remove the former top-level `remote_access` section from topology files. Nexo
rejects that field with a migration message. The former WireGuard commands,
gateway agent and key generation are removed. Previously activated workstation
interfaces need to be brought down using their saved configuration before those
files are deleted; removing Python code does not remove an active OS interface.
Historical measurements remain in the lab-results ledger.

The documented sshuttle workflow has not been tested against a new Sunbeam
reservation; the original reservation has expired.
