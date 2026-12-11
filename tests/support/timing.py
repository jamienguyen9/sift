"""Speed checks that hold on any computer: compare two runs made at the same moment, not a clock limit."""

from __future__ import annotations

import time
from typing import Any, Callable


def timed(run: Callable[[], Any]) -> tuple[float, Any]:
    """Seconds run() took, and what it returned."""
    start = time.perf_counter()
    result = run()
    return time.perf_counter() - start, result


def assert_no_slower(odd: float, usual: float, times: float = 5, slack: float = 0.5) -> None:
    """odd input may cost a few times the usual one, never the 20 to 100 times a quadratic loop costs.
    slack absorbs a busy machine pausing one run."""
    assert odd < times * usual + slack, f"{odd:.2f} s against {usual:.2f} s for the same text split up"
