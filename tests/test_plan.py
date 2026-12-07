"""Regression checks for plan."""

import unittest
from pathlib import Path

import yaml

from lab_fabric.plan import PlanError, compile_topology


class TopologyTests(unittest.TestCase):
    def setUp(self):
        """Create fresh fixtures before each test.

        Args:
            self (TopologyTests): Test case instance holding isolated fixtures.

        Returns:
            None: Stores the topology or runtime fixture on this test case.
        """
        self.topology = yaml.safe_load(Path("examples/topology.yaml").read_text())

    def test_ssh_address_does_not_change_fabric_plan(self):
        """Verify ssh address does not change fabric plan.

        Args:
            self (TopologyTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        original = compile_topology(self.topology)
        host = next(iter(self.topology["hosts"]))
        self.topology["hosts"][host]["ssh_address"] = "203.0.113.20"
        revised = compile_topology(self.topology)
        self.assertEqual(original["hosts"], revised["hosts"])
        from lab_fabric.remote import ssh_args

        self.assertEqual(
            ssh_args(self.topology["hosts"][host])[-1], "ubuntu@203.0.113.20"
        )

    def test_rejects_invalid_speed_preference(self):
        """Verify rejects invalid speed preference.

        Args:
            self (TopologyTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        self.topology["underlay_preferences"] = {"preferred_min_speed_mbps": "10G"}
        with self.assertRaisesRegex(PlanError, "positive integer"):
            compile_topology(self.topology)

    def test_configuration_never_defines_physical_interfaces_or_defaults(self):
        """Verify configuration never defines physical interfaces or defaults.

        Args:
            self (TopologyTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        plan = compile_topology(self.topology)
        for host in plan["hosts"].values():
            for path, text in host["files"].items():
                if path.endswith(".yaml"):
                    network = yaml.safe_load(text)["network"]
                    self.assertLessEqual(
                        set(network), {"version", "tunnels", "bridges"}
                    )
                    self.assertNotIn("routes:", text)
                    self.assertNotIn("gateway", text)
            self.assertEqual(len(host["networks"]["management"]["peers"]), 3)

    def test_reordered_input_has_same_assignments(self):
        """Verify reordered input has same assignments.

        Args:
            self (TopologyTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        original = compile_topology(self.topology)
        self.topology["hosts"] = dict(reversed(list(self.topology["hosts"].items())))
        self.assertEqual(original, compile_topology(self.topology))

    def test_rejects_duplicate_vni(self):
        """Verify rejects duplicate vni.

        Args:
            self (TopologyTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        self.topology["networks"]["external"]["vni"] = 100
        with self.assertRaisesRegex(PlanError, "duplicate VNI"):
            compile_topology(self.topology)

    def test_rejects_overlap(self):
        """Verify rejects overlap.

        Args:
            self (TopologyTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        self.topology["networks"]["external"]["cidr"] = "10.100.0.0/24"
        with self.assertRaisesRegex(PlanError, "overlapping CIDR"):
            compile_topology(self.topology)

    def test_rejects_reserved_assignment(self):
        """Verify rejects reserved assignment.

        Args:
            self (TopologyTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        self.topology["networks"]["management"]["addresses"] = {"node1": "10.100.0.100"}
        with self.assertRaisesRegex(PlanError, "reserved"):
            compile_topology(self.topology)

    def test_rejects_mtu_that_would_fragment(self):
        """Verify rejects mtu that would fragment.

        Args:
            self (TopologyTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        self.topology["networks"]["management"].update(mtu=1500, underlay_pmtu=1500)
        with self.assertRaisesRegex(PlanError, "PMTU|pmtu"):
            compile_topology(self.topology)

    def test_membership_changes_fdb(self):
        """Verify membership changes fdb.

        Args:
            self (TopologyTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        self.topology["networks"]["management"]["members"] = ["node1", "test"]
        result = compile_topology(self.topology)
        self.assertNotIn("management", result["hosts"]["node2"]["networks"])
        self.assertEqual(
            result["hosts"]["node1"]["networks"]["management"]["peers"], ["192.0.2.14"]
        )

    def test_explicit_address_survives_membership_change(self):
        """Verify explicit address survives membership change.

        Args:
            self (TopologyTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        self.topology["networks"]["management"]["addresses"] = {"test": "10.100.0.42"}
        self.topology["networks"]["management"]["members"] = ["node1", "test"]
        result = compile_topology(self.topology)
        self.assertEqual(
            result["hosts"]["test"]["networks"]["management"]["address"], "10.100.0.42"
        )

    def test_external_handoff_has_no_host_ip(self):
        """Verify external handoff has no host ip.

        Args:
            self (TopologyTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        plan = compile_topology(self.topology)
        self.assertIsNone(plan["hosts"]["node1"]["networks"]["external"]["address"])
        self.assertEqual(
            plan["hosts"]["test"]["networks"]["external"]["address"], "10.106.0.1"
        )


if __name__ == "__main__":
    unittest.main()

    def test_rejects_removed_remote_access_configuration(self):
        """Reject obsolete access configuration instead of silently ignoring it.

        Args:
            self (TopologyTests): Test case holding a valid topology fixture.

        Returns:
            None: Raises AssertionError if removed access settings are accepted.
        """
        self.topology["remote_access"] = {"enabled": True}
        with self.assertRaisesRegex(PlanError, "run sshuttle separately"):
            compile_topology(self.topology)
