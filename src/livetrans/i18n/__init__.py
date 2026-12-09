"""The app's own text in English (the source strings) or Vietnamese.

Standard gettext: code marks strings with `_()` / `ngettext()`, translations live in
`locales/<lang>/LC_MESSAGES/livetrans.po`. The .po file is compiled in memory with Babel when the
language is chosen, so there is no build step and no binary .mo in the repository. Update the catalog
after changing strings: see CONTRIBUTING.md (pybabel extract / update).
"""

from __future__ import annotations

import gettext
from importlib import resources
from io import BytesIO

LANGUAGES = {"en": "English", "vi": "Tiếng Việt"}
DOMAIN = "livetrans"


class _State:
    translations: gettext.NullTranslations | None = None


def _load(lang: str) -> gettext.NullTranslations:
    if lang == "en":
        return gettext.NullTranslations()  # source strings are English
    from babel.messages.mofile import write_mo
    from babel.messages.pofile import read_po

    po = resources.files(__name__).joinpath(f"locales/{lang}/LC_MESSAGES/{DOMAIN}.po")
    with po.open("rb") as f:
        catalog = read_po(f, locale=lang)
    buf = BytesIO()
    write_mo(buf, catalog)
    buf.seek(0)
    return gettext.GNUTranslations(buf)


def set_language(lang: str) -> None:
    if lang not in LANGUAGES:
        raise ValueError(f"unsupported UI language: {lang}")
    _State.translations = _load(lang)


def _translations() -> gettext.NullTranslations:
    if _State.translations is None:  # first use: the language the user saved (or LIVETRANS_UI_LANGUAGE)
        from livetrans.config.settings import get_settings

        set_language(get_settings().ui_language)
    assert _State.translations is not None
    return _State.translations


def _(message: str) -> str:
    return _translations().gettext(message)


def ngettext(singular: str, plural: str, n: int) -> str:
    return _translations().ngettext(singular, plural, n)
