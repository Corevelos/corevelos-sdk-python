"""E2B's one wait helper that translates cleanly.

E2B's other ``waitFor*`` helpers (``waitForFile``, ``waitForPort``,
``waitForProcess``, ``waitForURL``) poll sandbox internals over E2B's
direct-to-sandbox wire. The Corevelos equivalents are ordinary
``commands``/``files`` calls in a loop, and you already have those primitives —
so the facade ships the pure one and points at the primitives rather than five
half-matched helpers. A ``wait_for_file`` in three lines::

    while not sandbox.files.exists("/tmp/done"):
        wait_for_timeout(0.5)
"""
from __future__ import annotations

import time


def wait_for_timeout(seconds: float) -> None:
    """A pure sleep, in seconds — E2B's ``waitForTimeout(ms)`` spelled the
    Python way. Pass fractional seconds, not milliseconds."""
    time.sleep(seconds)
