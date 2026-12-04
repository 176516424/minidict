"""Common setup for the repository's directly executed test scripts."""

import sys


def configure_console():
    """Use Unicode-safe output on Windows while retaining test diagnostics."""
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
