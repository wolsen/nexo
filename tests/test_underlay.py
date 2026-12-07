"""Regression checks for underlay."""

import unittest

from lab_fabric.underlay import assess


def nic(name, speed, address, *, carrier=True, route=None):
    """Build a physical-interface inventory fixture for ranking tests.

    Args:
        name (str): Interface name.
        speed (int | None): Negotiated speed in Mbit/s, or unknown.
        address (str): Candidate local IP address.
        carrier (bool): Whether the fixture reports link carrier.
        route (str | None): Peer route interface; defaults to name.

    Returns:
        dict[str, object]: One NIC inventory record with a route to the test peer.
    """
    return {
        "interface": name,
        "speed_mbps": speed,
        "carrier": carrier,
        "addresses": [
            {
                "address": address,
                "peer_routes": {"192.0.2.2": {"interface": route or name}},
            }
        ],
    }


class UnderlayTests(unittest.TestCase):
    def test_prefers_negotiated_ten_gigabit_path(self):
        """Verify prefers negotiated ten gigabit path.

        Args:
            self (UnderlayTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        result = assess(
            [nic("slow", 1000, "192.0.2.1"), nic("fast", 10000, "198.51.100.1")],
            "192.0.2.1",
            ["192.0.2.2"],
        )
        self.assertEqual(result["recommended_address"], "198.51.100.1")
        self.assertFalse(result["selected"]["meets_preference"])

    def test_does_not_recommend_down_or_unrouted_fast_port(self):
        """Verify does not recommend down or unrouted fast port.

        Args:
            self (UnderlayTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        result = assess(
            [
                nic("slow", 1000, "192.0.2.1"),
                nic("down", 100000, "198.51.100.1", carrier=False),
                nic("wrong-route", 25000, "198.51.100.2", route="slow"),
            ],
            "192.0.2.1",
            ["192.0.2.2"],
        )
        self.assertEqual(result["recommended_address"], "192.0.2.1")

    def test_unknown_speed_is_not_assumed_fast(self):
        """Verify unknown speed is not assumed fast.

        Args:
            self (UnderlayTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        result = assess([nic("unknown", None, "192.0.2.1")], "192.0.2.1", ["192.0.2.2"])
        self.assertIsNone(result["recommended_address"])
        self.assertTrue(result["warnings"])

    def test_all_peer_routes_must_use_candidate(self):
        """Verify all peer routes must use candidate.

        Args:
            self (UnderlayTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        result = assess(
            [nic("fast", 10000, "192.0.2.1")], "192.0.2.1", ["192.0.2.2", "192.0.2.3"]
        )
        self.assertIsNone(result["recommended_address"])

    def test_threshold_is_configurable_and_not_a_hard_failure(self):
        """Verify threshold is configurable and not a hard failure.

        Args:
            self (UnderlayTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        result = assess(
            [nic("ten", 10000, "192.0.2.1")], "192.0.2.1", ["192.0.2.2"], 25000
        )
        self.assertEqual(result["recommended_address"], "192.0.2.1")
        self.assertFalse(result["selected"]["meets_preference"])

    def test_preserves_existing_address_for_equal_speed(self):
        """Verify preserves existing address for equal speed.

        Args:
            self (UnderlayTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        result = assess(
            [nic("a", 10000, "198.51.100.1"), nic("b", 10000, "192.0.2.1")],
            "192.0.2.1",
            ["192.0.2.2"],
        )
        self.assertEqual(result["recommended_address"], "192.0.2.1")
