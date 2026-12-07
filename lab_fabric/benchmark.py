"""Sequential, repeatable iperf trials with raw host CPU/network counters.

This is a measurement harness, not a claim of complete performance coverage.
"""

import base64
import concurrent.futures
import datetime
import gzip
import itertools
import json
import uuid

from .remote import command

# Both server and client collect host-wide counters. They include background work;
# iperf's process CPU percentages must not be mistaken for fabric CPU overhead.
RUN = r'''import base64, gzip, json, os, subprocess, sys, time
from pathlib import Path

req = json.load(sys.stdin)


def counters():
    """Snapshot available host-wide CPU and network accounting files.

    Returns:
        dict[str, str | dict]: /proc text keyed by relative path; read failures have an error field.
    """
    result = {}
    for name in [
        "stat",
        "softirqs",
        "net/dev",
        "net/snmp",
        "net/netstat",
        "interrupts",
    ]:
        try:
            result[name] = Path("/proc/" + name).read_text()
        except OSError as e:
            result[name] = {"error": str(e)}
    return result


def listening():
    """Check whether the exact requested benchmark endpoint is listening.

    Returns:
        bool: Whether ss reports a TCP listener at req listen_address and port.
    """
    p = subprocess.run(
        ["ss", "-H", "-lnt", "sport = :" + str(req["port"])],
        capture_output=True,
        text=True,
        check=True,
    )
    return any(
        len(parts := line.split()) > 3
        and parts[3].rsplit(":", 1)[0].strip("[]") == req["listen_address"]
        for line in p.stdout.splitlines()
    )


if req.get("ready_file") and listening():
    raise RuntimeError("benchmark endpoint already has a listener")
before = counters()
start = time.time()
argv = req["command"]
if req.get("perf"):
    argv = [
        "sudo",
        "-n",
        "perf",
        "stat",
        "-a",
        "-x",
        ",",
        "-e",
        "cycles,instructions",
        "--",
    ] + argv
p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
marker = Path(req["ready_file"]) if req.get("ready_file") else None
created_marker = False
try:
    if marker:
        for _ in range(100):
            if p.poll() is not None:
                break
            if listening():
                fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                os.close(fd)
                created_marker = True
                break
            time.sleep(0.1)
    stdout, stderr = p.communicate(timeout=req["timeout"])
except subprocess.TimeoutExpired:
    p.kill()
    stdout, stderr = p.communicate()
    raise
finally:
    if created_marker:
        marker.unlink(missing_ok=True)
try:
    output = json.loads(stdout)
except ValueError:
    output = stdout
result = {
    "started_unix": start,
    "ended_unix": time.time(),
    "returncode": p.returncode,
    "iperf": output,
    "stderr": stderr,
    "perf_enabled": req.get("perf", False),
    "clock_ticks_per_second": os.sysconf("SC_CLK_TCK"),
    "counters_before": before,
    "counters_after": counters(),
}
print(base64.b64encode(gzip.compress(json.dumps(result).encode())).decode())
'''


