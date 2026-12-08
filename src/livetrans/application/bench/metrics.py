"""Benchmark metrics from standard libraries.

- WER (vi, en) / CER (ja, zh) with jiwer, aggregated over all clips as total edits / total reference units.
- chrF with sacrebleu: a rough automatic MT signal. It rewards closeness to ONE reference, so it cannot
  judge naturalness or pronoun choice; the side-by-side review sheet (mt_review.md) is the real judge.
"""

from __future__ import annotations

import unicodedata

CHAR_LANGS = {"ja", "zh"}


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFC", text).lower()
    text = "".join(" " if unicodedata.category(ch).startswith("P") else ch for ch in text)
    return " ".join(text.split())


def error_units(hyp: str, ref: str, lang: str) -> tuple[int, int]:
    """Return (edits, reference length) in words, or characters for ja/zh."""
    import jiwer

    h, r = normalize(hyp), normalize(ref)
    if lang in CHAR_LANGS:
        h, r = h.replace(" ", ""), r.replace(" ", "")
        if not r:
            return len(h), 0
        chars = jiwer.process_characters(r, h or " ")
        s, d, i, hits = chars.substitutions, chars.deletions, chars.insertions, chars.hits
    else:
        if not r:
            return len(h.split()), 0
        words = jiwer.process_words(r, h or "<empty>")
        s, d, i, hits = words.substitutions, words.deletions, words.insertions, words.hits
    return s + d + i, hits + s + d


def chrf(hyp: str, ref: str) -> float:
    from sacrebleu.metrics import CHRF

    return float(CHRF().sentence_score(hyp, [ref]).score)


def pct(xs: list[float], q: float) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    return xs[min(len(xs) - 1, round(q * (len(xs) - 1)))]
