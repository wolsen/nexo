"""Verify jumbo planning, physical ownership, and coordinated recovery."""

import copy
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from lab_fabric import agent, lifecycle
from lab_fabric.plan import PlanError, compile_topology


class MTUPlanningTests(unittest.TestCase):
    """Exercise defaults and explicit budgets for both underlay families."""

    def test_defaults_overrides_and_ipv6(self) -> None:
        """Check automatic overhead subtraction and retained network overrides.

        Args:
            self (MTUPlanningTests): Test assertion context.

        Returns:
            None: Raises AssertionError on an incorrect interface MTU.
        """
        topology = yaml.safe_load(Path("examples/topology.yaml").read_text())
        topology.pop("underlay_mtu", None)
        for network in topology["networks"].values():
            network.pop("mtu", None)
            network.pop("underlay_pmtu", None)
        plan = compile_topology(topology)
        self.assertEqual(plan["hosts"]["node1"]["underlay_mtu"], 9000)
        self.assertEqual(plan["hosts"]["node1"]["networks"]["management"]["mtu"], 8950)
        topology["underlay_mtu"] = 1500
        self.assertEqual(
            compile_topology(topology)["hosts"]["node1"]["networks"]["management"][
                "mtu"
            ],
            1450,
        )
        topology["underlay_mtu"] = 9000
        for index, host in enumerate(topology["hosts"].values(), 1):
            host["underlay_address"] = f"2001:db8::{index}"
        self.assertEqual(
            compile_topology(topology)["hosts"]["node1"]["networks"]["management"][
                "mtu"
            ],
            8930,
        )
        topology["networks"]["management"].update(mtu=1400, underlay_pmtu=1500)
        self.assertEqual(
            compile_topology(topology)["hosts"]["node1"]["networks"]["management"][
                "mtu"
            ],
            1400,
        )
        for invalid in (True, "9000", 1279, 65536, None):
            with self.subTest(invalid=invalid):
                topology["underlay_mtu"] = invalid
                with self.assertRaises(PlanError):
                    compile_topology(topology)


