"""Subtitle files through pysubs2 (SRT/ASS/SSA/VTT) with charset-normalizer for unknown encodings."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from livetrans.config.files import write_text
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
    text = " ".join(text.split())
    if lang in (Lang.JA, Lang.ZH) or len(text) <= width:
        return text
    spaces = [i for i, ch in enumerate(text) if ch == " "]
    if not spaces:
        return text
    cut = min(spaces, key=lambda i: abs(i - len(text) / 2))
    return text[:cut] + "\n" + text[cut + 1 :]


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
    write_text(path, json.dumps([asdict(c) for c in cues], ensure_ascii=False, indent=1))


def load_json(path: Path) -> list[Cue]:
    return [Cue(**d) for d in json.loads(path.read_text(encoding="utf-8"))]


# ---- language helpers ---------------------------------------------------------------------
_CODES = {
    Lang.VI: ("vie", "vi", "vn"),
    Lang.EN: ("eng", "en"),
    Lang.JA: ("jpn", "ja", "jp"),
    Lang.ZH: ("chi", "zho", "zh", "chs", "cht", "cmn", "cn"),
}


def lang_from_tag(tag: str | None) -> Lang | None:
    if not tag:
        return None
    tag = re.split(r"[-_]", tag.lower())[0]  # a region or script may follow: ja-JP, en_US, zh-Hant
    return next((lang for lang, codes in _CODES.items() if tag in codes), None)


def iso639_2(lang: Lang) -> str:
    return _CODES[lang][0]
