# ADR 007: Measure matched native and overlay workloads

Status: accepted measurement plan; no benchmark results yet.

Compare routed native, direct VXLAN, bridge VXLAN, bridge+veth, and OVN on native
and overlay paths using the same host pair, traffic direction, offered load,
packet size, flow count and CPU placement. Record driver/firmware/kernel/CPU
and effective offloads for every series. Include repeated randomized runs,
warm-up and cooldown, small packets, bulk TCP, UDP loss, bidirectional and
concurrent-network traffic. Retain iperf3 JSON, mpstat, perf availability/results,
nstat, ethtool and counters; record unavailable metrics rather than inventing them.

Use at least five repetitions for primary comparisons. Plot distributions and
confidence intervals rather than a best run. Measure idle/background consumption
alongside loaded CPU, cycles/packet and cycles/byte, but do not subtract overhead
from application benchmarks to claim bare-metal equivalence. Compare offload
on/off only after recording which controls are mutable and actually effective.
Hardware differences, shared NIC bandwidth and nested encapsulation remain
limitations. Investigate significant differences using per-core/queue/capture
evidence before attributing a cause.
