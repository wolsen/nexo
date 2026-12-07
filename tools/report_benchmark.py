#!/usr/bin/env python3
"""Export raw trial metrics and plot repeated offered-load measurements.

Cycles and CPU time are host-wide and include iperf and background processes.
Jitter is deliberately not labelled latency. No idle subtraction is performed.
"""

import argparse
import csv
import gzip
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean


def cpu_rows(snapshot):
    """Parse the first eight Linux CPU accounting fields.

    Args:
        snapshot (str): Complete /proc/stat text captured during a benchmark.

    Returns:
        dict[str, list[int]]: Aggregate cpu and per-core rows, in kernel clock ticks.
    """
    return {
        p[0]: list(map(int, p[1:9]))
        for line in snapshot.splitlines()
        if (p := line.split()) and p[0].startswith("cpu")
    }


def host_metrics(result):
    """Derive host-wide CPU utilization and optional perf totals.

    Uses the full measured interval, including startup; no idle subtraction or
    attribution to the fabric is performed.

    Args:
        result (dict[str, object]): One benchmark endpoint result with before/after counters and timestamps.

    Returns:
        dict[str, float | int]: Window seconds, core-equivalent utilization, busiest core and available counters.
    """
    before = cpu_rows(result["counters_before"]["stat"])
    after = cpu_rows(result["counters_after"]["stat"])
    hz = result["clock_ticks_per_second"]
    elapsed = result["ended_unix"] - result["started_unix"]
    delta = {
        key: [b - a for a, b in zip(before[key], value)]
        for key, value in after.items()
        if key in before
    }

    def busy(row):
        """Convert non-idle tick deltas to CPU seconds.

        Args:
            row (list[int]): Eight CPU accounting deltas from the enclosing host measurement.

        Returns:
            float: Busy CPU seconds using the captured clock-tick frequency; excludes idle/iowait.
        """
        return sum(row[i] for i in (0, 1, 2, 5, 6, 7)) / hz

    metrics = {
        "window_seconds": elapsed,
        "busy_core_equivalents": busy(delta["cpu"]) / elapsed,
        "user_core_equivalents": sum(delta["cpu"][i] for i in (0, 1)) / hz / elapsed,
        "kernel_core_equivalents": sum(delta["cpu"][i] for i in (2, 5, 6))
        / hz
        / elapsed,
        "softirq_core_equivalents": delta["cpu"][6] / hz / elapsed,
        "busiest_core_fraction": max(
            busy(v) / elapsed for k, v in delta.items() if k != "cpu"
        ),
    }
    for line in result.get("stderr", "").splitlines():
        fields = line.split(",")
        if len(fields) > 2 and fields[2] in ("cycles", "instructions"):
            try:
                metrics[fields[2]] = int(fields[0])
            except ValueError:
                pass
    return metrics


def rows(dataset):
    """Yield normalized metrics for completed benchmark trials.

    Args:
        dataset (dict[str, object]): Schema-1 benchmark JSON dataset.

    Returns:
        Iterator[dict[str, object]]: Trial metadata, throughput, UDP loss/jitter and host-wide CPU metrics.
    """
    for trial in dataset["trials"]:
        if not trial["completed"]:
            continue
        end = trial["client"]["iperf"]["end"]
        received = end["sum_received"]
        row = {
            k: trial[k]
            for k in (
                "network",
                "protocol",
                "reverse",
                "payload_or_buffer_bytes",
                "rate_per_stream_bps",
                "streams",
                "repeat",
            )
        }
        row.update(
            sent_bps=end["sum_sent"]["bits_per_second"],
            received_bps=received["bits_per_second"],
            received_bytes=received["bytes"],
            received_seconds=received["seconds"],
        )
        if trial["protocol"] == "udp":
            packets = received["packets"] - received["lost_packets"]
            row.update(
                received_packets=packets,
                received_pps=packets / received["seconds"],
                loss_percent=received["lost_percent"],
                jitter_ms=received["jitter_ms"],
            )
        for side in ("client", "server"):
            metrics = host_metrics(trial[side])
            row.update({side + "_" + k: v for k, v in metrics.items()})
            if metrics.get("cycles") is not None and received["bytes"]:
                row[side + "_host_cycles_per_delivered_byte"] = (
                    metrics["cycles"] / received["bytes"]
                )
                if row.get("received_packets"):
                    row[side + "_host_cycles_per_delivered_packet"] = (
                        metrics["cycles"] / row["received_packets"]
                    )
        yield row


def main():
    """Export benchmark CSV and optional UDP plots from command-line paths.

    Reads sys.argv and writes reports or diagnostics; accepts no Python arguments.

    Returns:
        None: Results are written to stdout and/or the requested report files.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument(
        "--output", type=Path, required=True, help="output filename stem"
    )
    parser.add_argument("--plot", action="store_true", help="requires matplotlib")
    args = parser.parse_args()
    opener = gzip.open if args.dataset.suffix == ".gz" else open
    with opener(args.dataset, "rt") as stream:
        data = list(rows(json.load(stream)))
    if not data:
        parser.error("no completed trials")
    columns = sorted(set().union(*(row.keys() for row in data)))
    with args.output.with_suffix(".csv").open("w") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        writer.writerows(data)
    if not args.plot:
        return
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    udp = [r for r in data if r["protocol"] == "udp"]
    if not udp:
        parser.error("offered-load plots require UDP trials")
    sizes = sorted({r["payload_or_buffer_bytes"] for r in udp})
    metrics = [
        ("received_bps", "Received Mbit/s", 1e6),
        ("received_pps", "Received packets/s", 1),
        ("loss_percent", "Packet loss (%)", 1),
        ("client_busy_core_equivalents", "Client busy cores (host-wide)", 1),
        ("server_busy_core_equivalents", "Server busy cores (host-wide)", 1),
    ]
    fig, axes = plt.subplots(
        len(metrics), len(sizes), figsize=(max(10, 7 * len(sizes)), 16), squeeze=False
    )
    for col, size in enumerate(sizes):
        for row, (metric, label, scale) in enumerate(metrics):
            ax = axes[row][col]
            groups = defaultdict(lambda: defaultdict(list))
            for sample in udp:
                if sample["payload_or_buffer_bytes"] == size:
                    group = f"{sample['network']}, P={sample['streams']}, reverse={sample['reverse']}"
                    offered = sample["rate_per_stream_bps"] * sample["streams"] / 1e6
                    groups[group][offered].append(sample[metric] / scale)
            for group, rates in sorted(groups.items()):
                xs = sorted(rates)
                ys = [mean(rates[x]) for x in xs]
                errors = [
                    [ys[i] - min(rates[x]) for i, x in enumerate(xs)],
                    [max(rates[x]) - ys[i] for i, x in enumerate(xs)],
                ]
                ax.errorbar(xs, ys, yerr=errors, marker="o", capsize=3, label=group)
            ax.set(
                xlabel="Requested payload Mbit/s",
                ylabel=label,
                xscale="log",
                title=f"{size}-byte UDP payload",
            )
            ax.set_ylim(bottom=0)
            ax.ticklabel_format(axis="y", style="plain", useOffset=False)
            ax.grid(alpha=0.3)
            if row == 0:
                ax.legend(fontsize=8)
    fig.suptitle(
        "Preliminary matched-host measurements — mean and observed min/max\nHost-wide CPU includes traffic generator and background work; no idle subtraction",
        fontsize=11,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    fig.savefig(args.output.with_suffix(".png"), dpi=160)
    fig.savefig(args.output.with_suffix(".pdf"))


if __name__ == "__main__":
    main()