def run(
    topology,
    plan,
    *,
    source,
    target,
    networks,
    duration=10,
    repeats=3,
    protocol="udp",
    rates=(1000000,),
    sizes=(1200,),
    streams=(1,),
    reverse=False,
    port=25003,
    output=None,
    perf=False,
):
    """Run sequential iperf trials with synchronized listener startup and host counters.

    Host-wide counters include background work. This does not change offloads.

    Raises:
        ValueError: Host selection or numeric parameters are invalid.
        RuntimeError: Remote execution or an iperf trial fails; completed trial output is retained.

    Args:
        topology (dict[str, object]): Parsed version-1 topology; see docs/command-reference.md for fields.
        plan (dict[str, object]): Compiled fabric plan from compile_topology, with per-host networks and files.
        source (str): Source topology host name.
        target (str): Distinct destination topology host name.
        networks (list[str]): underlay or named networks with numbered membership on both hosts.
        duration (int): Traffic duration per trial in seconds, from 1 to 3600.
        repeats (int): Repetitions per parameter combination, from 1 to 100.
        protocol (str): udp or tcp (the CLI constrains accepted values).
        rates (list[int] | tuple[int, ...]): Positive UDP offered bit rates per stream; ignored by TCP.
        sizes (list[int] | tuple[int, ...]): UDP payload or TCP write-buffer bytes, from 1 to 65507.
        streams (list[int] | tuple[int, ...]): Parallel streams per trial, each from 1 to 128.
        reverse (bool): Ask iperf to send data from target back to source.
        port (int): Target listener port, from 1024 to 65535.
        output (pathlib.Path | None): JSON destination overwritten after each finished trial.
        perf (bool): Collect host-wide cycles/instructions through sudo perf on both endpoints.

    Returns:
        dict[str, object]: Schema-1 dataset containing raw client/server results and completion flags.
    """
    if (
        source == target
        or source not in topology["hosts"]
        or target not in topology["hosts"]
    ):
        raise ValueError("benchmark requires two distinct topology hosts")
    if (
        not 1 <= duration <= 3600
        or not 1 <= repeats <= 100
        or not 1024 <= port <= 65535
    ):
        raise ValueError("invalid duration, repeats or port")
    if (
        any(x <= 0 for x in rates)
        or any(not 1 <= x <= 65507 for x in sizes)
        or any(not 1 <= x <= 128 for x in streams)
    ):
        raise ValueError("invalid rates, sizes or stream counts")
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
    dataset = {
        "schema": 1,
        "started_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "source": source,
        "target": target,
        "topology_digest": plan["digest"],
        "trials": [],
        "limitations": [
            "Host-wide CPU counters include background work.",
            "Perf counts are host-wide when enabled; no task-level cycles attribution or tail-latency sampling.",
            "UDP rate is per stream, not the aggregate offered rate.",
            "No offload or physical interface settings are changed.",
        ],
    }
    source_host = topology["hosts"][source]
    target_host = topology["hosts"][target]

    def invoke(host, argv, timeout, **extra):
        """Run and decode one compressed remote iperf/counter measurement.

        Args:
            host (dict[str, object]): Host settings containing underlay_address and optional ssh_address/ssh_user.
            argv (list[str]): Remote traffic-generator command.
            timeout (int): Remote process timeout in seconds; SSH receives an additional 20 seconds.
            extra (object): Named JSON options for listener readiness: ready_file, port and listen_address.

        Returns:
            dict[str, object]: Decoded iperf result, host counters, timestamps and stderr.
        """
        encoded = command(
            host,
            ["python3", "-c", RUN],
            data=json.dumps(
                {"command": argv, "timeout": timeout, "perf": perf, **extra}
            ),
            timeout=timeout + 20,
        )
        return json.loads(gzip.decompress(base64.b64decode(encoded)))

    for (name, src, dst), size, rate, count, repeat in itertools.product(
        paths, sizes, rates, streams, range(repeats)
    ):
        server = [
            "timeout",
            str(duration + 20),
            "iperf3",
            "-s",
            "-1",
            "-B",
            dst,
            "-p",
            str(port),
            "-J",
        ]
        client = [
            "timeout",
            str(duration + 10),
            "iperf3",
            "-c",
            dst,
            "-B",
            src,
            "-p",
            str(port),
            "-t",
            str(duration),
            "-P",
            str(count),
            "-J",
        ]
        if protocol == "udp":
            client += ["-u", "-b", str(rate), "-l", str(size)]
        else:
            client += ["-l", str(size)]
        if reverse:
            client += ["-R"]
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            ready_file = "/tmp/lab-fabric-iperf-" + uuid.uuid4().hex
            receiver = pool.submit(
                invoke,
                target_host,
                server,
                duration + 25,
                ready_file=ready_file,
                port=port,
                listen_address=dst,
            )
            wait_ready = r"""import sys, time
from pathlib import Path

p = Path(sys.argv[1])
deadline = time.monotonic() + 20
while not p.exists() and time.monotonic() < deadline:
    time.sleep(0.1)
if not p.exists():
    raise RuntimeError("benchmark server did not become ready")
"""
            try:
                command(
                    target_host, ["python3", "-c", wait_ready, ready_file], timeout=35
                )
                sender = invoke(source_host, client, duration + 15)
            finally:
                received = receiver.result()
        trial = {
            "network": name,
            "source_address": src,
            "target_address": dst,
            "protocol": protocol,
            "reverse": reverse,
            "payload_or_buffer_bytes": size,
            "rate_per_stream_bps": rate if protocol == "udp" else None,
            "streams": count,
            "repeat": repeat + 1,
            "client": sender,
            "server": received,
        }
        trial["completed"] = (
            sender["returncode"] == 0
            and received["returncode"] == 0
            and isinstance(sender["iperf"], dict)
            and not sender["iperf"].get("error")
            and isinstance(received["iperf"], dict)
            and not received["iperf"].get("error")
        )
        dataset["trials"].append(trial)
        if output:
            output.write_text(json.dumps(dataset, indent=2) + "\n")
        if not trial["completed"]:
            raise RuntimeError("benchmark trial failed; partial dataset retained")
    return dataset
