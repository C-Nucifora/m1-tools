"""Offline checks for the release runner's report and privacy assertions."""

import contextlib
import io
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from protocol import CheckFailed, check_editor, check_mcp
from run import OUTPUT, PYTHON, binaries, run

FAILURE = {"tick": 1, "channel": OUTPUT, "actual": 45}


class Contracts(unittest.TestCase):
    def test_editor_needs_the_right_watch_and_source_write(self):
        script = HERE / "Controller Update.m1scr"
        watch = {"name": OUTPUT, "samples": [12.5, 45, 45, 4, 0]}
        write = {
            "tick": 1,
            "kind": "write",
            "name": OUTPUT,
            "value": 45,
            "inputs": [12],
            "location": {"uri": script.as_uri()},
        }
        result = {"tick": 1, "ticks": 5, "execution": True, "watches": [watch], "events": [write]}
        check_editor(result, script, FAILURE)
        for change in (
            {"tick": 2},
            {"ticks": 4},
            {"execution": False},
            {"events": []},
            {"watches": [watch | {"name": "Other"}]},
            {"events": [write | {"inputs": []}]},
            {"events": [write | {"location": {"uri": HERE.as_uri()}}]},
        ):
            with self.subTest(change=change), self.assertRaises(CheckFailed):
                check_editor(result | change, script, FAILURE)

    def test_mcp_checks_selection_and_both_response_forms(self):
        def response(*outputs, text=""):
            return {
                "isError": False,
                "content": [{"type": "text", "text": text}],
                "structuredContent": {"run": {"ticks": 2}, "outputs": list(outputs)},
            }

        output = {"channel": OUTPUT, "samples": 2, "last_value": 45}
        check_mcp(response(), FAILURE, False)
        check_mcp(response(output), FAILURE, True)
        for item, selected in (
            (response(output), False),
            (response(text=OUTPUT), False),
            (response(output, text="Root.Controller.Request"), True),
            (response(output, output), True),
            (response(output | {"channel": "Other"}), True),
            (response(output | {"samples": 1}), True),
        ):
            with self.subTest(selected=selected), self.assertRaises(CheckFailed):
                check_mcp(item, FAILURE, selected)

    def test_child_errors_and_invalid_paths_remain_private(self):
        with TemporaryDirectory(prefix="private marker ") as folder:
            root = Path(folder)
            with self.assertRaises(CheckFailed) as missing:
                binaries(["m1-lint"], root, root, None)
            self.assertNotIn(str(root), str(missing.exception))
            invalid = subprocess.run(
                [*PYTHON, HERE / "run.py", "--sibling-builds", str(root)],
                capture_output=True,
                check=False,
            )
            self.assertEqual(invalid.returncode, 2)
            self.assertNotIn(str(root).encode(), invalid.stdout + invalid.stderr)
            for code in (0, 1):
                output = io.StringIO()
                program = (
                    'import sys; print("private marker"); '
                    f'print("Root.Controller.Request", file=sys.stderr); sys.exit({code})'
                )
                with (
                    contextlib.redirect_stdout(output),
                    contextlib.redirect_stderr(output),
                    self.assertRaises(CheckFailed) as caught,
                ):
                    run(root, sys.executable, "-c", program, redacted=True)
                self.assertEqual(output.getvalue(), "")
                self.assertNotIn("private marker", str(caught.exception))
                self.assertNotIn("Root.Controller", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
