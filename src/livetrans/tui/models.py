"""Models screen: what this machine's profile needs, what is already on disk, download with a disk check."""

from __future__ import annotations

from typing import ClassVar

from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal
from textual.screen import Screen
from textual.widgets import Button, DataTable, Footer, Header, Label, RichLog

from livetrans.config.catalog import CANDIDATES
from livetrans.tui.status import cached_repos, download, free_gb, is_downloaded, profile_models


class ModelsScreen(Screen[None]):
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "app.pop_screen", "Quay lại"),
        Binding("d", "download", "Tải model đang chọn"),
        Binding("f5", "refresh", "Làm mới"),
    ]

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Label(id="models-info", classes="section-title")
        yield Label("★ = cấu hình máy này dùng · chọn một dòng rồi bấm Tải", classes="hint")
        yield DataTable(id="models-table", cursor_type="row", zebra_stripes=True)
        with Horizontal(classes="buttons"):
            yield Button("⬇ Tải model đang chọn", id="download", variant="primary")
            yield Button("Làm mới", id="refresh")
        yield RichLog(id="models-log", markup=True, wrap=True)
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#models-table", DataTable).add_columns(
            "", "Model", "Việc", "MB", "Giấy phép", "Trạng thái", "Ghi chú"
        )
        self.action_refresh()

    @on(Button.Pressed, "#refresh")
    def action_refresh(self) -> None:
        profile = self.app.profile  # type: ignore[attr-defined]
        wanted = profile_models(profile)
        cached = cached_repos()
        table = self.query_one("#models-table", DataTable)
        table.clear()
        for c in sorted(CANDIDATES.values(), key=lambda c: (c.name not in wanted, c.stage, c.name)):
            state = "[green]✓ đã tải[/]" if is_downloaded(c, cached) else "[dim]– chưa tải[/]"
            table.add_row(
                "★" if c.name in wanted else "",
                c.name,
                c.stage,
                str(c.size_mb),
                c.license,
                state,
                c.note,
                key=c.name,
            )
        self.query_one("#models-info", Label).update(
            f"Model · cấu hình {profile.name} · ổ đĩa trống {free_gb():.1f} GB"
        )

    @on(Button.Pressed, "#download")
    def action_download(self) -> None:
        table = self.query_one("#models-table", DataTable)
        if table.row_count == 0:
            return
        name = str(table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value)
        c = CANDIDATES[name]
        need = c.size_mb / 1000 * 1.1
        if free_gb() < need + 1:
            self.notify(f"Không đủ chỗ: cần ~{need:.1f} GB, còn {free_gb():.1f} GB", severity="error")
            return
        self._log(f"Đang tải [b]{name}[/b] (~{c.size_mb} MB)…")
        self._download(name)

    @work(thread=True, group="download")
    def _download(self, name: str) -> None:
        profile = self.app.profile  # type: ignore[attr-defined]
        try:
            where = download(CANDIDATES[name], profile)
        except Exception as exc:  # network / disk errors are shown, not raised
            self.app.call_from_thread(self._log, f"[red]Không tải được {name}:[/] {exc}")
            return
        self.app.call_from_thread(self._log, f"[green]✓[/] {name} → {where}")
        self.app.call_from_thread(self.action_refresh)

    def _log(self, message: str) -> None:
        self.query_one("#models-log", RichLog).write(message)
