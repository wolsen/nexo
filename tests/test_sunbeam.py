"""Regression checks for sunbeam."""

import unittest
from pathlib import Path

import yaml

from lab_fabric.plan import compile_topology
from lab_fabric.sunbeam import render


class SunbeamInputsTests(unittest.TestCase):
    def setUp(self):
        """Create fresh fixtures before each test.

        Args:
            self (SunbeamInputsTests): Test case instance holding isolated fixtures.

        Returns:
            None: Stores the topology or runtime fixture on this test case.
        """
        self.top = yaml.safe_load(Path("examples/sunbeam-baseline.yaml").read_text())

    def render(self):
        """Render inputs from the current isolated topology fixture.

        Args:
            self (SunbeamInputsTests): Test case instance holding isolated fixtures.

        Returns:
            dict[str, object]: Rendered configuration under test.
        """
        return render(self.top, compile_topology(self.top))

    def test_native_storage_and_data_with_overlay_provider_mtu(self):
        """Verify native storage and data with overlay provider mtu.

        Args:
            self (SunbeamInputsTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        m = self.render()
        charms = m["core"]["software"]["charms"]
        self.assertEqual(
            charms["neutron-k8s"]["config"]["physical-network-mtus"], "physnet1:1450"
        )
        self.assertFalse(charms["openstack-hypervisor"]["config"]["use-data-binding"])
        self.assertIn(
            "10.241.56.0/21", charms["microceph"]["config"]["ceph-cluster-network"]
        )
        self.assertNotIn(
            "10.241.22.0/24", charms["microceph"]["config"]["ceph-cluster-network"]
        )

    def test_rejects_numbered_product_handoff(self):
        """Verify rejects numbered product handoff.

        Args:
            self (SunbeamInputsTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        self.top["networks"]["external"]["unnumbered"] = []
        with self.assertRaisesRegex(ValueError, "unnumbered"):
            self.render()

    def test_rejects_vip_collision(self):
        """Verify rejects vip collision.

        Args:
            self (SunbeamInputsTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        self.top["sunbeam"]["vip_range"] = "10.231.100.11-10.231.100.15"
        with self.assertRaisesRegex(ValueError, "overlaps"):
            self.render()

    def test_requires_explicit_discovered_hostnames(self):
        """Verify requires explicit discovered hostnames.

        Args:
            self (SunbeamInputsTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        self.top["sunbeam"]["hostnames"] = {}
        with self.assertRaisesRegex(ValueError, "hostnames"):
            self.render()

    def test_jumbo_defaults_propagate_to_neutron(self) -> None:
        """Default native and provider budgets from the same fabric setting.

        Args:
            self (SunbeamInputsTests): Test case holding a valid Sunbeam topology.

        Returns:
            None: Raises AssertionError if native or provider MTUs remain at baseline.
        """
        self.top.pop("underlay_mtu", None)
        self.top["sunbeam"].pop("data_path_mtu")
        for network in self.top["networks"].values():
            network.pop("mtu", None)
            network.pop("underlay_pmtu", None)
        config = self.render()["core"]["software"]["charms"]["neutron-k8s"]["config"]
        self.assertEqual(config["global-physnet-mtu"], 9000)
        self.assertEqual(config["path-mtu"], 9000)
        self.assertEqual(config["physical-network-mtus"], "physnet1:8950")
        self.top["sunbeam"]["data_path_mtu"] = 9001
        with self.assertRaisesRegex(ValueError, "underlay_mtu"):
            self.render()
