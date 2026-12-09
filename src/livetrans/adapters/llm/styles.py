"""How a translation style reaches the model.

Hy-MT3 is a translation model: told in words to "keep the swearing" it barely changes, and the 1.8B model
starts translating the instruction itself (measured, `docs/style.md`). Two things do work:

1. Terminology. Hy-MT3 is trained to honour "X translates to Y" pairs, so a strong word found in the
   line is sent with the rendering the style wants (Vietnamese targets: `_TERMS`). This is the lever
   that holds up inside a full scene context.
2. Example lines in the wanted register, written in all four languages so they serve every pair (the
   source shown is never the target language). Weaker, but covers targets without a term list.

Ordinary lines are untouched: a term only appears when the line contains it.
"""

from __future__ import annotations

import re

from livetrans.domain.types import Lang, Style

# Strong words in the source -> Vietnamese rendering per style. Kept to words whose rendering does not
# depend on the sentence ("ass" was dropped: "get your ass over here" came out as "cái mông").
_TERMS: dict[Style, dict[str, str]] = {
    Style.UNCENSORED: {
        # English
        "what the fuck": "cái đéo gì",
        "what the hell": "cái đéo gì",
        "fuck": "địt",
        "fucking": "đéo",
        "fucked": "toang",
        "motherfucker": "thằng chó đẻ",
        "shit": "đù má",
        "bullshit": "xạo lồn",
        "piece of shit": "thằng chó",
        "son of a bitch": "đồ chó đẻ",
        "bitch": "con chó cái",
        "bastard": "thằng chó chết",
        "asshole": "thằng khốn nạn",
        "dumbass": "thằng ngu",
        "damn it": "mẹ kiếp",
        "goddamn": "mẹ kiếp",
        "whore": "con điếm",
        "slut": "con đĩ",
        # Japanese
        "クソ野郎": "thằng chó",
        "クソ": "đù má",
        "ちくしょう": "mẹ kiếp",
        "畜生": "mẹ kiếp",
        "バカ野郎": "thằng ngu",
        "ふざけんな": "giỡn mặt à",
        # Chinese
        "操你妈": "địt mẹ mày",
        "他妈的": "mẹ kiếp",
        "妈的": "đù má",
        "王八蛋": "thằng chó đẻ",
        "混蛋": "thằng khốn",
        "傻逼": "thằng ngu",
        "婊子": "con điếm",
        "给我滚": "cút mẹ mày đi",
        "狗屎": "cứt chó",
    },
    Style.CLEAN: {
        # English
        "shut the fuck up": "im đi",
        "what the fuck": "cái gì vậy",
        "what the hell": "cái gì vậy",
        "fucked": "tiêu rồi",
        "motherfucker": "tên khốn",
        "shit": "trời ơi",
        "bullshit": "vớ vẩn",
        "piece of shit": "đồ tồi",
        "son of a bitch": "đồ khốn",
        "bitch": "mụ ta",
        "bastard": "tên khốn",
        "asshole": "đồ tồi",
        "dumbass": "đồ ngốc",
        "damn it": "trời ạ",
        "goddamn": "trời ạ",
        "whore": "cô ta",
        "slut": "cô ta",
        # Japanese
        "クソ野郎": "đồ tồi",
        "クソ": "trời ạ",
        "ちくしょう": "trời ạ",
        "畜生": "trời ạ",
        # Chinese
        "操你妈": "đồ khốn",
        "他妈的": "trời ạ",
        "妈的": "trời ạ",
        "王八蛋": "đồ khốn",
        "傻逼": "đồ ngốc",
        "婊子": "mụ ta",
        "狗屎": "đồ bỏ đi",
    },
}
_LATIN = re.compile(r"[A-Za-z]")


def _found(term: str, text: str) -> bool:
    if _LATIN.search(term):  # whole words, any case
        return re.search(rf"(?<![A-Za-z]){re.escape(term)}(?![A-Za-z])", text, re.IGNORECASE) is not None
    return term in text  # Japanese / Chinese: no spaces between words


def style_terms(style: Style, text: str, target: Lang) -> dict[str, str]:
    """Terminology pairs for the strong words in `text` (Vietnamese targets; empty otherwise)."""
    if style is Style.NATURAL or target is not Lang.VI:
        return {}
    found = {term: vi for term, vi in _TERMS[style].items() if _found(term, text)}
    low = text.lower()
    # "妈的" inside "他妈的", "shit" inside "piece of shit": keep the longer term only, unless the short
    # one also occurs on its own somewhere else in the line.
    return {
        term: vi
        for term, vi in found.items()
        if not any(
            term != longer and term in longer and low.count(term) == low.count(longer) for longer in found
        )
    }


# The same three lines, said crudely (the source side for every style) ...
_CRUDE: list[dict[Lang, str]] = [
    {
        Lang.EN: "What the fuck are you doing?",
        Lang.VI: "Mày đang làm cái đéo gì thế?",
        Lang.JA: "てめぇ、何やってんだよ！",
        Lang.ZH: "你他妈在干什么？",
    },
    {
        Lang.EN: "Fuck you, asshole!",
        Lang.VI: "Địt mẹ mày, thằng chó!",
        Lang.JA: "ふざけんな、クソ野郎！",
        Lang.ZH: "操你妈，混蛋！",
    },
    {
        Lang.EN: "Shit, I'm screwed.",
        Lang.VI: "Đù má, tao toi rồi.",
        Lang.JA: "クソッ、終わった。",
        Lang.ZH: "妈的，我完蛋了。",
    },
]
# ... and the same three lines toned down for all audiences.
_CLEAN: list[dict[Lang, str]] = [
    {
        Lang.EN: "What on earth are you doing?",
        Lang.VI: "Anh đang làm cái quái gì thế?",
        Lang.JA: "一体何をしてるの？",
        Lang.ZH: "你到底在干什么？",
    },
    {
        Lang.EN: "Get lost, you jerk!",
        Lang.VI: "Biến đi, đồ tồi!",
        Lang.JA: "消えて、最低！",
        Lang.ZH: "走开，你这个讨厌鬼！",
    },
    {
        Lang.EN: "Oh no, I'm in trouble.",
        Lang.VI: "Trời ơi, tôi tiêu rồi.",
        Lang.JA: "しまった、まずい。",
        Lang.ZH: "糟了，我麻烦了。",
    },
]
_SOURCE_ORDER = [Lang.EN, Lang.JA, Lang.ZH, Lang.VI]


def style_examples(style: Style, target: Lang) -> list[tuple[str, str]]:
    """(source, translation) pairs that show the register; empty for the natural style."""
    if style is Style.NATURAL:
        return []
    targets = _CRUDE if style is Style.UNCENSORED else _CLEAN
    sources = [lang for lang in _SOURCE_ORDER if lang is not target]
    return [
        (crude[sources[i % len(sources)]], wanted[target])
        for i, (crude, wanted) in enumerate(zip(_CRUDE, targets, strict=True))
    ]


def examples_block(style: Style, target: Lang) -> str:
    pairs = style_examples(style, target)
    if not pairs:
        return ""
    rows = "\n".join(f"- {src} → {tgt}" for src, tgt in pairs)
    return f"Style examples, translate in the same register (not part of the scene):\n{rows}"
