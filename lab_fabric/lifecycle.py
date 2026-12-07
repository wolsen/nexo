"""Coordinate guarded multi-host apply and underlay MTU verification."""

import json
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import probe, remote


def requests(hosts: dict, payloads: dict) -> tuple[dict, dict]:
    """Finish every dispatched host operation, retaining successes and failures.

    Args:
        hosts (dict): Selected host names mapped to SSH settings.
        payloads (dict): Host names mapped to root-agent requests.

    Returns:
        tuple[dict, dict]: Successful responses and error strings keyed by host.
    """
    results, errors = {}, {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {
            pool.submit(remote.agent, hosts[name], payload): name
            for name, payload in payloads.items()
        }
        for future in as_completed(futures):
            name = futures[future]
            try:
                results[name] = future.result()
            except (RuntimeError, OSError, ValueError) as error:
                errors[name] = str(error)
    return results, errors


def apply(topology: dict, plan: dict, targets: dict) -> dict:
    """Apply selected hosts, prove the requested underlay MTU, then commit.

    Failed prepare/probe steps roll back every new transaction. Host-local timers
    also recover unreachable hosts. Commit failures can leave a partially committed
    fabric; errors identify committed hosts and still-pending rollback failures.

    Args:
        topology (dict): Complete topology, including all destination peers.
        plan (dict): Compiled fabric plan with deterministic overlay MTUs.
        targets (dict): Hosts selected for changes and source-side verification.

    Returns:
        dict: Per-host commit/unchanged responses and directed MTU probe evidence.
    """
    fabric = topology["name"]
    seconds = max(300, 180 * ((len(targets) + 7) // 8) + 20 * len(topology["hosts"]))
    if seconds > 3600:
        raise ValueError("fabric exceeds the supported one-hour apply rollback window")
    payloads = {
        name: {"name": fabric, "operation": "preflight", "plan": plan["hosts"][name]}
        for name in targets
    }
    _, errors = requests(targets, payloads)
    if errors:
        raise RuntimeError(
            "underlay preflight failed before changes: "
            + json.dumps(errors, sort_keys=True)
        )
    tokens = {name: uuid.uuid4().hex for name in targets}
    for name, payload in payloads.items():
        payload.update(operation="apply", token=tokens[name], rollback_seconds=seconds)
    prepared, errors = requests(targets, payloads)
    # Include failed applies: a lost SSH response may conceal an armed transaction.
    pending = {name for name in targets if not prepared.get(name, {}).get("unchanged")}
    committed = {}
    try:
        if errors:
            raise RuntimeError(
                "host apply failed: " + json.dumps(errors, sort_keys=True)
            )
        size = topology.get("underlay_mtu", 9000)
        evidence = probe.pmtu(topology, size=size, hosts=targets)
        failed = {}
        for name in targets:
            peers = evidence.get(name, {})
            expected = [
                host["underlay_address"]
                for peer_name, host in topology["hosts"].items()
                if peer_name != name
            ]
            failed[name] = {
                peer: peers.get(peer, {"error": "missing probe evidence"})
                for peer in expected
                if peers.get(peer, {}).get("verified_ip_size") != size
            }
        failed = {name: peers for name, peers in failed.items() if peers}
        if failed:
            raise RuntimeError(
                f"underlay_mtu={size} verification failed; inspect loss/filtering or configure a lower underlay_mtu: "
                + json.dumps(failed, sort_keys=True)
            )
        # Each commit is a fresh SSH connection, with route and drift checks.
        responses, errors = requests(
            targets,
            {
                name: {"name": fabric, "operation": "commit", "token": tokens[name]}
                for name in pending
            },
        )
        committed.update(responses)
        pending.difference_update(responses)
        if errors:
            raise RuntimeError(
                "host commit failed: " + json.dumps(errors, sort_keys=True)
            )
        for name in targets:
            if name not in committed:
                committed[name] = prepared[name]
        return {
            name: dict(
                committed[name],
                underlay_probes=evidence[name],
                route_observations=prepared[name].get("route_observations", []),
            )
            for name in targets
        }
    except (RuntimeError, OSError, ValueError) as error:
        cleanup, cleanup_errors = requests(
            targets,
            {
                name: {"name": fabric, "operation": "rollback", "token": tokens[name]}
                for name in pending
            },
        )
        committed.update(
            {
                name: result
                for name, result in cleanup.items()
                if result.get("already_committed")
            }
        )
        raise RuntimeError(
            f"{error}; committed hosts: {sorted(committed)}; rollback failures (local timers remain armed): {cleanup_errors}"
        ) from error
