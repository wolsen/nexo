# ADR 006: Workstation access through SSH and sshuttle

Status: accepted; supersedes the optional WireGuard implementation.

## Context

CLI work can run on the test node over SSH. Browser/API testing needs access to
several lab endpoints, but a separately managed gateway tunnel adds keys,
services, firewall state and teardown to an otherwise temporary reservation.

## Decision

Users log into the test node for CLI work and run sshuttle separately on their
workstation when browser/API access is needed. Scope sshuttle to explicit lab
subnets reachable from the test node. Nexo has no workstation tunnel commands,
access configuration, keys or gateway agent. The snap includes SSH client tools;
sshuttle is installed independently using uv.

## Consequences

The test node originates the proxied connections; remote services see its source
address. Local privilege is required for sshuttle firewall setup, while its
remote SSH account does not need sudo. TCP browser/API traffic is the intended
use. Fabric UDP, ICMP, MTU and throughput tests continue to run on lab hosts.
Inter-node forwarding never depends on the workstation session.

Stopping sshuttle ends workstation access. Reservation expiry also ends access;
a new reservation needs current addresses and SSH host verification. Historical
WireGuard results remain evidence of past experiments, not current functionality.
No new-reservation sshuttle acceptance test has yet been run.

See the [access guide](../remote-access.md) for commands and upstream references.
