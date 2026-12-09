"""Language guess from the writing system: enough to tell vi / en / ja / zh apart."""

from __future__ import annotations

import re

from livetrans.domain.types import Lang

_VI_MARKS = re.compile(r"[ăâđêôơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ]", re.IGNORECASE)


def detect_lang(sample: str) -> Lang:
    """Script-based guess, enough to tell our four languages apart."""
    if re.search(r"[぀-ヿ]", sample):
        return Lang.JA
    if len(re.findall(r"[一-鿿]", sample)) > len(sample) * 0.2:
        return Lang.ZH
    if len(_VI_MARKS.findall(sample)) > len(sample) * 0.02:
        return Lang.VI
    return Lang.EN
