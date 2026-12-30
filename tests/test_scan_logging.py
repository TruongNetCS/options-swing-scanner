import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from scan_logging import capture_scan_output


class ScanLoggingTests(unittest.TestCase):
    def test_captures_both_streams_and_restores_them(self):
        stdout, stderr = io.StringIO(), io.StringIO()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "output.txt"
            with redirect_stdout(stdout), redirect_stderr(stderr):
                with capture_scan_output(path):
                    print("analysis")
                    print("warning", file=sys.stderr)
                self.assertIs(sys.stdout, stdout)
                self.assertIs(sys.stderr, stderr)
            self.assertEqual(path.read_text(encoding="utf-8"), "analysis\nwarning\n")
        self.assertEqual(stdout.getvalue(), "analysis\n")
        self.assertEqual(stderr.getvalue(), "warning\n")

    def test_open_failure_does_not_stop_analysis(self):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr), patch(
            "scan_logging.open", side_effect=PermissionError
        ):
            with capture_scan_output("unused.txt"):
                print("analysis continues")
                self.assertIs(sys.stdout, stdout)
        self.assertIn("analysis continues", stdout.getvalue())
        self.assertIn("PermissionError", stderr.getvalue())

    def test_write_flush_and_close_failures_warn_once(self):
        for operation in ("write", "flush", "close"):
            with self.subTest(operation=operation):
                log = Mock()
                getattr(log, operation).side_effect = OSError("sensitive path must not be logged")
                stdout, stderr = io.StringIO(), io.StringIO()
                with redirect_stdout(stdout), redirect_stderr(stderr), patch(
                    "scan_logging.open", return_value=log
                ):
                    with capture_scan_output("unused.txt"):
                        print("first", flush=True)
                        print("second", flush=True)
                        print("diagnostic", file=sys.stderr)
                self.assertEqual(stdout.getvalue(), "first\nsecond\n")
                self.assertEqual(stderr.getvalue().count("Scan output logging failed"), 1)
                self.assertIn("diagnostic", stderr.getvalue())
                self.assertNotIn("sensitive path", stderr.getvalue())
                log.close.assert_called_once()

    def test_scan_exception_is_not_swallowed_and_streams_are_restored(self):
        log = Mock()
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr), patch(
            "scan_logging.open", return_value=log
        ):
            with self.assertRaisesRegex(RuntimeError, "scan failed"):
                with capture_scan_output("unused.txt"):
                    raise RuntimeError("scan failed")
            self.assertIs(sys.stdout, stdout)
            self.assertIs(sys.stderr, stderr)
        log.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
