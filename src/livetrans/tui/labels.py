"""Choice lists shared by the screens; built on call so they follow the chosen UI language."""

from __future__ import annotations

from livetrans.domain.types import Lang, Style
from livetrans.i18n import _

LANG_LABELS = {Lang.VI: "Tiếng Việt", Lang.EN: "English", Lang.JA: "日本語", Lang.ZH: "中文"}


def style_options() -> list[tuple[str, str]]:
    return [
        (_("Natural"), Style.NATURAL.value),
        (_("Uncensored: keep the swearing"), Style.UNCENSORED.value),
        (_("Family-friendly: tone it down"), Style.CLEAN.value),
    ]
