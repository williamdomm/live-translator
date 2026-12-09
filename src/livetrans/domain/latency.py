"""Per-stage latency statistics, printed by `livetrans demo` and the benchmarks."""

from __future__ import annotations

import statistics
from collections import defaultdict

from livetrans.domain.types import Segment

# Ordered stage names; a segment may skip some (e.g. no `ocr` in audio mode).
STAGES = ("source", "preview", "draft", "stt", "ocr", "mt_first_token", "mt_done", "shown", "spoken")


class LatencyTracker:
    def __init__(self) -> None:
        self._deltas: dict[str, list[float]] = defaultdict(list)

    def record(self, seg: Segment) -> None:
        start = seg.marks.get("source")
        if start is None:
            return
        for stage in STAGES[1:]:
            if stage in seg.marks:
                self._deltas[stage].append(seg.marks[stage] - start)

    def report(self) -> str:
        lines = ["stage (ms since source)    p50     p90     n"]
        for stage in STAGES[1:]:
            xs = sorted(self._deltas.get(stage, []))
            if not xs:
                continue
            p50 = statistics.median(xs) * 1000
            p90 = xs[min(len(xs) - 1, int(len(xs) * 0.9))] * 1000
            lines.append(f"{stage:<24} {p50:7.0f} {p90:7.0f} {len(xs):5d}")
        return "\n".join(lines)
