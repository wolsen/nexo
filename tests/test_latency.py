"""Regression checks for latency."""

import unittest

from lab_fabric.latency import summarize


class LatencySummaryTests(unittest.TestCase):
    def test_loss_duplicates_and_censored_samples(self):
        """Verify loss duplicates and censored samples.

        Args:
            self (LatencySummaryTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        raw = """64 bytes: icmp_seq=1 ttl=64 time=0.2 ms
64 bytes: icmp_seq=1 ttl=64 time=8.0 ms (DUP!)
64 bytes: icmp_seq=3 ttl=64 time<0.1 ms
64 bytes: icmp_seq=4 ttl=64 time=0.8 ms
5 packets transmitted, 3 received, +1 duplicates, 40% packet loss"""
        result = summarize(raw)
        self.assertEqual(result["loss_percent"], 40)
        self.assertEqual(result["exact_rtt_samples"], 2)
        self.assertEqual(result["upper_bound_samples"], 1)
        self.assertEqual(result["rtt_ms"]["p99"], 0.8)
        self.assertEqual(len(result["replies"]), 3)

    def test_total_loss_is_not_zero_latency(self):
        """Verify total loss is not zero latency.

        Args:
            self (LatencySummaryTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        result = summarize("10 packets transmitted, 0 received, 100% packet loss")
        self.assertEqual(result["loss_percent"], 100)
        self.assertIsNone(result["rtt_ms"]["p99"])

    def test_error_is_not_reported_as_total_loss(self):
        """Verify error is not reported as total loss.

        Args:
            self (LatencySummaryTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        result = summarize("")
        self.assertIsNone(result["transmitted"])
        self.assertIsNone(result["loss_percent"])

    def test_nearest_rank_tail(self):
        """Verify nearest rank tail.

        Args:
            self (LatencySummaryTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        raw = "\n".join(f"icmp_seq={n} ttl=64 time={n}.0 ms" for n in range(1, 101))
        self.assertEqual(summarize(raw)["rtt_ms"]["p99"], 99)
