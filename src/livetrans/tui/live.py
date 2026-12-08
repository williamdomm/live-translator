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

from livetrans.domain.types import Lang
from livetrans.tui.batch import LANG_LABELS

HELP = (
    "Cần quyền [b]Screen Recording[/b] cho terminal này (macOS: System Settings → Privacy & Security). "
    "Nguồn 'phụ đề trên màn hình' sẽ hỏi bạn kéo chọn vùng phụ đề. Phim có DRM thường chụp ra màn hình đen."
)


def live_command(
    source: str, target: str, outputs: list[str], show_source: bool, download: bool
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
    ]
    if show_source:
        cmd.append("--show-source")
    if download:
        cmd.append("--download")
    return cmd


class LiveScreen(Screen[None]):
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "app.pop_screen", "Quay lại"),
        Binding("r", "start", "Bắt đầu"),
        Binding("s", "stop", "Dừng"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self._proc: asyncio.subprocess.Process | None = None

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Vertical(id="live-form"):
            yield Label("Dịch trực tiếp", classes="section-title")
            yield Label(HELP, classes="hint")
            with Horizontal(classes="row"):
                yield Select(
                    [("Âm thanh hệ thống (cả tai nghe)", "audio"), ("Phụ đề trên màn hình (OCR)", "screen")],
                    value="audio",
                    allow_blank=False,
                    id="source",
                )
                yield Select(
                    [(v, k.value) for k, v in LANG_LABELS.items()], value="vi", allow_blank=False, id="target"
                )
            with Horizontal(classes="row"):
                yield Checkbox("Phụ đề đè lên video", value=True, id="out-text")
                yield Checkbox("Thuyết minh", value=False, id="out-speech")
                yield Checkbox("Hiện câu gốc", value=False, id="show-source")
                yield Checkbox("Cho phép tải model", value=False, id="download")
            with Horizontal(classes="buttons"):
                yield Button("▶ Bắt đầu", id="start", variant="success")
                yield Button("■ Dừng", id="stop", variant="error", disabled=True)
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
        if not outputs:
            self.notify("Chọn ít nhất một đầu ra", severity="error")
            return
        if "speech" in outputs and target != Lang.VI.value:
            self.notify("Thuyết minh hiện chỉ có tiếng Việt", severity="error")
            return
        cmd = live_command(
            str(self.query_one("#source", Select).value),
            target,
            outputs,
            self.query_one("#show-source", Checkbox).value,
            self.query_one("#download", Checkbox).value,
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
            log.write(Text(f"đã dừng (mã {code})", style="yellow" if code else "green"))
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
