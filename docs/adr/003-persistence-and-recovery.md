# ADR 003: Netplan plus networkd FDB drop-ins and timed recovery

Status: proposed; syntax verified locally, runtime/reboot tests pending.

Netplan supports the required VXLAN and Linux bridge objects, but its documented
VXLAN schema does not express a list of flood destinations. systemd-networkd
supports repeated BridgeFDB sections with remote destination addresses. Prefer
that small declarative addition over a daemon or periodic command runner.
Generated files use exact ownership records; no physical NIC definitions or
global renderer setting are introduced. Existing Netplan content is preserved.

A host-local systemd timer restores the previous owned files and removes only
newly introduced links if SSH confirmation does not arrive. This avoids making
recovery depend on the workstation. Unit tests cover file restoration and stale
transaction rejection. A connection-loss experiment, reboot during transaction,
Netplan apply and networkd restart are still required. A persistent recovery service also checks the pending transaction journal at
boot, because the transient timer does not survive reboot. This recovery path
is implemented but still needs a live reboot-during-transaction test.

Alternative: Netplan plus idempotent FDB service if repeated static MAC entries
prove unreliable. Do not select it without testing the declarative approach.
