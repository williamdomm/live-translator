"""Translate videos: drop files, check the few options that matter, press Start.

Each video is planned (source, language, lines, time) as soon as it is added, so the list shows what will
happen before anything runs. Model downloads are offered once, at Start, with their size."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, Qt, Signal
from PySide6.QtGui import (
    QAction,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDragMoveEvent,
    QDropEvent,
    QKeySequence,
    QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractScrollArea,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QRadioButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from livetrans.adapters.platform.places import videos_folder
from livetrans.application.batch.discover import VIDEO_EXT, find_videos
from livetrans.application.batch.job import BatchOptions, Plan
from livetrans.application.batch.runner import (
    BatchForm,
    FormError,
    Level,
    Outcome,
    check,
    plan_all,
    profile_for,
    remember,
    run_batch,
)
from livetrans.application.models import batch_needs, free_gb, missing
from livetrans.config.profiles import Profile, Quality
from livetrans.config.settings import get_settings
from livetrans.domain.progress import RateMeter, format_duration
from livetrans.domain.types import Lang, Style
from livetrans.gui.widgets import (
    Card,
    Collapsible,
    DropZone,
    Page,
    ProgressCell,
    VideoCell,
    app_prefs,
    button,
    dropped_paths,
    form_layout,
    label,
    log_panel,
    open_path,
    overlay_scrolling,
    pref_bool,
    restyle,
    set_icon,
)
from livetrans.i18n import _, ngettext
from livetrans.presentation.labels import (
    LANG_LABELS,
    rough_duration,
    source_names,
    stage_names,
    style_options,
)

COLUMNS = 2  # video (name + details), progress


@dataclass
class Row:
    path: Path
    plan: Plan | None = None
    status: str = ""
    kind: str = "idle"  # idle | running | ok | error | warning
    outputs: dict[str, Path] | None = None
    fraction: float | None = None  # share of this video done while it runs (None: no bar)
    stages: tuple[tuple[str, float], ...] = ()  # (stage, share of the video's work), in order

    def advance(self, stage: str, done: int, total: int) -> None:
        """Turn a stage's progress into the share of the whole video that is done."""
        before = 0.0
        for name, share in self.stages:
            if name == stage:
                self.fraction = before + share * done / max(total, 1)
                return
            before += share


def stage_shares(plan: Plan, voice_over: bool) -> tuple[tuple[str, float], ...]:
    """Rough share of a video's work per stage, so its bar moves evenly from 0 to 100 %."""
    stages = [("speech", 0.35), ("translate", 0.65)] if plan.source == "audio" else [("translate", 1.0)]
    if voice_over:
        stages = [(name, share * 0.7) for name, share in stages] + [("voice-over", 0.3)]
    return tuple(stages)


class _Bridge(QObject):
    """Signals emitted from worker threads; Qt delivers them on the UI thread."""

    planned = Signal(int, list)  # generation, list[Plan]
    message = Signal(str, str)  # text, level
    progress = Signal(int, str, int, int)  # index, stage, done, total
    started = Signal(int)
    finished = Signal(int, object, object)  # index, outputs | None, error | None
    done = Signal(str)  # outcome


class _Events:
    """BatchEvents for the runner, forwarded through the bridge."""

    def __init__(self, bridge: _Bridge) -> None:
        self.bridge = bridge

    def message(self, text: str, level: Level = "info") -> None:
        self.bridge.message.emit(text, level)

    def progress(self, index: int, stage: str, done: int, total: int) -> None:
        self.bridge.progress.emit(index, stage, done, total)

    def video_started(self, index: int, plan: Plan) -> None:
        self.bridge.started.emit(index)

    def video_finished(self, index: int, outputs: dict[str, Path] | None, error: str | None) -> None:
        self.bridge.finished.emit(index, outputs, error)


