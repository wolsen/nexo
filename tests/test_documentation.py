"""Check maintained function contracts and safe diagnostic-tool imports."""

import ast
import importlib.util
import re
import unittest
from pathlib import Path
from unittest.mock import patch


class DocumentationTests(unittest.TestCase):
    """Keep function documentation complete, including shipped remote programs."""

    def test_function_contracts(self):
        """Require typed descriptions for arguments and results in maintained code.

        Args:
            self (DocumentationTests): Test case used for contract assertions.

        Returns:
            None: Raises AssertionError for missing or incomplete contracts.
        """
        paths = [
            path
            for directory in ("lab_fabric", "tools", "tests")
            for path in Path(directory).glob("*.py")
        ]
        pending = [(str(path), path.read_text()) for path in paths]
        while pending:
            label, source = pending.pop()
            tree = ast.parse(source, filename=label)
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    doc = ast.get_docstring(node) or ""
                    with self.subTest(source=label, function=node.name):
                        self.assertIn("Returns:\n", doc)
                        arguments = [
                            *node.args.posonlyargs,
                            *node.args.args,
                            *node.args.kwonlyargs,
                        ]
                        arguments.extend(
                            arg
                            for arg in (node.args.vararg, node.args.kwarg)
                            if arg is not None
                        )
                        for arg in arguments:
                            self.assertRegex(
                                doc, rf"(?m)^\s+{re.escape(arg.arg)} \([^)]+\): \S"
                            )
                elif (
                    isinstance(node, ast.Constant)
                    and isinstance(node.value, str)
                    and node.value.lstrip().startswith(("import ", "from "))
                    and "\n" in node.value
                ):
                    # The VIP probe templates substitute a quoted interface/address.
                    pending.append(
                        (
                            f"{label}:embedded:{node.lineno}",
                            node.value.replace("%r", "None"),
                        )
                    )

    def test_tools_do_not_run_on_import(self):
        """Import diagnostics without parsing arguments or contacting lab machines.

        Args:
            self (DocumentationTests): Test case used for safe-import assertions.

        Returns:
            None: Raises if a tool performs runtime work during import.
        """
        with (
            patch(
                "lab_fabric.remote.command",
                side_effect=AssertionError("remote work on import"),
            ),
            patch(
                "argparse.ArgumentParser.parse_args",
                side_effect=AssertionError("CLI parsing on import"),
            ),
            patch(
                "subprocess.Popen",
                side_effect=AssertionError("process launch on import"),
            ),
        ):
            for path in Path("tools").glob("*.py"):
                with self.subTest(tool=path.name):
                    spec = importlib.util.spec_from_file_location(
                        f"diagnostic_{path.stem}", path
                    )
                    module = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(module)
                    self.assertTrue(callable(module.main))
