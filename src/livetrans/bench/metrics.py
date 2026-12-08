"""Dependency-free text metrics.

- WER for space-separated languages (vi, en), CER for ja/zh.
- chrF (character n-gram F-score, n=6, beta=2): a rough automatic signal for MT.
  It rewards closeness to ONE reference, so it cannot judge naturalness or
  pronoun choice; the human review sheet (mt_review.md) is the real judge.
"""

from __future__ import annotations

import statistics
import unicodedata
from collections import Counter

CHAR_LANGS = {"ja", "zh"}


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFC", text).lower()
    text = "".join(" " if unicodedata.category(ch).startswith("P") else ch for ch in text)
    return " ".join(text.split())


def edit_distance(a: list[str], b: list[str]) -> int:
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def error_units(hyp: str, ref: str, lang: str) -> tuple[int, int]:
    """Return (edits, reference length) in words, or characters for ja/zh."""
    h, r = normalize(hyp), normalize(ref)
    if lang in CHAR_LANGS:
        hs, rs = list(h.replace(" ", "")), list(r.replace(" ", ""))
    else:
        hs, rs = h.split(), r.split()
    return edit_distance(hs, rs), len(rs)


def chrf(hyp: str, ref: str, n: int = 6, beta: float = 2.0) -> float:
    h, r = normalize(hyp).replace(" ", ""), normalize(ref).replace(" ", "")
    precs, recs = [], []
    for k in range(1, n + 1):
        hg = Counter(h[i:i + k] for i in range(len(h) - k + 1))
        rg = Counter(r[i:i + k] for i in range(len(r) - k + 1))
        if not hg or not rg:
            continue
        match = sum((hg & rg).values())
        precs.append(match / sum(hg.values()))
        recs.append(match / sum(rg.values()))
    if not precs:
        return 0.0
    p, rc = statistics.fmean(precs), statistics.fmean(recs)
    if p + rc == 0:
        return 0.0
    b2 = beta * beta
    return 100 * (1 + b2) * p * rc / (b2 * p + rc)


def pct(xs: list[float], q: float) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    return xs[min(len(xs) - 1, round(q * (len(xs) - 1)))]
