"""Time-left estimates for long steps.

The first unit of work is not representative (model loading, prompt warm-up), and speed drifts during a run
(long and short lines, quiet and busy scenes), so the rate is measured over a recent window, after a warm-up
unit, and no estimate is given until a few units have been timed.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable


class RateMeter:
    def __init__(
        self,
        *,
        window: int = 30,
        min_samples: int = 3,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._clock = clock
        self._samples: deque[tuple[float, float]] = deque(maxlen=window + 1)  # (work done, time)
        self._min = min_samples

    def update(self, done: float) -> None:
        """Record total work done so far (lines, seconds of audio…). Timing starts at the first update, so
        the first unit, which includes start-up, never counts."""
        self._samples.append((done, self._clock()))

    def rate(self) -> float | None:
        """Units per second over the recent window, or None while too few units were timed."""
        if len(self._samples) <= self._min:
            return None
        (d0, t0), (d1, t1) = self._samples[0], self._samples[-1]
        if d1 <= d0 or t1 <= t0:
            return None
        return (d1 - d0) / (t1 - t0)

    def eta(self, remaining: float) -> float | None:
        r = self.rate()
        return None if r is None else max(0.0, remaining / r)


def format_duration(seconds: float) -> str:
    """Compact, language-neutral duration: 45 s, 12 min, 1 h 05 min."""
    s = round(seconds)
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{round(s / 60)} min"
    h, m = divmod(round(s / 60), 60)
    return f"{h} h {m:02d} min"