class BatchPage(Page):
    def __init__(self, profile: Profile) -> None:
        super().__init__(
            _("Translate videos"),
            _("Whole films into subtitles (.srt) and an optional Vietnamese voice-over, on this computer."),
        )
        self.base_profile = profile
        self.rows: list[Row] = []
        self.prefs = app_prefs()
        self.bridge = _Bridge()
        self.bridge.planned.connect(self._planned)
        self.bridge.message.connect(self._log)
        self.bridge.progress.connect(self._progress)
        self.bridge.started.connect(self._started)
        self.bridge.finished.connect(self._finished)
        self.bridge.done.connect(self._done)
        self._generation = 0
        self._cancel = threading.Event()
        self._running = False
        self._run_rows: list[int] = []  # table rows of the plans being run, in order
        self._meter = RateMeter()
        self._last_out: Path | None = None

        self.drop = DropZone(self._choose_files, self._choose_folder)
        self.drop.dropped.connect(self.add_paths)
        self.setAcceptDrops(True)  # files dropped anywhere on the page are added, not only on the zone
        add = QShortcut(QKeySequence(QKeySequence.StandardKey.Open), self)  # ⌘O / Ctrl+O, only on this page
        add.activated.connect(self._choose_files)
        run = QShortcut(QKeySequence("Ctrl+Return"), self)  # ⌘↩ on macOS: Start, or Stop while running
        run.activated.connect(self._press_start)
        self.body.addWidget(self.drop)

        middle = QHBoxLayout()
        middle.setSpacing(14)
        queue, options = self._queue_panel(), self._options_panel()
        queue.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )  # never grows with names
        middle.addWidget(queue, 3)
        middle.addWidget(options, 2)
        self.body.addLayout(middle, 1)
        self.body.addWidget(self._run_bar())
        self.log_view = QPlainTextEdit()
        overlay_scrolling(self.log_view)
        self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(140)
        self.body.addWidget(Collapsible(_("Details"), log_panel(self.log_view)))
        self._refresh_buttons()
        self._summary()

    def _press_start(self) -> None:
        if self.start_btn.isEnabled():
            self.start_btn.click()

    # ------------------------------------------------------------------ drops anywhere on the page
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802 - Qt override
        if not self._running and dropped_paths(event):
            event.acceptProposedAction()
            self.drop.set_active(True)

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:  # noqa: N802 - Qt override
        if not self._running and dropped_paths(event):
            event.acceptProposedAction()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:  # noqa: N802 - Qt override
        self.drop.set_active(False)

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802 - Qt override
        self.drop.set_active(False)
        if not self._running and (paths := dropped_paths(event)):
            event.acceptProposedAction()
            self.add_paths(paths)

    # ------------------------------------------------------------------ layout
    def _queue_panel(self) -> QWidget:
        card = Card()
        head = QHBoxLayout()
        self.queue_title = label(_("Videos"), "section")
        head.addWidget(self.queue_title)
        head.addStretch(1)
        self.clear_btn = button(_("Clear list"), "link", self.clear)
        head.addWidget(self.clear_btn)
        card.layout_.addLayout(head)
        self.table = QTableWidget(0, COLUMNS)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setSizeAdjustPolicy(QAbstractScrollArea.SizeAdjustPolicy.AdjustIgnored)
        overlay_scrolling(self.table)
        self.table.setHorizontalHeaderLabels([_("Video"), _("Progress")])
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.setColumnWidth(1, 205)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(62)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._row_menu)
        self.table.doubleClicked.connect(lambda index: self._open_row(index.row()))
        self.table.setMinimumHeight(180)
        remove = QAction(self.table)
        remove.setShortcuts(
            [QKeySequence(QKeySequence.StandardKey.Delete), QKeySequence(Qt.Key.Key_Backspace)]
        )
        remove.triggered.connect(self.remove_selected)
        self.table.addAction(remove)
        card.layout_.addWidget(self.table)
        self.empty_hint = label(_("No videos yet — drop some above."), "hint")
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card.layout_.addWidget(self.empty_hint, 1)
        return card

    def _options_panel(self) -> QWidget:
        card = Card()
        card.layout_.addWidget(label(_("Options"), "section"))
        form = form_layout()

        self.target = QComboBox()
        for lang, name in LANG_LABELS.items():
            self.target.addItem(name, lang.value)
        self._select(self.target, str(self.prefs.value("batch/target", Lang.VI.value)))
        self.target.currentIndexChanged.connect(self._options_changed)
        form.addRow(_("Translate into"), self.target)

        outputs = QHBoxLayout()
        self.out_text = QCheckBox(_("Subtitles"))
        self.out_speech = QCheckBox(_("Voice-over"))
        self.out_text.setChecked(pref_bool(self.prefs, "batch/subtitles", True))
        self.out_speech.setChecked(pref_bool(self.prefs, "batch/voice_over", False))
        outputs.setSpacing(20)
        for box in (self.out_text, self.out_speech):
            box.toggled.connect(self._options_changed)
            outputs.addWidget(box)
        outputs.addStretch(1)
        form.addRow(_("Create"), outputs)

        form.addRow(_("Save results"), self._where())
        card.layout_.addLayout(form)

        card.layout_.addWidget(Collapsible(_("More options"), self._more_options()))
        card.layout_.addStretch(1)
        return card

    def _where(self) -> QVBoxLayout:
        where = QVBoxLayout()
        self.next_to = QRadioButton(_("Next to each video"))
        self.in_folder = QRadioButton()
        group = QButtonGroup(self)
        group.addButton(self.next_to)
        group.addButton(self.in_folder)
        folder_row = QHBoxLayout()
        folder_row.setSpacing(12)  # on Windows the radio's label otherwise runs into the button
        self.in_folder.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        folder_row.addWidget(self.in_folder)
        folder_row.addWidget(button(_("Choose…"), on_click=self._choose_out_dir, icon_name="folder"))
        folder_row.addStretch(1)
        where.addWidget(self.next_to)
        where.addLayout(folder_row)
        saved = get_settings().batch_out_dir
        self._out_dir: Path | None = saved
        self._show_out_dir()
        (self.in_folder if saved else self.next_to).setChecked(True)
        self.in_folder.toggled.connect(self._out_choice)
        return where

    def _more_options(self) -> QWidget:
        more = QWidget()
        more_form = form_layout()
        more.setLayout(more_form)
        more_form.setContentsMargins(0, 4, 0, 0)
        self.source = QComboBox()
        self.source.addItem(_("Detect automatically"), "auto")
        for lang, name in LANG_LABELS.items():
            self.source.addItem(name, lang.value)
        self.source.currentIndexChanged.connect(self._options_changed)
        more_form.addRow(_("Original language"), self.source)
        self.style_box = QComboBox()
        for text, value in style_options():
            self.style_box.addItem(text, value)
        self._select(self.style_box, get_settings().style.value)
        more_form.addRow(_("Style"), self.style_box)
        self.quality = QComboBox()
        self.quality.addItem(_("Recommended for this computer"), "auto")
        self.quality.addItem(_("Fast (Hy-MT3-1.8B)"), Quality.FAST.value)
        self.quality.addItem(_("Best (Hy-MT3-7B)"), Quality.BEST.value)
        self.quality.setToolTip(_("Best is much slower on a graphics card with 2 GB of memory."))
        self._select(self.quality, str(self.prefs.value("batch/quality", "auto")))
        self.quality.currentIndexChanged.connect(self._options_changed)
        more_form.addRow(_("Quality"), self.quality)
        self.bilingual = QCheckBox(_("Show the original line under each subtitle"))
        self.scenes = QCheckBox(_("Detect scene cuts (slower, better context)"))
        self.mux = QCheckBox(_("Also make a video file (.mkv) with the new tracks"))
        # remembered between sessions; "Start over" is not, so a later run never redoes work by surprise
        for box, key in ((self.bilingual, "bilingual"), (self.scenes, "scenes"), (self.mux, "mkv")):
            box.setChecked(pref_bool(self.prefs, f"batch/{key}", False))
            box.toggled.connect(lambda on, key=key: self.prefs.setValue(f"batch/{key}", on))
        self.force = QCheckBox(_("Start over (ignore earlier results)"))
        self.force.toggled.connect(self._options_changed)
        for box in (self.bilingual, self.mux, self.scenes, self.force):
            more_form.addRow("", box)
        return more

    def _run_bar(self) -> QWidget:
        bar = Card()
        row = QHBoxLayout()
        texts = QVBoxLayout()
        self.status = label(_("Add videos to begin."))
        self.status.setProperty("role", "section")
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setMaximumHeight(8)
        texts.addWidget(self.status)
        texts.addWidget(self.progress)
        row.addLayout(texts, 1)
        self.open_btn = button(_("Open results"), on_click=self._open_results, icon_name="open")
        self.open_btn.hide()
        self.start_btn = button(_("Start"), "primary", self._start_or_stop, icon_name="play")
        self.start_btn.setMinimumWidth(130)
        row.addWidget(self.open_btn)
        row.addWidget(self.start_btn)
        bar.layout_.addLayout(row)
        return bar

    # ------------------------------------------------------------------ queue
    def _choose_files(self) -> None:
        patterns = " ".join(f"*{ext}" for ext in sorted(VIDEO_EXT))
        files, _filter = QFileDialog.getOpenFileNames(
            self, _("Add videos"), str(self._last_dir()), f"{_('Videos')} ({patterns})"
        )
        self.add_paths([Path(f) for f in files])

    def _choose_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, _("Add a folder of videos"), str(self._last_dir()))
        if folder:
            self.add_paths([Path(folder)])

    def _last_dir(self) -> Path:
        saved = Path(str(self.prefs.value("batch/last_dir", "")))
        return saved if str(saved) not in ("", ".") and saved.is_dir() else videos_folder()

    def add_paths(self, paths: list[Path]) -> None:
        if self._running:
            return
        videos = find_videos(paths, strict=False)  # folders are searched; other files are ignored
        new = [v for v in videos if v not in {r.path for r in self.rows}]
        if paths:
            self.prefs.setValue("batch/last_dir", str(paths[0] if paths[0].is_dir() else paths[0].parent))
        if not new:
            self._toast(_("No new videos there") if paths else "")
            return
        for v in new:
            self.rows.append(Row(v, status=_("Checking…")))
            self._add_table_row()
        self._replan()

    def queued(self) -> list[Path]:
        return [r.path for r in self.rows]

    def _add_table_row(self) -> None:
        n = self.table.rowCount()
        self.table.insertRow(n)
        for col in range(COLUMNS):
            self.table.setItem(n, col, QTableWidgetItem(""))  # selection and the context menu use items
        self.table.setCellWidget(n, 0, VideoCell(self.rows[n].path.name))
        self.table.setCellWidget(n, 1, ProgressCell())
        self._draw_row(n)

    def remove_selected(self) -> None:
        if self._running:
            return
        for index in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(index)
            del self.rows[index]
        self._refresh_buttons()
        self._summary()

    def clear(self) -> None:
        if self._running:
            return
        self.rows.clear()
        self.table.setRowCount(0)
        self._refresh_buttons()
        self._summary()

    def _row_menu(self, pos: QPoint) -> None:
        index = self.table.indexAt(pos).row()
        if index >= 0:
            self._menu_for(index).exec(self.table.viewport().mapToGlobal(pos))

    def _menu_for(self, index: int) -> QMenu:
        if index not in {i.row() for i in self.table.selectedIndexes()}:
            self.table.selectRow(index)  # the menu acts on the row under the pointer, not an older selection
        menu = QMenu(self)
        row = self.rows[index]
        if row.outputs:
            menu.addAction(_("Open results folder"), lambda: self._open_row(index))
        menu.addAction(_("Show the video in its folder"), lambda: open_path(row.path))
        if not self._running:
            menu.addAction(_("Remove from the list"), self.remove_selected)
        return menu

    def _open_row(self, index: int) -> None:
        row = self.rows[index]
        if row.outputs:
            open_path(next(iter(row.outputs.values())))

    # ---------------------------------------------------------------- options
    @staticmethod
    def _select(combo: QComboBox, value: str) -> None:
        if (i := combo.findData(value)) >= 0:
            combo.setCurrentIndex(i)

    def _out_choice(self, in_folder: bool) -> None:
        if in_folder and self._out_dir is None:
            self._choose_out_dir()

    def _choose_out_dir(self) -> None:
        start = str(self._out_dir or self._last_dir())
        folder = QFileDialog.getExistingDirectory(self, _("Save results in"), start)
        if folder:
            self._out_dir = Path(folder)
            self.in_folder.setChecked(True)
        elif self._out_dir is None:
            self.next_to.setChecked(True)
        self._show_out_dir()

    def set_out_dir(self, folder: Path | None) -> None:
        """The results folder chosen on the Settings page."""
        self._out_dir = folder
        (self.in_folder if folder else self.next_to).setChecked(True)
        self._show_out_dir()

    def _show_out_dir(self) -> None:
        if self._out_dir:
            self.in_folder.setText(_("In {folder}").format(folder=self._out_dir.name or str(self._out_dir)))
            self.in_folder.setToolTip(str(self._out_dir))
        else:
            self.in_folder.setText(_("In a folder I choose"))

    def form(self) -> BatchForm:
        outputs = {k for k, box in (("text", self.out_text), ("speech", self.out_speech)) if box.isChecked()}
        source = str(self.source.currentData())
        quality = str(self.quality.currentData())
        return BatchForm(
            videos=[r.path for r in self.rows],
            target=Lang(str(self.target.currentData())),
            source=None if source == "auto" else Lang(source),
            outputs=frozenset(outputs),
            style=Style(str(self.style_box.currentData())),
            quality=None if quality == "auto" else Quality(quality),
            out_dir=str(self._out_dir) if self.in_folder.isChecked() and self._out_dir else "",
            bilingual=self.bilingual.isChecked(),
            scene_detect=self.scenes.isChecked(),
            force=self.force.isChecked(),
            mux=self.mux.isChecked(),
        )

    def profile(self) -> Profile:
        return profile_for(self.base_profile, self.form().quality)

    def _options_changed(self) -> None:
        vi = self.target.currentData() == Lang.VI.value
        self.out_speech.setEnabled(vi)
        self.out_speech.setToolTip("" if vi else _("Voice-over is only available in Vietnamese for now"))
        if not vi:
            self.out_speech.setChecked(False)
        self.prefs.setValue("batch/target", self.target.currentData())
        self.prefs.setValue("batch/subtitles", self.out_text.isChecked())
        self.prefs.setValue("batch/voice_over", self.out_speech.isChecked())
        self.prefs.setValue("batch/quality", self.quality.currentData())
        self._replan()

    def _options(self) -> BatchOptions | None:
        form = self.form()
        if not form.videos:
            form.videos = [Path("any video")]  # plan options before the first video is added
        try:
            return check(form)
        except FormError as exc:
            self._toast(str(exc), "warning")
            return None

    # ------------------------------------------------------------------ plans
    def _replan(self) -> None:
        """Plan every video again in the background (the options decide the source and the estimate)."""
        self._refresh_buttons()
        if not self.rows or self._running:
            self._summary()
            return
        opts = self._options()
        if opts is None:
            return
        self._generation += 1
        generation, videos, profile = self._generation, [r.path for r in self.rows], self.profile()

        def work() -> None:
            plans = plan_all(videos, opts, profile, _Events(self.bridge))
            self.bridge.planned.emit(generation, plans)

        threading.Thread(target=work, daemon=True, name="plan").start()

    def _planned(self, generation: int, plans: list[Plan]) -> None:
        if generation != self._generation or self._running:
            return  # the list or the options changed meanwhile
        by_path = {p.video: p for p in plans}
        for i, row in enumerate(self.rows):
            row.plan = by_path.get(row.path)
            if row.kind not in ("ok",):
                row.status, row.kind = (_("Ready"), "idle") if row.plan else (_("Cannot read"), "error")
            self._draw_row(i)
        self._summary()

    def _draw_row(self, i: int) -> None:
        row = self.rows[i]
        plan = row.plan
        video, progress = self.table.cellWidget(i, 0), self.table.cellWidget(i, 1)
        if isinstance(video, VideoCell):
            facts = (
                [
                    _("{n} min").format(n=round(plan.info.duration / 60)),
                    source_names()[plan.source],
                    _("takes {time}").format(time=rough_duration(plan.est_s)),
                ]
                if plan
                else []
            )
            video.name.extra_tip = "\n".join([str(row.path.parent), *(plan.notes if plan else [])])
            video.name.setText(row.path.name)
            video.meta.setText("  ·  ".join(facts))
        if isinstance(progress, ProgressCell):
            progress.show_state(row.status, row.kind, row.fraction)

    def _summary(self) -> None:
        self.drop.set_compact(bool(self.rows))
        self.empty_hint.setVisible(not self.rows)
        self.table.setVisible(bool(self.rows))
        self.queue_title.setText(
            ngettext("{n} video", "{n} videos", len(self.rows)).format(n=len(self.rows))
            if self.rows
            else _("Videos")
        )
        if self._running:
            return
        planned = [r.plan for r in self.rows if r.plan]
        if not self.rows:
            self.status.setText(_("Add videos to begin."))
        elif planned:
            total = sum(p.est_s for p in planned)
            self.status.setText(_("Ready · rough estimate {time}").format(time=rough_duration(total)))
        else:
            self.status.setText(_("Checking the videos…"))

    # -------------------------------------------------------------------- run
    def _start_or_stop(self) -> None:
        if self._running:
            self._cancel.set()
            self.start_btn.setEnabled(False)
            self.status.setText(_("Stopping after the current line — finished work is kept."))
            return
        opts = self._options()
        plans = [r.plan for r in self.rows if r.plan]
        if opts is None or not plans:
            if not plans:
                self._toast(_("Add videos first, or wait until they are checked"), "warning")
            return
        profile = self.profile()
        allow_download = self._confirm_downloads(plans, opts, profile)
        if allow_download is None:
            return
        remember(opts)
        self._run_rows = [i for i, r in enumerate(self.rows) if r.plan]
        for i in self._run_rows:
            row = self.rows[i]
            assert row.plan is not None
            row.status, row.kind, row.outputs, row.fraction = _("Waiting"), "idle", None, None
            row.stages = stage_shares(row.plan, "speech" in opts.to)
            if cell := self.table.cellWidget(i, 1):
                cell.setToolTip("")  # an earlier run's error
            self._draw_row(i)
        self._meter = RateMeter()
        self._cancel.clear()
        self._set_running(True)
        self._last_out = opts.out_dir

        def work() -> None:
            outcome: Outcome = "failed"
            try:
                outcome = run_batch(
                    plans, opts, profile, _Events(self.bridge), self._cancel, allow_download=allow_download
                )
            finally:
                self.bridge.done.emit(outcome)

        threading.Thread(target=work, daemon=True, name="batch").start()

    def _confirm_downloads(self, plans: list[Plan], opts: BatchOptions, profile: Profile) -> bool | None:
        """True when the run may download models (the user agreed), False when none are missing, None to
        cancel."""
        to_translate = [p for p in plans if not p.existing_target or opts.force]  # the rest is reused
        needs = batch_needs(
            profile,
            audio=any(p.source == "audio" for p in to_translate),
            speech="speech" in opts.to,
            translate=bool(to_translate),
        )
        absent = missing(needs)
        if not absent:
            return False
        total = sum(c.size_mb for c in absent) / 1000
        free = free_gb()
        lines = "\n".join(f"•  {c.name}  ({c.size_mb / 1000:.1f} GB)" for c in absent)
        if free < total + 1:
            QMessageBox.warning(
                self,
                _("Not enough disk space"),
                _(
                    "These models are needed ({need:.1f} GB) but only {free:.1f} GB is free:\n\n{models}"
                ).format(need=total, free=free, models=lines),
            )
            return None
        answer = QMessageBox.question(
            self,
            _("Download models?"),
            _(
                "This run needs models that are not on this computer yet:\n\n{models}\n\n"
                "About {need:.1f} GB in total ({free:.0f} GB free). They are downloaded once and kept."
            ).format(models=lines, need=total, free=free),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
        )
        return True if answer == QMessageBox.StandardButton.Yes else None

    def _set_running(self, running: bool) -> None:
        self._running = running
        self.start_btn.setText(_("Stop") if running else _("Start"))
        self.start_btn.setProperty("role", "danger" if running else "primary")
        set_icon(self.start_btn, "stop" if running else "play")
        restyle(self.start_btn)
        self.start_btn.setEnabled(True)
        self.drop.setEnabled(not running)
        self.clear_btn.setEnabled(not running)
        self.open_btn.setVisible(False)
        if running:
            self.progress.setRange(0, 0)  # busy until the first progress report

    def _started(self, index: int) -> None:
        i = self._run_rows[index]
        row = self.rows[i]
        row.status, row.kind, row.fraction = _("Starting…"), "running", 0.0
        self._draw_row(i)
        if item := self.table.item(i, 0):
            self.table.scrollToItem(item)
        self._overall(index, row.path.name)

    def _progress(self, index: int, stage: str, done: int, total: int) -> None:
        i = self._run_rows[index]
        row = self.rows[i]
        row.advance(stage, done, total)
        name = stage_names().get(stage, stage)
        row.status = f"{name} · {100 * (row.fraction or 0):.0f}%"
        self._draw_row(i)
        self._overall(index, row.path.name)

    def _overall(self, index: int, name: str) -> None:
        """The run as a whole: videos weighted by their estimated time, one bar and one time left."""
        rows = [self.rows[i] for i in self._run_rows]
        weights = [max(r.plan.est_s if r.plan else 1.0, 1.0) for r in rows]
        done = sum(
            w * (1.0 if r.kind in ("ok", "error", "warning") else (r.fraction or 0.0))
            for r, w in zip(rows, weights, strict=True)
        )
        share = done / sum(weights)
        self._meter.update(share * 1000)
        self.progress.setRange(0, 1000)
        self.progress.setValue(round(share * 1000))
        text = _("{i} of {n} · {name} · {pct:.0f}% in total").format(
            i=index + 1, n=len(rows), name=name, pct=100 * share
        )
        if (eta := self._meter.eta(1000 - share * 1000)) is not None and share < 1 and eta >= 5:
            text += " · " + _("about {time} left").format(time=format_duration(eta))
        self.status.setText(text)

    def _finished(self, index: int, outputs: dict[str, Path] | None, error: str | None) -> None:
        i = self._run_rows[index]
        row = self.rows[i]
        if outputs:
            row.status, row.kind, row.outputs, row.fraction = _("Done"), "ok", outputs, 1.0
        elif error == _("Stopped"):
            row.status, row.kind = _("Stopped · continues next time"), "warning"
        else:
            row.status, row.kind, row.fraction = _("Failed — see Details"), "error", None
            if cell := self.table.cellWidget(i, 1):
                cell.setToolTip(error or "")
        self._draw_row(i)
        self._overall(index, row.path.name)

    def _done(self, outcome: str) -> None:
        self._set_running(False)
        self.progress.setRange(0, 1)
        self.progress.setValue(1 if outcome == "done" else 0)
        ran = [self.rows[i] for i in self._run_rows]  # not the videos that could not even be read
        finished = [r for r in ran if r.outputs]
        failed = sum(1 for r in ran if r.kind == "error")
        if outcome == "stopped":
            text = _("Stopped. Press Start to continue where it left off.")
        elif outcome == "failed":
            text = _("Could not finish — see Details.")
        elif failed:
            text = _("Finished with {n} failed — see Details.").format(n=failed)
        else:
            text = ngettext(
                "Done: {n} video translated.", "Done: {n} videos translated.", len(finished)
            ).format(n=len(finished))
        self.status.setText(text)
        self.open_btn.setVisible(bool(finished))
        if window := self.window():
            QApplication.alert(window)  # bounce the Dock icon / flash the taskbar when in the background

    def _open_results(self) -> None:
        if self._last_out:
            open_path(self._last_out)
        elif done := [r for r in self.rows if r.outputs]:
            open_path(next(iter(done[0].outputs.values())))  # type: ignore[union-attr]

    # ---------------------------------------------------------------- helpers
    def _refresh_buttons(self) -> None:
        if not self._running:
            self.start_btn.setEnabled(bool(self.rows))
        self.clear_btn.setVisible(bool(self.rows))

    def _toast(self, text: str, level: str = "info") -> None:
        if text:
            self.status.setText(text)
            if level != "info":
                self._log(text, level)

    def _log(self, text: str, level: str = "info") -> None:
        prefix = {"error": "✗ ", "warning": "! ", "ok": "✓ ", "title": "── "}.get(level, "")
        self.log_view.appendPlainText(prefix + text.strip())
