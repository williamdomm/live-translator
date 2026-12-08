"""Start screen: pick a mode."""

from __future__ import annotations

from typing import ClassVar

from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Static

from livetrans.tui.status import free_gb

TITLE = r"""
 _ _           _
| (_)_   _____| |_ _ __ __ _ _ __  ___
| | \ \ / / _ \ __| '__/ _` | '_ \/ __|
| | |\ V /  __/ |_| | | (_| | | | \__ \
|_|_| \_/ \___|\__|_|  \__,_|_| |_|___/
"""

CARDS = {
    "batch": "🎬  Dịch video\n\nCả phim → phụ đề .srt,\nthuyết minh, file .mkv",
    "live": "🎧  Dịch trực tiếp\n\nĐang xem → phụ đề đè\nlên video / thuyết minh",
    "models": "🧠  Model\n\nXem, tải model\ncho máy này",
}


class HomeScreen(Screen[None]):
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("b", "open('batch')", "Dịch video"),
        Binding("l", "open('live')", "Dịch trực tiếp"),
        Binding("m", "open('models')", "Model"),
        Binding("q", "app.quit", "Thoát"),
    ]

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Vertical(id="home"):
            yield Static(TITLE, id="title")
            yield Static("Dịch phim ngay trên máy · Việt · Anh · Nhật · Trung", id="tagline")
            yield Static(id="sysinfo")
            with Horizontal(id="cards"):
                for key, label in CARDS.items():
                    yield Button(label, id=f"go-{key}", classes="card", variant="primary")
        yield Footer()

    def on_screen_resume(self) -> None:
        profile = self.app.profile  # type: ignore[attr-defined]
        self.query_one("#sysinfo", Static).update(
            f"Cấu hình: [b]{profile.name}[/b] · dịch bằng {profile.mt} · ổ đĩa trống {free_gb():.1f} GB"
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id and event.button.id.startswith("go-"):
            self.action_open(event.button.id.removeprefix("go-"))

    def action_open(self, name: str) -> None:
        self.app.push_screen(name)
