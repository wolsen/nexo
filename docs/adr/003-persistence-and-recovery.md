# ADR 003: Netplan plus networkd FDB drop-ins and timed recovery

Status: selected for the baseline; ordinary reboot, Netplan apply and networkd
restart and reboot during an unconfirmed transaction verified.

Netplan supports the required VXLAN and Linux bridge objects, but its documented
VXLAN schema does not express a list of flood destinations. systemd-networkd
supports repeated BridgeFDB sections with remote destination addresses. Prefer
that small declarative addition over a daemon or periodic command runner.
Generated files use exact ownership records; no physical NIC definitions or
global renderer setting are introduced. Existing Netplan content is preserved.

A host-local systemd timer restores the previous owned files and removes only
newly introduced links if SSH confirmation does not arrive. This avoids making
recovery depend on the workstation. Unit tests cover file restoration and stale
transaction rejection. Withholding commit triggered live timed rollback and
removed the temporary fabric. Netplan apply, networkd restart and an ordinary
host reboot preserved the committed configuration. Abrupt connection loss and
reboot during an unconfirmed transaction are distinct recovery cases. A persistent
recovery service checks the pending transaction journal at boot, because the
transient timer does not survive reboot. The live rebbi test confirmed a new
boot ID, successful boot recovery service execution, removal of unconfirmed
files and interfaces, and preservation of the separate committed fabric with
no drift (`evidence/boot-rollback-result.json`).

Alternative: Netplan plus idempotent FDB service if repeated static MAC entries
prove unreliable. Do not select it without testing the declarative approach.

Membership testing found that networkd reload leaves obsolete static flood
entries behind. The apply agent therefore deletes the exact old-minus-new
destinations recorded in its ownership state; rollback deletes new-minus-old
destinations. It does not flush the FDB. Static boot configuration remains in
Netplan/networkd, with no additional forwarding daemon. Status reports extra
flood destinations as drift.
