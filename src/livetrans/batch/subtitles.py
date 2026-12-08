"""SRT reading/writing and small text helpers for batch mode."""

from __future__ import annotations

import json
import re
import textwrap
from dataclasses import asdict, dataclass
from pathlib import Path

from ..core.types import Lang

_TIME = re.compile(r"(\d+):(\d{2}):(\d{2})[,.](\d{1,3})")
_TAGS = re.compile(r"<[^>]+>|\{\\[^}]*\}")  # <i>, <font ...>, {\an8}


@dataclass
class Cue:
    start: float  # seconds
    end: float
    text: str
    translation: str | None = None
    speaker: str | None = None

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


def _t(s: str) -> float:
    m = _TIME.search(s)
    if not m:
        raise ValueError(f"bad SRT time: {s!r}")
    h, mi, se, ms = m.groups()
    return int(h) * 3600 + int(mi) * 60 + int(se) + int(ms.ljust(3, "0")) / 1000


def _fmt(t: float) -> str:
    ms = max(0, round(t * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def clean(text: str) -> str:
    return " ".join(_TAGS.sub("", text).split())


def parse_srt(text: str) -> list[Cue]:
    cues = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("﻿", "").strip()):
        lines = [l for l in block.split("\n") if l.strip()]
        idx = next((i for i, l in enumerate(lines) if "-->" in l), None)
        if idx is None:
            continue
        a, b = lines[idx].split("-->", 1)
        body = clean(" ".join(lines[idx + 1:]))
        if body:
            cues.append(Cue(_t(a), _t(b), body))
    return cues


def read_srt(path: Path) -> list[Cue]:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-16", "cp1252", "gb18030", "shift_jis"):
        try:
            return parse_srt(raw.decode(enc))
        except (UnicodeDecodeError, ValueError):
            continue
    raise ValueError(f"cannot decode subtitle file {path}")


def wrap(text: str, lang: Lang, width: int = 42) -> str:
    """At most two lines for readability; CJK text is not wrapped on spaces."""
    if lang in (Lang.JA, Lang.ZH) or len(text) <= width:
        return text
    lines = textwrap.wrap(text, width=max(width, (len(text) + 1) // 2 + 1))
    return "\n".join(lines[:2] + ([" ".join(lines[2:])] if len(lines) > 2 else []))


def write_srt(cues: list[Cue], path: Path, lang: Lang, bilingual: bool = False) -> None:
    out = []
    for i, c in enumerate(cues, 1):
        body = wrap(c.translation or c.text, lang)
        if bilingual and c.translation:
            body += "\n" + c.text
        out.append(f"{i}\n{_fmt(c.start)} --> {_fmt(c.end)}\n{body}\n")
    path.write_text("\n".join(out), encoding="utf-8")


def save_json(cues: list[Cue], path: Path) -> None:
    path.write_text(json.dumps([asdict(c) for c in cues], ensure_ascii=False, indent=1), encoding="utf-8")


def load_json(path: Path) -> list[Cue]:
    return [Cue(**d) for d in json.loads(path.read_text(encoding="utf-8"))]


# ---- language helpers ---------------------------------------------------------------------
_ISO3 = {Lang.VI: ("vie", "vi"), Lang.EN: ("eng", "en"), Lang.JA: ("jpn", "ja", "jp"),
         Lang.ZH: ("chi", "zho", "zh", "chs", "cht", "cmn", "zh-cn", "zh-tw", "zh-hans", "zh-hant")}


def lang_from_tag(tag: str | None) -> Lang | None:
    if not tag:
        return None
    tag = tag.lower()
    return next((lang for lang, codes in _ISO3.items() if tag in codes), None)


def iso639_2(lang: Lang) -> str:
    return _ISO3[lang][0]


_VI_MARKS = re.compile(r"[ăâđêôơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ]", re.I)


def detect_lang(sample: str) -> Lang:
    """Script-based guess, good enough to tell our four languages apart."""
    if re.search(r"[぀-ヿ]", sample):
        return Lang.JA
    han = len(re.findall(r"[一-鿿]", sample))
    if han > len(sample) * 0.2:
        return Lang.ZH
    if len(_VI_MARKS.findall(sample)) > len(sample) * 0.02:
        return Lang.VI
    return Lang.EN
