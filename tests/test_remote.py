"""Regression checks for SSH transport configuration."""

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lab_fabric.remote import ssh_args


class SSHConfigTests(unittest.TestCase):
    def test_host_key_path_with_spaces_is_one_file(self):
        """Have OpenSSH parse the intended host-key file in a workspace containing spaces and quotes.

        Args:
            self (SSHConfigTests): Test case used for assertions.

        Returns:
            None: Raises AssertionError if SSH changes the configured path.
        """
        with tempfile.TemporaryDirectory(prefix='nexo "ssh" ') as directory:
            private = Path(directory) / ".private"
            with patch("lab_fabric.remote.Path", return_value=private):
                args = ssh_args({"underlay_address": "192.0.2.1"})
            result = subprocess.run(
                [args[0], "-G", "-F", "/dev/null", *args[1:]],
                capture_output=True,
                text=True,
                check=True,
            )
            line = next(
                line
                for line in result.stdout.splitlines()
                if line.startswith("userknownhostsfile ")
            )
            self.assertEqual(
                line.removeprefix("userknownhostsfile "), str(private / "known_hosts")
            )
