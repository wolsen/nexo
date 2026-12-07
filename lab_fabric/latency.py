"""Repeatable ICMP RTT samples; no conversion to one-way or application latency."""

import datetime
import itertools
import json
import math
import random
import re

from .remote import command

RUN = r"""import json, os, subprocess, sys, time

req = json.load(sys.stdin)
start = time.time()
p = subprocess.run(
    req["argv"],
    capture_output=True,
    text=True,
    timeout=req["timeout"],
    env=dict(os.environ, LC_ALL="C"),
)
print(
    json.dumps(
        {
            "started_unix": start,
            "ended_unix": time.time(),
            "returncode": p.returncode,
            "stdout": p.stdout,
            "stderr": p.stderr,
        }
    )
)
"""


def summarize(raw):
    """Summarize exact ICMP RTT samples while retaining loss and upper bounds.

    Duplicate replies are excluded. Inequality samples are counted separately;
    missing statistics remain None rather than being reported as zero latency.

    Args:
        raw (str): English ping standard output (LC_ALL=C).

    Returns:
        dict[str, object]: Reply samples, packet counts, loss and nearest-rank RTT quantiles in ms.
    """
    replies = {}
    for line in raw.splitlines():
        match = re.search(r"icmp_seq=(\d+).*?time([=<])([\d.]+)\s*ms", line)
        if match and "DUP!" not in line:
            seq, comparison, value = match.groups()
            replies.setdefault(
                int(seq),
                {
                    "sequence": int(seq),
                    "milliseconds": float(value),
                    "comparison": comparison,
                },
            )
    samples = sorted(
        r["milliseconds"] for r in replies.values() if r["comparison"] == "="
    )
    counts = re.search(r"(\d+) packets transmitted, (\d+) (?:packets )?received", raw)
    transmitted, received = map(int, counts.groups()) if counts else (None, None)

    def percentile(p):
        """Select a nearest-rank quantile from the enclosing sorted exact samples.

        Args:
            p (float): Requested quantile fraction, from 0 through 1.

        Returns:
            float | None: RTT in milliseconds, or None when there are no exact samples.
        """
        return samples[max(0, math.ceil(p * len(samples)) - 1)] if samples else None

    return {
        "transmitted": transmitted,
        "received": received,
        "loss_percent": (
            100 * (transmitted - received) / transmitted if transmitted else None
        ),
        "exact_rtt_samples": len(samples),
        "upper_bound_samples": len(replies) - len(samples),
        "rtt_ms": {
            "min": min(samples) if samples else None,
            "median": percentile(0.5),
            "p95": percentile(0.95),
            "p99": percentile(0.99),
            "max": max(samples) if samples else None,
        },
        "replies": list(replies.values()),
    }


def run(
    topology,
    plan,
    *,
    source,
    target,
    networks,
    sizes=(56, 1200),
    count=1000,
    interval=0.02,
    repeats=5,
    seed=0,
    output=None,
):
    """Run randomized ICMP trials and retain partial results after each trial.

    ICMP round-trip time is not one-way or application latency. Remote ping errors
    remain in each trial; inspect them as well as packet loss.

    Args:
        topology (dict[str, object]): Parsed version-1 topology; see docs/command-reference.md for fields.
        plan (dict[str, object]): Compiled fabric plan from compile_topology, with per-host networks and files.
        source (str): Source topology host name.
        target (str): Distinct destination topology host name.
        networks (list[str]): underlay or named networks with numbered membership on both hosts.
        sizes (list[int] | tuple[int, ...]): ICMP payload lengths in bytes, excluding IP/ICMP headers.
        count (int): Requested packets per trial, from 1 to 10000.
        interval (float): Seconds between probes, from 0.002 to 10.
        repeats (int): Repetitions per path/size combination, from 1 to 100.
        seed (int): Local pseudorandom trial-order seed.
        output (pathlib.Path | None): JSON destination updated after each completed trial.

    Returns:
        dict[str, object]: Schema-1 RTT dataset with raw output, timing and summaries.
    """
    if (
        source == target
        or source not in topology["hosts"]
        or target not in topology["hosts"]
    ):
        raise ValueError("latency requires two distinct topology hosts")
    if (
        not 1 <= count <= 10000
        or not 0.002 <= interval <= 10
        or not 1 <= repeats <= 100
    ):
        raise ValueError("invalid latency count, interval or repeats")
    if not sizes or any(not 0 <= size <= 65507 for size in sizes):
        raise ValueError("invalid ICMP payload size")
    paths = []
    for name in networks:
        if name == "underlay":
            src = topology["hosts"][source]["underlay_address"]
            dst = topology["hosts"][target]["underlay_address"]
        else:
            src = plan["hosts"][source]["networks"].get(name, {}).get("address")
            dst = plan["hosts"][target]["networks"].get(name, {}).get("address")
        if not src or not dst:
            raise ValueError("both endpoints need numbered membership: " + name)
        paths.append((name, src, dst))
    if not paths:
        raise ValueError("at least one latency network is required")
    trials = list(itertools.product(paths, sizes, range(repeats)))
    random.Random(seed).shuffle(trials)
    dataset = {
        "schema": 1,
        "kind": "icmp-rtt",
        "source": source,
        "target": target,
        "started_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "topology_digest": plan["digest"],
        "shuffle_seed": seed,
        "trials": [],
        "limitations": [
            "ICMP round-trip latency is not one-way or application latency.",
            "Nearest-rank percentiles describe received exact samples only; loss is separate.",
            "Scheduling, ICMP handling and background workloads affect results.",
            "A p99 from a short run is not a reliable extreme-tail estimate.",
        ],
    }
    for (name, src, dst), size, repeat in trials:
        deadline = math.ceil(count * interval + 5)
        argv = [
            "ping",
            "-n",
            "-D",
            "-O",
            "-M",
            "do",
            "-I",
            src,
            "-c",
            str(count),
            "-i",
            str(interval),
            "-W",
            "2",
            "-w",
            str(deadline),
            "-s",
            str(size),
            dst,
        ]
        raw = json.loads(
            command(
                topology["hosts"][source],
                ["python3", "-c", RUN],
                data=json.dumps({"argv": argv, "timeout": deadline + 10}),
                timeout=deadline + 30,
            )
        )
        dataset["trials"].append(
            dict(
                network=name,
                source_address=src,
                target_address=dst,
                payload_bytes=size,
                requested_count=count,
                interval_seconds=interval,
                repeat=repeat,
                raw=raw,
                summary=summarize(raw["stdout"]),
            )
        )
        if output:
            output.write_text(json.dumps(dataset, indent=2) + "\n")
    return dataset
