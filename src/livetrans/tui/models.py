"""Models screen: what this machine's profile needs, what is already on disk, download with a disk check."""

from __future__ import annotations

from typing import ClassVar

from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal
from textual.screen import Screen
from textual.widgets import Button, DataTable, Footer, Header, Label, RichLog

from livetrans.application.models import download, free_gb, is_downloaded, profile_models
from livetrans.config.catalog import CANDIDATES, cached_repos
from livetrans.i18n import _


class ModelsScreen(Screen[None]):
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "app.pop_screen", _("Back")),
        Binding("d", "download", _("Download selected model")),
        Binding("f5", "refresh", _("Refresh")),
    ]

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Label(id="models-info", classes="section-title")
        yield Label(_("★ = used by this machine's profile · select a row, then Download"), classes="hint")
        yield DataTable(id="models-table", cursor_type="row", zebra_stripes=True)
        with Horizontal(classes="buttons"):
            yield Button("⬇ " + _("Download selected model"), id="download", variant="primary")
            yield Button(_("Refresh"), id="refresh")
        yield RichLog(id="models-log", markup=True, wrap=True)
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#models-table", DataTable).add_columns(
            "", "Model", _("Task"), "MB", _("License"), _("Status"), _("Notes")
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
            state = _("[green]✓ downloaded[/]") if is_downloaded(c, cached) else _("[dim]– not downloaded[/]")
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
            _("Models · profile {profile} · free disk {free:.1f} GB").format(
                profile=profile.name, free=free_gb()
            )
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
            self.notify(
                _("Not enough space: needs ~{need:.1f} GB, {free:.1f} GB free").format(
                    need=need, free=free_gb()
                ),
                severity="error",
            )
            return
        self._log(_("Downloading [b]{name}[/b] (~{size} MB)…").format(name=name, size=c.size_mb))
        self._download(name)

    @work(thread=True, group="download")
    def _download(self, name: str) -> None:
        profile = self.app.profile  # type: ignore[attr-defined]
        try:
            where = download(CANDIDATES[name], profile)
        except Exception as exc:  # network / disk errors are shown, not raised
            self.app.call_from_thread(
                self._log, _("[red]Could not download {name}:[/] {error}").format(name=name, error=exc)
            )
            return
        self.app.call_from_thread(self._log, f"[green]✓[/] {name} → {where}")
        self.app.call_from_thread(self.action_refresh)

    def _log(self, message: str) -> None:
        self.query_one("#models-log", RichLog).write(message)
