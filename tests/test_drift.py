"""Regression checks for drift."""

import json
import subprocess
import unittest
from unittest.mock import patch

from lab_fabric.agent import default_routes, network_drift


class DriftTests(unittest.TestCase):
    def setUp(self):
        """Create fresh fixtures before each test.

        Args:
            self (DriftTests): Test case instance holding isolated fixtures.

        Returns:
            None: Stores the topology or runtime fixture on this test case.
        """
        self.network = dict(
            type="vxlan",
            vni=100,
            vxlan="vx",
            interface="br",
            mtu=1450,
            address="10.0.0.2",
            cidr="10.0.0.0/24",
            peers=["192.0.2.2"],
        )
        self.plan = dict(
            underlay_address="192.0.2.1", networks={"management": self.network}
        )
        self.links = {
            "vx": dict(
                mtu=1450,
                linkinfo=dict(
                    info_kind="vxlan",
                    info_data=dict(id=100, local="192.0.2.1", port=4789),
                ),
            ),
            "br": dict(mtu=1450),
        }
        self.addresses = [
            dict(
                ifname="br",
                addr_info=[dict(local="10.0.0.2", prefixlen=24, scope="global")],
            )
        ]
        self.fdb = [dict(ifname="vx", dst="192.0.2.2", mac="00:00:00:00:00:00")]

    def check(self):
        """Compare the current runtime fixture to its desired host plan.

        Args:
            self (DriftTests): Test case instance holding isolated fixtures.

        Returns:
            list[str]: Detected drift descriptions.
        """
        return network_drift(self.plan, self.links, self.addresses, self.fdb)

    def test_matching_runtime(self):
        """Verify matching runtime.

        Args:
            self (DriftTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        self.assertEqual(self.check(), [])

    def test_wrong_vni_endpoint_and_tunnel_mtu(self):
        """Verify wrong vni endpoint and tunnel mtu.

        Args:
            self (DriftTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        self.links["vx"]["linkinfo"]["info_data"].update(id=101, local="192.0.2.9")
        self.links["vx"]["mtu"] = 1500
        self.assertEqual(
            set(self.check()), {"VNI/type vx", "VTEP endpoint vx", "MTU vx"}
        )

    def test_wrong_prefix_and_missing_replication_peer(self):
        """Verify wrong prefix and missing replication peer.

        Args:
            self (DriftTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        self.addresses[0]["addr_info"][0]["prefixlen"] = 32
        self.fdb = []
        self.assertEqual(set(self.check()), {"address br", "FDB vx -> 192.0.2.2"})

    def test_unnumbered_handoff_rejects_global_address(self):
        """Verify unnumbered handoff rejects global address.

        Args:
            self (DriftTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        self.network["address"] = None
        self.assertEqual(self.check(), ["unexpected address br"])
        self.addresses[0]["addr_info"] = []
        self.assertEqual(self.check(), [])

    def test_rejects_unexpected_flood_destination(self):
        """Verify rejects unexpected flood destination.

        Args:
            self (DriftTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        self.fdb.append(dict(ifname="vx", dst="192.0.2.99", mac="00:00:00:00:00:00"))
        self.assertEqual(self.check(), ["unexpected FDB vx -> 192.0.2.99"])


class DefaultRouteTests(unittest.TestCase):
    def snapshot(self, **changes):
        """Capture a router-advertised default route with selected changes.

        Args:
            self (DefaultRouteTests): Test case instance.
            changes (dict[str, object]): Route properties to override.

        Returns:
            dict[str, list[dict]]: Normalized IPv4 and IPv6 route snapshot.
        """
        route = dict(
            dst="default",
            gateway="fe80::1",
            dev="eth0",
            protocol="ra",
            metric=100,
            expires=1800,
            flags=[],
            pref="medium",
        )
        route.update(changes)
        with patch(
            "lab_fabric.agent.run",
            side_effect=[
                subprocess.CompletedProcess([], 0, stdout="[]"),
                subprocess.CompletedProcess([], 0, stdout=json.dumps([route])),
            ],
        ):
            return default_routes()

    def test_route_expiry_countdown_is_not_drift(self):
        """Keep a stable route equal while its advertised lifetime counts down.

        Args:
            self (DefaultRouteTests): Test case instance.

        Returns:
            None: Raises AssertionError if countdown changes the snapshot.
        """
        self.assertEqual(self.snapshot(expires=1800), self.snapshot(expires=1790))

    def test_route_configuration_changes_remain_visible(self):
        """Detect meaningful route changes despite ignoring expiry countdowns.

        Args:
            self (DefaultRouteTests): Test case instance.

        Returns:
            None: Raises AssertionError if a configuration change is hidden.
        """
        baseline = self.snapshot()
        for field, value in [
            ("gateway", "fe80::2"),
            ("dev", "eth1"),
            ("metric", 200),
            ("protocol", "static"),
            ("pref", "high"),
            ("flags", ["linkdown"]),
        ]:
            with self.subTest(field=field):
                self.assertNotEqual(baseline, self.snapshot(**{field: value}))

    def test_route_convergence_retries_without_ignoring_real_changes(self) -> None:
        """Allow a transient link flap but fail a persistently changed route.

        Args:
            self (DefaultRouteTests): Test assertion context.

        Returns:
            None: Raises AssertionError if route convergence weakens the guard.
        """
        from lab_fabric.agent import wait_for_default_routes

        expected = self.snapshot()
        transient = {"4": [], "6": []}
        with patch(
            "lab_fabric.agent.default_routes", side_effect=[transient, expected]
        ), patch("lab_fabric.agent.time.sleep"):
            self.assertEqual(wait_for_default_routes(expected), [transient])
        with patch("lab_fabric.agent.default_routes", return_value=transient), patch(
            "lab_fabric.agent.time.sleep"
        ):
            with self.assertRaisesRegex(RuntimeError, "did not recover"):
                wait_for_default_routes(expected, attempts=3)
