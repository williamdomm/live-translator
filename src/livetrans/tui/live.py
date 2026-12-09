"""Live screen: choose source / outputs, start and stop `livetrans live` and follow its log.

Live mode owns a Qt event loop (overlay, region picker), so it runs as a child process instead of inside
the terminal UI's own loop.
"""

from __future__ import annotations

import asyncio
import os
import sys
from typing import ClassVar

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import Button, Checkbox, Footer, Header, Label, RichLog, Select

from livetrans.config.settings import get_settings, save_preferences
from livetrans.domain.types import Lang
from livetrans.i18n import _
from livetrans.tui.labels import LANG_LABELS, style_options

HELP = _(
    "Needs [b]Screen Recording[/b] permission for this terminal (macOS: System Settings → Privacy & "
    "Security). The 'on-screen subtitles' source asks you to drag a box around the subtitles. "
    "DRM-protected films usually capture as a black screen."
)


def live_command(
    source: str,
    target: str,
    outputs: list[str],
    show_source: bool,
    download: bool,
    style: str = "natural",
) -> list[str]:
    cmd = [
        sys.executable,
        "-m",
        "livetrans",
        "live",
        "--source",
        source,
        "--to",
        ",".join(outputs),
        "--target",
        target,
        "--style",
        style,
    ]
    if show_source:
        cmd.append("--show-source")
    if download:
        cmd.append("--download")
    return cmd


class LiveScreen(Screen[None]):
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "app.pop_screen", _("Back")),
        Binding("r", "start", _("Start")),
        Binding("s", "stop", _("Stop")),
    ]

    def __init__(self) -> None:
        super().__init__()
        self._proc: asyncio.subprocess.Process | None = None

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Vertical(id="live-form"):
            yield Label(_("Live translation"), classes="section-title")
            yield Label(HELP, classes="hint")
            with Horizontal(classes="row"):
                yield Select(
                    [
                        (_("System sound (works with headphones)"), "audio"),
                        (_("On-screen subtitles (OCR)"), "screen"),
                    ],
                    value="audio",
                    allow_blank=False,
                    id="source",
                )
                yield Select(
                    [(v, k.value) for k, v in LANG_LABELS.items()], value="vi", allow_blank=False, id="target"
                )
                yield Select(style_options(), value=get_settings().style.value, allow_blank=False, id="style")
            with Horizontal(classes="row"):
                yield Checkbox(_("Subtitles over the video"), value=True, id="out-text")
                yield Checkbox(_("Voice-over"), value=False, id="out-speech")
                yield Checkbox(_("Show original line"), value=False, id="show-source")
                yield Checkbox(_("Allow model downloads"), value=False, id="download")
            with Horizontal(classes="buttons"):
                yield Button(_("▶ Start"), id="start", variant="success")
                yield Button(_("■ Stop"), id="stop", variant="error", disabled=True)
        yield RichLog(id="live-log", markup=True, wrap=True)
        yield Footer()

    @on(Button.Pressed, "#start")
    def action_start(self) -> None:
        if self._proc is not None:
            return
        outputs = [
            k
            for k, cid in (("text", "#out-text"), ("speech", "#out-speech"))
            if self.query_one(cid, Checkbox).value
        ]
        target = str(self.query_one("#target", Select).value)
        style = str(self.query_one("#style", Select).value)
        if style != get_settings().style.value:
            save_preferences(style=style)  # remembered for next time
        if not outputs:
            self.notify(_("Choose at least one output"), severity="error")
            return
        if "speech" in outputs and target != Lang.VI.value:
            self.notify(_("Voice-over is only available in Vietnamese for now"), severity="error")
            return
        cmd = live_command(
            str(self.query_one("#source", Select).value),
            target,
            outputs,
            self.query_one("#show-source", Checkbox).value,
            self.query_one("#download", Checkbox).value,
            style,
        )
        self._follow(cmd)

    @work(exclusive=True, group="live")
    async def _follow(self, cmd: list[str]) -> None:
        log = self.query_one("#live-log", RichLog)
        log.write(Text("$ livetrans " + " ".join(cmd[3:]), style="dim"))
        env = {**os.environ, "PYTHONUNBUFFERED": "1", "COLUMNS": "110"}
        self._proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, env=env
        )
        self._toggle(running=True)
        assert self._proc.stdout is not None
        try:
            async for raw in self._proc.stdout:
                log.write(Text.from_ansi(raw.decode("utf-8", errors="replace").rstrip()))
            code = await self._proc.wait()
            log.write(Text(_("stopped (code {code})").format(code=code), style="yellow" if code else "green"))
        finally:
            self._proc = None
            self._toggle(running=False)

    @on(Button.Pressed, "#stop")
    def action_stop(self) -> None:
        if self._proc and self._proc.returncode is None:
            self._proc.terminate()

    def on_unmount(self) -> None:
        self.action_stop()

    def _toggle(self, running: bool) -> None:
        self.query_one("#start", Button).disabled = running
        self.query_one("#stop", Button).disabled = not running
