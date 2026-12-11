"""Labels and formatting shared by the terminal UI and the desktop app. Built on call, so they follow the
chosen UI language."""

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


def stage_names() -> dict[str, str]:
    return {
        "speech": _("Recognizing speech"),
        "translate": _("Translating"),
        "voice-over": _("Making the voice-over"),
    }


def source_names() -> dict[str, str]:
    return {
        "sidecar": _("sidecar subtitles"),
        "stream": _("subtitles in the video"),
        "audio": _("audio"),
    }


def rough_duration(seconds: float) -> str:
    if seconds < 90:
        return _("~{n} s").format(n=max(1, round(seconds)))
    if seconds < 5400:
        return _("~{n} min").format(n=round(seconds / 60))
    return _("~{n:.1f} h").format(n=seconds / 3600)