class UnderlayOwnershipTests(unittest.TestCase):
    """Resolve physical MTU changes against isolated networkd fixtures."""

    def test_persistent_dropin_and_refusals(self) -> None:
        """Preserve the original MTU and reject unsupported or shared ownership.

        Args:
            self (UnderlayOwnershipTests): Test assertion context.

        Returns:
            None: Raises AssertionError on ownership or route validation errors.
        """
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "sys/eth0/device").mkdir(parents=True)
            network_file = root / "10-netplan-eth0.network"
            network_file.write_text("[Match]\nName=eth0\n[Network]\nDHCP=no\n")
            link = {
                "mtu": 1500,
                "min_mtu": 68,
                "max_mtu": 9000,
                "address": "aa:bb:cc:dd:ee:ff",
            }
            route = {"dev": "eth0"}
            plan = {
                "files": {},
                "underlay_address": "192.0.2.1",
                "underlay_mtu": 9000,
                "underlay_peers": ["198.51.100.2"],
            }

            def path(value: str) -> Path:
                """Redirect physical discovery and owned configuration paths.

                Args:
                    value (str): Requested absolute path.

                Returns:
                    Path: Temporary fixture path or the unchanged input path.
                """
                return {
                    "/sys/class/net": root / "sys",
                    "/etc/systemd/network": root / "etc",
                }.get(str(value), Path(value))

            def run(*command: str) -> subprocess.CompletedProcess:
                """Provide network inventory without issuing host commands.

                Args:
                    command (str): Executable and individual command arguments.

                Returns:
                    subprocess.CompletedProcess: Successful JSON command output.
                """
                if command[:3] == ("ip", "-j", "address"):
                    data = [{"ifname": "eth0", "addr_info": [{"local": "192.0.2.1"}]}]
                elif command[0] == "networkctl":
                    data = {"NetworkFile": str(network_file)}
                else:
                    data = [route]
                return subprocess.CompletedProcess(command, 0, json.dumps(data), "")

            with patch("lab_fabric.agent.Path", side_effect=path), patch(
                "lab_fabric.agent.links", return_value={"eth0": link}
            ), patch("lab_fabric.agent.run", side_effect=run):
                resolved = agent.prepare_underlay(plan, None, "test")
                self.assertEqual(plan["files"], {})
                self.assertEqual(resolved["underlay"]["original_mtu"], 1500)
                self.assertEqual(
                    list(resolved["files"].values()), ["[Link]\nMTUBytes=9000\n"]
                )
                link["mtu"] = 9000
                self.assertEqual(
                    agent.prepare_underlay(plan, resolved, "test"), resolved
                )
                route["dev"] = "eth1"
                with self.assertRaisesRegex(RuntimeError, "route"):
                    agent.prepare_underlay(plan, None, "test")
                route["dev"] = "eth0"
                link["max_mtu"] = 1500
                with self.assertRaisesRegex(RuntimeError, "driver"):
                    agent.prepare_underlay(plan, None, "test")
                link["max_mtu"] = 9000
                network_file.write_text("[Match]\nName=eth*\n")
                with self.assertRaisesRegex(RuntimeError, "dedicated"):
                    agent.prepare_underlay(plan, None, "test")
                network_file.write_text("[Match]\nName=eth0\n")
                conflict = Path(resolved["underlay"]["path"]).with_name(
                    "80-lab-fabric-other-mtu.conf"
                )
                conflict.parent.mkdir(parents=True)
                conflict.write_text("[Link]\nMTUBytes=9000\n")
                with self.assertRaisesRegex(RuntimeError, "another fabric"):
                    agent.prepare_underlay(plan, None, "test")

    def test_rollback_restores_previous_runtime_mtu(self) -> None:
        """Restore pre-update MTU rather than the original pre-install value.

        Args:
            self (UnderlayOwnershipTests): Test assertion context.

        Returns:
            None: Raises AssertionError if update recovery targets the wrong MTU.
        """
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            underlay = {"interface": "eth0", "mtu": 1500, "original_mtu": 1500}
            (root / "pending.json").write_text(
                json.dumps(
                    {
                        "token": "test",
                        "backup": {},
                        "created": [],
                        "plan": {"underlay": underlay},
                        "underlay_before": 9000,
                    }
                )
            )
            with patch("lab_fabric.agent.run"), patch(
                "lab_fabric.agent.generate"
            ), patch("lab_fabric.agent.set_underlay_mtu") as restore:
                agent.rollback(root, "test")
            restore.assert_called_once_with(underlay, 9000)
            self.assertFalse((root / "pending.json").exists())

    def test_restore_mtu_even_when_regeneration_fails(self) -> None:
        """Attempt the physical restore while retaining failed recovery state.

        Args:
            self (UnderlayOwnershipTests): Test assertion context.

        Returns:
            None: Raises AssertionError if Netplan failure prevents physical recovery.
        """
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            underlay = {"interface": "eth0", "mtu": 9000, "original_mtu": 1500}
            (root / "pending.json").write_text(
                json.dumps(
                    {
                        "token": "test",
                        "backup": {},
                        "created": [],
                        "plan": {"underlay": underlay},
                        "underlay_before": 1500,
                    }
                )
            )
            with patch(
                "lab_fabric.agent.generate", side_effect=RuntimeError("invalid Netplan")
            ), patch("lab_fabric.agent.set_underlay_mtu") as restore:
                with self.assertRaisesRegex(RuntimeError, "Netplan"):
                    agent.rollback(root, "test")
            restore.assert_called_once_with(underlay, 1500)
            self.assertTrue((root / "pending.json").exists())

    def test_underlay_runtime_drift(self) -> None:
        """Include physical MTU in installed-state convergence checks.

        Args:
            self (UnderlayOwnershipTests): Test assertion context.

        Returns:
            None: Raises AssertionError if a smaller physical MTU is ignored.
        """
        plan = {"networks": {}, "underlay": {"interface": "eth0", "mtu": 9000}}
        self.assertEqual(
            agent.network_drift(plan, {"eth0": {"mtu": 1500}}, [], []),
            ["underlay MTU eth0"],
        )
        self.assertEqual(agent.network_drift(plan, {"eth0": {"mtu": 9000}}, [], []), [])


