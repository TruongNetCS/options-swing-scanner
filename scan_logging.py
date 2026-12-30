"""Optional scan-file logging that cannot interrupt terminal analysis."""

import sys
from contextlib import contextmanager


class _ReportSink:
    def __init__(self, file, error_stream):
        self.file = file
        self.error_stream = error_stream
        self.failed = False

    def _warn(self, error):
        if self.failed:
            return
        self.failed = True
        try:
            self.error_stream.write(
                "Scan output logging failed; continuing with terminal output only | "
                f"{type(error).__name__}\n"
            )
            self.error_stream.flush()
        except (OSError, UnicodeError, ValueError):
            pass

    def write(self, data):
        if self.failed:
            return
        try:
            self.file.write(data)
            self.file.flush()
        except (OSError, UnicodeError, ValueError) as error:
            self._warn(error)

    def flush(self):
        if self.failed:
            return
        try:
            self.file.flush()
        except (OSError, UnicodeError, ValueError) as error:
            self._warn(error)

    def close(self):
        try:
            self.file.close()
        except (OSError, UnicodeError, ValueError) as error:
            self._warn(error)


class Tee:
    def __init__(self, terminal, report):
        self.terminal = terminal
        self.report = report

    def write(self, data):
        self.terminal.write(data)
        self.terminal.flush()
        self.report.write(data)
        return len(data)

    def flush(self):
        self.terminal.flush()
        self.report.flush()

    def __getattr__(self, name):
        return getattr(self.terminal, name)


@contextmanager
def capture_scan_output(path):
    """Restore both streams and close the optional log even when a scan fails."""

    stdout, stderr = sys.stdout, sys.stderr
    try:
        output_file = open(path, "w", encoding="utf-8")
    except (OSError, UnicodeError) as error:
        _ReportSink(None, stderr)._warn(error)
        yield
        return

    report = _ReportSink(output_file, stderr)
    try:
        sys.stdout = Tee(stdout, report)
        sys.stderr = Tee(stderr, report)
        yield
    finally:
        sys.stdout, sys.stderr = stdout, stderr
        report.close()
