"""Regression checks for recovery."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lab_fabric.agent import remove_obsolete_fdb, rollback


class RecoveryTests(unittest.TestCase):
    def test_rollback_restores_previous_files_and_deletes_only_recorded_links(self):
        """Verify rollback restores previous files and deletes only recorded links.

        Args:
            self (RecoveryTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            previous, added, unrelated = (
                root / "previous",
                root / "added",
                root / "unrelated",
            )
            previous.write_text("new")
            added.write_text("new")
            unrelated.write_text("keep")
            (root / "pending.json").write_text(
                json.dumps(
                    {
                        "token": "transaction",
                        "backup": {str(previous): "old", str(added): None},
                        "created": ["lfv123456789"],
                        "existing": ["lfb987654321"],
                    }
                )
            )
            with (
                patch("lab_fabric.agent.run") as run,
                patch("lab_fabric.agent.generate"),
            ):
                rollback(root, "transaction")
            self.assertEqual(previous.read_text(), "old")
            self.assertFalse(added.exists())
            self.assertEqual(unrelated.read_text(), "keep")
            self.assertFalse((root / "pending.json").exists())
            deletions = [
                c.args
                for c in run.call_args_list
                if c.args[:3] == ("ip", "link", "del")
            ]
            self.assertEqual(deletions, [("ip", "link", "del", "dev", "lfv123456789")])

    def test_stale_transaction_cannot_roll_back_new_transaction(self):
        """Verify stale transaction cannot roll back new transaction.

        Args:
            self (RecoveryTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "pending.json").write_text(json.dumps({"token": "new"}))
            with patch("lab_fabric.agent.run") as run:
                with self.assertRaisesRegex(RuntimeError, "token mismatch"):
                    rollback(root, "old")
            run.assert_not_called()

    def test_fdb_removal_is_limited_to_recorded_old_peers(self):
        """Verify fdb removal is limited to recorded old peers.

        Args:
            self (RecoveryTests): Test case instance holding isolated fixtures.

        Returns:
            None: Raises AssertionError if the expected behavior is violated.
        """
        from types import SimpleNamespace

        old = {
            "networks": {
                "m": {
                    "type": "vxlan",
                    "vxlan": "lfv123456789",
                    "peers": ["192.0.2.1", "192.0.2.2"],
                }
            }
        }
        new = {
            "networks": {
                "m": {"type": "vxlan", "vxlan": "lfv123456789", "peers": ["192.0.2.2"]}
            }
        }
        rows = [
            {"ifname": "lfv123456789", "dst": ip, "mac": "00:00:00:00:00:00"}
            for ip in ["192.0.2.1", "192.0.2.2", "192.0.2.99"]
        ]
        with patch(
            "lab_fabric.agent.run",
            return_value=SimpleNamespace(stdout=json.dumps(rows)),
        ) as run:
            remove_obsolete_fdb(old, new)
        self.assertEqual(
            [
                c.args
                for c in run.call_args_list
                if c.args[:3] == ("bridge", "fdb", "del")
            ],
            [
                (
                    "bridge",
                    "fdb",
                    "del",
                    "00:00:00:00:00:00",
                    "dev",
                    "lfv123456789",
                    "dst",
                    "192.0.2.1",
                    "self",
                )
            ],
        )


class GenerationTests(unittest.TestCase):
    def test_preserves_unchanged_file_identity_even_when_generation_fails(self):
        """Preserve unchanged NIC files while accepting changed generated files.

        Args:
            self (GenerationTests): Test case instance.

        Returns:
            None: Raises AssertionError if generation changes an unchanged inode.
        """
        from lab_fabric.agent import generate

        for fail in (False, True):
            with self.subTest(fail=fail), tempfile.TemporaryDirectory() as directory:
                root = Path(directory) / "network"
                root.mkdir()
                unchanged = root / "physical.network"
                changed = root / "overlay.network"
                unchanged.write_text("physical settings")
                changed.write_text("old overlay")
                before = unchanged.stat()

                def relocate(value):
                    """Redirect the runtime network directory into the fixture.

                    Args:
                        value (str): Requested path string.

                    Returns:
                        pathlib.Path: Fixture root or an unchanged backup path.
                    """
                    return root if value == "/run/systemd/network" else Path(value)

                def regenerate(*command):
                    """Simulate Netplan replacing both unchanged and changed files.

                    Args:
                        command (tuple[str, ...]): Expected generation command.

                    Returns:
                        None: Replaces fixture files; optionally raises RuntimeError.
                    """
                    self.assertIn(
                        command,
                        [("systemctl", "daemon-reload"), ("netplan", "generate")],
                    )
                    unchanged.unlink()
                    unchanged.write_text("physical settings")
                    changed.unlink()
                    changed.write_text("new overlay")
                    if fail and command[0] == "netplan":
                        raise RuntimeError("generation failed")

                with (
                    patch("lab_fabric.agent.Path", side_effect=relocate),
                    patch("lab_fabric.agent.run", side_effect=regenerate),
                ):
                    if fail:
                        with self.assertRaisesRegex(RuntimeError, "generation failed"):
                            generate()
                    else:
                        generate()
                self.assertEqual(unchanged.stat().st_ino, before.st_ino)
                self.assertEqual(unchanged.stat().st_mtime_ns, before.st_mtime_ns)
                self.assertEqual(unchanged.read_text(), "physical settings")
                self.assertEqual(changed.read_text(), "new overlay")
                self.assertEqual(list(Path(directory).iterdir()), [root])
