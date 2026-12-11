"""Start screen: pick a mode."""

from __future__ import annotations

from typing import ClassVar

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Label, Select, Static

from livetrans.application.models import free_gb
from livetrans.config.settings import get_settings, save_preferences
from livetrans.i18n import LANGUAGES, _

TITLE = r"""
 _ _           _
| (_)_   _____| |_ _ __ __ _ _ __  ___
| | \ \ / / _ \ __| '__/ _` | '_ \/ __|
| | |\ V /  __/ |_| | | (_| | | | \__ \
|_|_| \_/ \___|\__|_|  \__,_|_| |_|___/
"""

CARDS = {
    "batch": _("🎬  Translate videos\n\nWhole film → .srt subtitles,\nvoice-over, .mkv file"),
    "live": _("🎧  Live translation\n\nWhat's playing → subtitles\nover the video / voice-over"),
    "models": _("🧠  Models\n\nSee and download models\nfor this machine"),
}


class HomeScreen(Screen[None]):
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("b", "open('batch')", _("Translate videos")),
        Binding("l", "open('live')", _("Live translation")),
        Binding("m", "open('models')", _("Models")),
        Binding("g", "switch_language", "English / Tiếng Việt"),
        Binding("q", "app.quit", _("Quit")),
    ]

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Vertical(id="home"):
            yield Static(TITLE, id="title")
            yield Static(
                _("Translate films on your own machine · Vietnamese · English · Japanese · Chinese"),
                id="tagline",
            )
            yield Static(id="sysinfo")
            with Horizontal(id="ui-language-row"):
                yield Label("🌐 " + _("App language"))
                yield Select(
                    [(name, code) for code, name in LANGUAGES.items()],
                    value=get_settings().ui_language,
                    allow_blank=False,
                    id="ui-language",
                )
            with Horizontal(id="cards"):
                for key, label in CARDS.items():
                    yield Button(label, id=f"go-{key}", classes="card", variant="primary")
        yield Footer()

    def on_screen_resume(self) -> None:
        profile = self.app.profile  # type: ignore[attr-defined]
        self.query_one("#sysinfo", Static).update(
            _("Profile: [b]{profile}[/b] · translating with {model} · free disk {free:.1f} GB").format(
                profile=profile.name, model=profile.mt, free=free_gb()
            )
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id and event.button.id.startswith("go-"):
            self.action_open(event.button.id.removeprefix("go-"))

    def action_open(self, name: str) -> None:
        self.app.push_screen(name)

    @on(Select.Changed, "#ui-language")
    def _language_chosen(self, event: Select.Changed) -> None:
        if event.value != get_settings().ui_language:
            self._relaunch_in(str(event.value))

    def action_switch_language(self) -> None:
        self._relaunch_in("vi" if get_settings().ui_language == "en" else "en")

    def _relaunch_in(self, lang: str) -> None:
        from livetrans.tui.app import RELAUNCH

        save_preferences(ui_language=lang)
        self.app.exit(RELAUNCH)
