# ADR 005: Evaluate native data and storage paths

Status: proposed; source-supported candidate, not runtime verified.

The manual provider maps all spaces to management. However, the published
hypervisor charm defaults its OVN endpoint to the default-route address when
use-data-binding is false. The published MicroCeph charm accepts explicit public
and cluster subnet lists before bootstrap. These existing paths may allow a
management overlay plus native Geneve/Ceph without product patches.

Prefer testing those paths to forcing all payload traffic through VXLAN.
Verify OVS encap IP, Ceph config/address selection and packet sources, then
repeat after reconciliation. If defaults/configuration fail, use an overlay
baseline and record the exact limitation. Do not silently set snap options that
charms overwrite. Separate logical roles on one NIC are not physical isolation.
