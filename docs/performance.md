# Preliminary matched-host performance survey

This survey compares the routed underlay, direct kernel VXLAN (`external`),
and kernel VXLAN with a Linux bridge (`management`) on the same host pair.
It is not the complete performance acceptance report. Three ten-second trials
per combination use one flow, 128/1200-byte UDP payloads and requested rates of
1, 100 and 500 Mbit/s. Tests run sequentially in fixed order without CPU pinning.
No Sunbeam cluster workloads or node-preparation jobs ran during this survey;
existing OS, reservation and stock snap services remained active. Deployment
preparation is deferred until the survey finishes. Shared physical network
traffic is outside our control.

| Host | CPU | Active NIC | Link | Driver / firmware |
|---|---|---|---|---|
| blades (sender) | 2 × Xeon 6515P, 64 logical CPUs | ens13f0 | 1 Gbit/s full duplex | tg3 / 5719-v1.50, NCSI v1.5.61.0 |
| jasperoid (receiver) | 4 × Xeon Gold 6448H, 256 logical CPUs | ens14f0np0 | 1 Gbit/s full duplex | bnxt_en / 226.0.145.0, package 226.1.107.0 |

Both run kernel `6.8.0-155-generic`, Ubuntu 24.04 and iperf 3.16. Underlay MTU
is 1500 and overlay MTU is 1450. Full driver, offload, queue, route and CPU
metadata are retained in `evidence/*-benchmark-hardware.json`. Some unprivileged
ethtool queries reported a netlink permission warning while returning the link
settings; the raw stderr is retained. No physical offload settings were changed.

Host-wide perf cycles/instructions and `/proc` counter snapshots include the
traffic generator and background work. The server window includes listener
startup and waiting. CPU values are busy-core equivalents, not percentage of
all installed CPUs. User, kernel and softirq components are retained separately
in CSV. Cycles per delivered packet/byte are whole-host workload ratios, not
isolated fabric costs. The iperf 3.16 sender's rate-limited worker loop can use
about a core even at 1 Mbit/s; see [measurement ADR](adr/007-performance.md).

Requested rate, achieved sender rate and received rate must be distinguished.
UDP jitter is not tail latency. Mean/min/max error bars describe the observed
three trials and are not confidence intervals. Preliminary runs do not meet the
five-repetition, randomized primary comparison in the ADR. TCP, reverse and
bidirectional traffic, latency distributions, bridge/veth handoff, OVN native
versus nested encapsulation and controlled offload comparisons remain pending.

Generate CSV and plots from the retained JSON dataset (gzip is supported):

```sh
python3 tools/report_benchmark.py evidence/healthy-pair-udp.json.gz \
  --output evidence/healthy-pair-udp-summary --plot
```

Plot generation requires matplotlib; raw measurement and CSV export use the
standard library. There is no idle subtraction or correction of application
results to claim bare-metal equivalence.

## Observed results

All 54 trials completed. The table shows received payload throughput and
packet loss at the highest requested rate (500 Mbit/s), with three trials
per row. Values are mean [min, max].

| Path | Payload bytes | Received Mbit/s | Loss % |
|---|---:|---:|---:|
| underlay | 128 | 264.0666 [259.3779, 269.6458] | 7.8342 [5.8755, 9.3133] |
| underlay | 1200 | 499.9009 [499.8916, 499.9059] | 0.0000 [0.0000, 0.0000] |
| external | 128 | 260.7110 [258.8884, 264.1495] | 6.1897 [0.0090, 18.0534] |
| external | 1200 | 499.8848 [499.8805, 499.8909] | 0.0010 [0.0000, 0.0023] |
| management | 128 | 251.7602 [251.1244, 252.4223] | 0.3487 [0.1337, 0.6928] |
| management | 1200 | 499.8959 [499.8840, 499.9062] | 0.0000 [0.0000, 0.0000] |

The 128-byte workloads did not reach the requested sender rate, including
on the native path. These measurements therefore do not establish maximum
network capacity or isolated encapsulation overhead. Receiver host-wide CPU
varied substantially; further controlled measurements are needed before
attributing differences to the fabric.

![Preliminary throughput, packet-rate, loss and CPU curves](../evidence/healthy-pair-udp-summary.png)

Raw dataset: `evidence/healthy-pair-udp.json.gz`; derived per-trial metrics:
`evidence/healthy-pair-udp-summary.csv`. The interrupted transport diagnostic
retains two completed samples separately as `healthy-pair-udp-preliminary.json.gz`.

## Faster existing path: repeated TCP trials

Rebbi's existing 100G interface (`enp37s0f0`, Intel `ice` driver) and
ziptoad's 20G-reported interface (`eno5`, Cisco `enic` driver) were used.
These are negotiated/reported local link rates, not end-to-end guarantees.
The source retained its original management address for SSH. Three ten-second
trials used 32 KiB write buffers for each row below.

| Path | Streams | Received Gbit/s, mean [min, max] |
|---|---:|---:|
| underlay | 1 | 8.745 [8.733, 8.756] |
| underlay | 4 | 9.344 [9.100, 9.583] |
| management | 4 | 9.098 [8.940, 9.178] |
| external | 4 | 9.013 [8.914, 9.105] |

This confirms materially higher throughput than a 1G path, but does not prove
20G or 100G routed capacity. TCP retransmissions occurred and are retained in
the raw datasets. The original 1G survey uses different hardware and UDP;
it is not a matched performance comparison with this TCP series. No offload
changes or physical network configuration changes were made.

The first overlay attempt failed because its client started before the server;
`fast-pair-overlay-startup-failure.json.gz` retains that sample. The rerun uses
an explicit listener-readiness check. All six rerun trials completed. Counter
windows include server startup, SSH coordination and background activity; the
comparison above uses iperf's measured traffic interval. Hardware metadata are
in `rebbi-fast-hardware.json` and `ziptoad-fast-hardware.json`.

## Collect round-trip latency samples

The separate `latency` operation records each ICMP reply, raw ping output, loss
and nearest-rank median/p95/p99/max. It shuffles the path/size/repetition trial
order using a recorded seed and saves results after each trial:

```sh
python3 -m lab_fabric latency examples/sunbeam-baseline.yaml \
  --source ziptoad --target rebbi --networks underlay management \
  --sizes 56 1200 --count 1000 --interval 0.02 --repeats 5 --seed 42 \
  --output evidence/latency.json
```

Sizes are ICMP payload bytes. Probes require numbered endpoints; the cloud
external interface is unnumbered after handoff. DF probes do not silently
fragment oversized packets. Reverse comparisons swap source and target.
Measurements include host scheduling and ICMP processing and are not one-way
or application latency. Quantiles exclude lost packets and inequality-only RTT
reports; loss and such upper-bound samples are recorded separately. A short
smoke run is not sufficient evidence for an extreme-tail claim. Record whether
cloud/background workloads were running when comparing datasets.