class MTUApplyTests(unittest.TestCase):
    """Ensure no host commits before all requested probes pass."""

    def test_success_failure_and_lost_apply_response(self) -> None:
        """Exercise commit ordering and token-scoped cleanup of all changes.

        Args:
            self (MTUApplyTests): Test assertion context.

        Returns:
            None: Raises AssertionError if failure leaves an unhandled transaction.
        """
        topology = {
            "name": "test",
            "hosts": {
                "a": {"underlay_address": "192.0.2.1"},
                "b": {"underlay_address": "192.0.2.2"},
            },
        }
        plan = {"hosts": {"a": {}, "b": {}}}
        for failure in (None, "probe", "missing", "apply", "preflight"):
            events = []
            verified = {"value": False}

            def operation(host: dict, request: dict) -> dict:
                """Record lifecycle operations and inject the selected failure.

                Args:
                    host (dict): Simulated source host connection settings.
                    request (dict): Agent operation and transaction metadata.

                Returns:
                    dict: Simulated result; raises on the selected failed operation.
                """
                op = request["operation"]
                events.append((host["underlay_address"], op, copy.deepcopy(request)))
                if op == failure and host["underlay_address"] == "192.0.2.2":
                    raise RuntimeError("lost response")
                if op == "commit":
                    self.assertTrue(verified["value"])
                return {"token": request["token"]} if op == "apply" else {op: True}

            def measure(*args: object, **kwargs: object) -> dict:
                """Assert both hosts are prepared before producing probe evidence.

                Args:
                    args (object): Positional probe arguments.
                    kwargs (object): Named probe size and source selection.

                Returns:
                    dict: Per-source/per-peer MTU evidence.
                """
                self.assertEqual(sum(op == "apply" for _, op, _ in events), 2)
                self.assertEqual(kwargs["size"], 9000)
                verified["value"] = True
                if failure == "missing":
                    return {}
                return {
                    "a": {
                        "192.0.2.2": {
                            "verified_ip_size": 1500 if failure == "probe" else 9000
                        }
                    },
                    "b": {"192.0.2.1": {"verified_ip_size": 9000}},
                }

            with self.subTest(failure=failure), patch(
                "lab_fabric.lifecycle.remote.agent", side_effect=operation
            ), patch("lab_fabric.lifecycle.probe.pmtu", side_effect=measure):
                if failure:
                    with self.assertRaises(RuntimeError):
                        lifecycle.apply(topology, plan, topology["hosts"])
                    self.assertFalse(any(op == "commit" for _, op, _ in events))
                    self.assertEqual(
                        sum(op == "rollback" for _, op, _ in events),
                        0 if failure == "preflight" else 2,
                    )
                    for host, op, request in events:
                        if op == "rollback":
                            apply_request = next(
                                r for h, o, r in events if h == host and o == "apply"
                            )
                            self.assertEqual(request["token"], apply_request["token"])
                else:
                    result = lifecycle.apply(topology, plan, topology["hosts"])
                    self.assertEqual(set(result), {"a", "b"})
                    self.assertEqual(sum(op == "commit" for _, op, _ in events), 2)

    def test_lost_commit_response_reports_committed_state(self) -> None:
        """Do not report a committed host as restored when its response is lost.

        Args:
            self (MTUApplyTests): Test assertion context.

        Returns:
            None: Raises AssertionError if ambiguous commit recovery is mislabeled.
        """
        topology = {"name": "test", "hosts": {"a": {"underlay_address": "192.0.2.1"}}}

        def operation(host: dict, request: dict) -> dict:
            """Simulate a successful commit followed by a lost SSH response.

            Args:
                host (dict): Simulated connection settings.
                request (dict): Agent operation and token.

            Returns:
                dict: Simulated lifecycle state, except for the lost response.
            """
            if request["operation"] == "commit":
                raise RuntimeError("lost commit response")
            if request["operation"] == "rollback":
                return {"already_committed": True}
            return (
                {"token": request["token"]}
                if request["operation"] == "apply"
                else {"ready": True}
            )

        with patch("lab_fabric.lifecycle.remote.agent", side_effect=operation), patch(
            "lab_fabric.lifecycle.probe.pmtu", return_value={"a": {}}
        ):
            with self.assertRaisesRegex(RuntimeError, r"committed hosts: \['a'\]"):
                lifecycle.apply(topology, {"hosts": {"a": {}}}, topology["hosts"])


class MTUProbeTests(unittest.TestCase):
    """Exercise the remote probe program with simulated kernel commands."""

    def test_exact_probe_uses_df_cache_bypass_and_family_headers(self) -> None:
        """Verify command semantics and rejection of an undersized source NIC.

        Args:
            self (MTUProbeTests): Test assertion context.

        Returns:
            None: Raises AssertionError if the probe can silently use fragmentation.
        """
        import contextlib
        import io

        from lab_fabric import probe

        for family, header, mtu in [(4, 28, 9000), (6, 48, 9000), (4, 28, 1500)]:
            source = "192.0.2.1" if family == 4 else "2001:db8::1"
            peer = "192.0.2.2" if family == 4 else "2001:db8::2"
            commands = []

            def run(
                command: list[str], **kwargs: object
            ) -> subprocess.CompletedProcess:
                """Simulate source routing and a successful ping process.

                Args:
                    command (list[str]): Remote executable and arguments.
                    kwargs (object): Subprocess capture and timeout settings.

                Returns:
                    subprocess.CompletedProcess: Route JSON or a zero-loss summary.
                """
                commands.append(command)
                output = (
                    json.dumps([{"dev": "eth0"}])
                    if command[0] == "ip"
                    else "3 packets transmitted, 3 received, 0% packet loss"
                )
                return subprocess.CompletedProcess(command, 0, output, "")

            data = io.StringIO(
                json.dumps({"source": source, "peers": [peer], "size": 9000})
            )
            output = io.StringIO()
            with self.subTest(family=family, mtu=mtu), patch("sys.stdin", data), patch(
                "subprocess.run", side_effect=run
            ), patch(
                "subprocess.check_output", return_value=json.dumps([{"mtu": mtu}])
            ), contextlib.redirect_stdout(
                output
            ):
                exec(probe.PROBE, {})
            result = json.loads(output.getvalue())[peer]
            pings = [command for command in commands if command[0] == "ping"]
            if mtu < 9000:
                self.assertFalse(pings)
                self.assertIn("source interface", result["error"])
            else:
                self.assertEqual(result["verified_ip_size"], 9000)
                self.assertEqual(len(pings), 1)
                command = pings[0]
                self.assertEqual(command[command.index("-M") + 1], "probe")
                self.assertEqual(command[command.index("-s") + 1], str(9000 - header))
                self.assertIn("-" + str(family), command)
