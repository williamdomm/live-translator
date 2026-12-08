"""Subtitle files through pysubs2 (SRT/ASS/SSA/VTT) with charset-normalizer for unknown encodings."""

from __future__ import annotations

import json
import re
import textwrap
from dataclasses import asdict, dataclass
from pathlib import Path

from livetrans.domain.types import Lang
from livetrans.errors import MediaError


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


def _decode(raw: bytes) -> str:
    from charset_normalizer import from_bytes

    best = from_bytes(raw).best()
    if best is None:
        raise MediaError("cannot detect the subtitle text encoding")
    return str(best)


def parse_subtitles(text: str, fmt: str | None = None) -> list[Cue]:
    import pysubs2

    subs = pysubs2.SSAFile.from_string(text, format_=fmt)
    cues = []
    for ev in subs:
        if ev.is_comment:
            continue
        body = " ".join(ev.plaintext.split())  # tags removed by pysubs2, line breaks -> spaces
        if body:
            cues.append(Cue(ev.start / 1000, ev.end / 1000, body))
    return cues


def read_subtitles(path: Path) -> list[Cue]:
    try:
        return parse_subtitles(_decode(path.read_bytes()))
    except MediaError:
        raise
    except Exception as exc:  # pysubs2 raises several format-specific errors
        raise MediaError(f"cannot read subtitles {path.name}: {exc}") from exc


def wrap(text: str, lang: Lang, width: int = 42) -> str:
    """At most two lines for readability; CJK text is not wrapped on spaces."""
    if lang in (Lang.JA, Lang.ZH) or len(text) <= width:
        return text
    lines = textwrap.wrap(text, width=max(width, (len(text) + 1) // 2 + 1))
    return "\n".join(lines[:2] + ([" ".join(lines[2:])] if len(lines) > 2 else []))


def write_srt(cues: list[Cue], path: Path, lang: Lang, bilingual: bool = False) -> None:
    import pysubs2

    subs = pysubs2.SSAFile()
    for c in cues:
        body = wrap(c.translation or c.text, lang)
        if bilingual and c.translation:
            body += "\n" + c.text
        subs.append(
            pysubs2.SSAEvent(
                start=round(c.start * 1000), end=round(c.end * 1000), text=body.replace("\n", r"\N")
            )
        )
    subs.save(str(path), format_="srt", encoding="utf-8")


def save_json(cues: list[Cue], path: Path) -> None:
    path.write_text(json.dumps([asdict(c) for c in cues], ensure_ascii=False, indent=1), encoding="utf-8")


def load_json(path: Path) -> list[Cue]:
    return [Cue(**d) for d in json.loads(path.read_text(encoding="utf-8"))]


# ---- language helpers ---------------------------------------------------------------------
_CODES = {
    Lang.VI: ("vie", "vi"),
    Lang.EN: ("eng", "en"),
    Lang.JA: ("jpn", "ja", "jp"),
    Lang.ZH: ("chi", "zho", "zh", "chs", "cht", "cmn", "zh-cn", "zh-tw", "zh-hans", "zh-hant"),
}


def lang_from_tag(tag: str | None) -> Lang | None:
    if not tag:
        return None
    tag = tag.lower()
    return next((lang for lang, codes in _CODES.items() if tag in codes), None)


def iso639_2(lang: Lang) -> str:
    return _CODES[lang][0]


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
