"""Models: what this computer needs, what is already here, one button to download the rest."""

from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QProgressBar,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from livetrans.application.models import download, free_gb, is_downloaded, missing, profile_models, required
from livetrans.config.catalog import CANDIDATES, Candidate, cached_repos
from livetrans.config.hardware import detect
from livetrans.config.profiles import Profile
from livetrans.gui.icons import icon
from livetrans.gui.theme import status_color
from livetrans.gui.widgets import Card, Page, button, label, overlay_scrolling
from livetrans.i18n import _, ngettext


def stage_label(stage: str) -> str:
    names = {
        "stt": _("Speech recognition"),
        "aligner": _("Speech timing"),
        "mt": _("Translation"),
        "tts": _("Voice-over"),
        "isolator": _("Voice isolation"),
    }
    return names.get(stage, stage)


class _Bridge(QObject):
    started = Signal(str)
    finished = Signal(str, str)  # name, error ("" when it worked)
    all_done = Signal()


class ModelsPage(Page):
    changed = Signal()  # models were downloaded: the setup banner may go away

    def __init__(self, profile: Profile) -> None:
        super().__init__(
            _("Models"),
            _(
                "livetrans runs AI models on this computer. Download the ones marked ★ once; "
                "they stay on disk and work offline."
            ),
        )
        self.profile = profile
        self.bridge = _Bridge()
        self.bridge.started.connect(self._started)
        self.bridge.finished.connect(self._finished)
        self.bridge.all_done.connect(self._all_done)
        self._busy = False
        self._failed: list[str] = []  # messages of this round, shown together when it ends

        top = Card()
        row = QHBoxLayout()
        self.summary = label("", wrap=True)
        row.addWidget(self.summary, 1)
        self.get_all = button("", "primary", self.download_needed, icon_name="download")
        row.addWidget(self.get_all)
        top.layout_.addLayout(row)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setMaximumHeight(8)
        self.bar.hide()
        self.activity = label("", "hint")
        self.activity.hide()
        top.layout_.addWidget(self.bar)
        top.layout_.addWidget(self.activity)
        self.body.addWidget(top)

        self.table = QTableWidget(0, 5)
        overlay_scrolling(self.table)
        self.table.setHorizontalHeaderLabels(["", _("Model"), _("Used for"), _("Size"), _("Status")])
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for col in (0, 2, 3, 4):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setMinimumHeight(320)
        self.body.addWidget(self.table, 1)
        self.body.addWidget(
            label(_("Models without ★ are alternatives used for comparisons; you do not need them."), "hint")
        )
        self.refresh()

    # ------------------------------------------------------------------ state
    def needed(self) -> list[Candidate]:
        """Required models still missing (what the setup banner and "Download all" offer)."""
        return missing(required(self.profile))

    def refresh(self) -> None:
        wanted = profile_models(self.profile)
        cached = cached_repos()
        rows = sorted(CANDIDATES.values(), key=lambda c: (c.name not in wanted, c.stage, c.name))
        self.table.setRowCount(len(rows))
        for i, c in enumerate(rows):
            here = is_downloaded(c, cached)
            cells = [
                "★" if c.name in wanted else "",
                c.name,
                stage_label(c.stage),
                f"{c.size_mb / 1000:.1f} GB",
            ]
            for col, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if col == 1:
                    item.setToolTip(f"{c.repo}\n{c.license}\n{c.note}".strip())
                self.table.setItem(i, col, item)
            if here:
                item = QTableWidgetItem(icon("check", "ok", 14), _("On this computer"))
                item.setForeground(status_color("ok"))
                self.table.setItem(i, 4, item)
                self.table.removeCellWidget(i, 4)
            else:
                self.table.setItem(i, 4, QTableWidgetItem(""))
                get = button(_("Download"), icon_name="download")
                get.setEnabled(not self._busy)
                get.clicked.connect(lambda _c=False, name=c.name: self.download([name]))
                holder = QWidget()
                lay = QHBoxLayout(holder)
                lay.setContentsMargins(4, 0, 4, 0)
                lay.addWidget(get)
                lay.setAlignment(Qt.AlignmentFlag.AlignLeft)
                self.table.setCellWidget(i, 4, holder)
        need = self.needed()
        hw = detect().describe()
        if need:
            size = sum(c.size_mb for c in need) / 1000
            machine = _("This computer: {hw} · free disk {free:.0f} GB").format(hw=hw, free=free_gb())
            todo = ngettext(
                "{n} model still to download ({size:.1f} GB).",
                "{n} models still to download ({size:.1f} GB).",
                len(need),
            ).format(n=len(need), size=size)
            self.summary.setText(f"{machine}\n{todo}")
            self.get_all.setText(_("Download all ({size:.1f} GB)").format(size=size))
            self.get_all.show()
        else:
            machine = _("This computer: {hw} · free disk {free:.0f} GB").format(hw=hw, free=free_gb())
            self.summary.setText(f"{machine}\n{_('Everything this computer needs is downloaded.')}")
            self.get_all.hide()
        self.get_all.setEnabled(not self._busy)

    # --------------------------------------------------------------- download
    def download_needed(self) -> None:
        self.download([c.name for c in self.needed()])

    def download(self, names: list[str]) -> None:
        if self._busy or not names:
            return
        size = sum(CANDIDATES[n].size_mb for n in names) / 1000
        if free_gb() < size + 1:
            self.activity.setText(
                _("Not enough space: needs ~{need:.1f} GB, {free:.1f} GB free").format(
                    need=size, free=free_gb()
                )
            )
            self.activity.show()
            return
        self._failed = []
        self._busy = True
        self.bar.show()
        self.activity.show()
        self.refresh()

        def work() -> None:
            for name in names:
                self.bridge.started.emit(name)
                try:
                    download(CANDIDATES[name], self.profile)
                except Exception as exc:  # network / disk errors are shown, not raised
                    self.bridge.finished.emit(name, str(exc) or repr(exc))
                else:
                    self.bridge.finished.emit(name, "")
            self.bridge.all_done.emit()

        threading.Thread(target=work, daemon=True, name="download").start()

    def _started(self, name: str) -> None:
        c = CANDIDATES[name]
        self.activity.setText(
            _("Downloading {name} ({size:.1f} GB)… you can keep using the app.").format(
                name=name, size=c.size_mb / 1000
            )
        )

    def _finished(self, name: str, error: str) -> None:
        if error:
            self._failed.append(_("Could not download {name}: {error}").format(name=name, error=error))
            self.activity.setText(self._failed[-1])
        self.refresh()
        self.changed.emit()

    def _all_done(self) -> None:
        self._busy = False
        self.bar.hide()
        if self._failed:  # the next model's "Downloading…" had replaced them
            self.activity.setText("\n".join(self._failed))
        elif not self.needed():
            self.activity.setText(_("All set — every model this computer needs is here."))
        self.refresh()
        self.changed.emit()
