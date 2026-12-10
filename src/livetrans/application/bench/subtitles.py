"""Score timed transcripts against a ground truth (bench/tools/make_action_test.py writes one).

A truth line counts as caught when the cues overlapping it (with 0.5 s of slack) contain at least 60% of its
words (characters for Japanese and Chinese). Timing is judged like a subtitle editor would: how far a cue
starts from the speech, and how long it stays on screen after the speech it shows has ended.
"""

from __future__ import annotations

import re
import statistics
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any

from livetrans.domain.ports import TimedText

SLACK_S = 0.5
CAUGHT = 0.6
LINGER_S = 1.0  # a cue still on screen this long after its speech ended is a timing fault


def _tokens(text: str, lang: str) -> list[str]:
    text = "".join(
        c for c in unicodedata.normalize("NFKC", text).lower() if unicodedata.category(c)[0] not in "PS"
    )
    if lang in {"ja", "zh"}:
        return [c for c in text if not c.isspace()]
    return re.findall(r"[\w']+", text)


def _coverage(truth: str, heard: str, lang: str) -> float:
    want, got = _tokens(truth, lang), _tokens(heard, lang)
    if not want:
        return 1.0
    blocks = SequenceMatcher(None, want, got, autojunk=False).get_matching_blocks()
    return sum(b.size for b in blocks) / len(want)


@dataclass
class Score:
    lines: int = 0
    caught: int = 0
    by_kind: dict[str, list[int]] = field(default_factory=lambda: defaultdict(lambda: [0, 0]))
    start_errors: list[float] = field(default_factory=list)
    lingers: list[float] = field(default_factory=list)
    cues: int = 0
    phantom: int = 0

    def summary(self) -> dict[str, Any]:
        return {
            "caught": f"{self.caught}/{self.lines}",
            "by_kind": {k: f"{c}/{n}" for k, (c, n) in sorted(self.by_kind.items())},
            "start_error_median_s": round(statistics.median(self.start_errors), 2)
            if self.start_errors
            else None,
            "lingering_cues": sum(1 for x in self.lingers if x > LINGER_S),
            "worst_linger_s": round(max(self.lingers), 1) if self.lingers else 0.0,
            "cues": self.cues,
            "phantom_cues": self.phantom,
        }


def score(cues: list[TimedText], truth: list[dict[str, Any]], lang: str) -> Score:
    s = Score(lines=len(truth), cues=len(cues))
    for t in truth:
        near = [c for c in cues if c[0] < t["end"] + SLACK_S and c[1] > t["start"] - SLACK_S]
        ok = _coverage(t["text"], " ".join(c[2] for c in near), lang) >= CAUGHT
        s.caught += ok
        s.by_kind[t["kind"]][0] += ok
        s.by_kind[t["kind"]][1] += 1
        if ok:
            s.start_errors.append(abs(min(c[0] for c in near) - t["start"]))
    for c in cues:
        spoken = [t for t in truth if t["start"] < c[1] and t["end"] > c[0]]
        if not spoken:
            s.phantom += 1
            continue
        s.lingers.append(c[1] - max(t["end"] for t in spoken))
    return s
