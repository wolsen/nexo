# ADR 007: Measure matched native and overlay workloads

Status: accepted measurement plan; diagnostic and preliminary trials exist,
but primary performance acceptance remains pending.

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

The first repeated series uses three repetitions as a preliminary survey, not
the five-repetition primary comparison specified above. It records host-wide
perf cycles/instructions and `/proc` snapshots. Counter transport is compressed
after measurement to avoid transferring several megabytes between trials.

Both hosts use iperf 3.16. A 1 Mbit/s native UDP sender consumed about one core.
The upstream [worker loop](https://github.com/esnet/iperf/blob/3.16/src/iperf_client_api.c#L51-L75)
repeatedly invokes [iperf_send_mt](https://github.com/esnet/iperf/blob/3.16/src/iperf_api.c#L1825-L1877),
which returns without sleeping when rate limiting prevents sending. This source
behavior is consistent with the observed user CPU load; it is not evidence of
VXLAN CPU overhead. Preserve raw user/system/softirq counters and label all
cycles-per-delivered-packet/byte ratios as whole-host workload measurements.
Server counter windows also include listener startup/wait time.

`tools/report_benchmark.py` exports CSV and optional matplotlib PNG/PDF curves
showing the mean and observed min/max. UDP jitter is retained in CSV but is not
labelled tail latency. There is no idle subtraction or bare-metal correction.

A high-speed overlay trial exposed a server startup race: the client began
0.258 seconds before the remote server process, despite a two-second local
delay. The failed sample is retained. The harness now waits for a unique
host-local readiness marker created only after the exact listening address
and port appear. It refuses an existing listener and removes its marker after
the server finishes. This replaces timing assumptions with an observed socket.
