"""Live translation: what is playing right now, as subtitles over the video and/or a voice-over.

Live mode owns its own Qt event loop (overlay, region picker), so it runs as a child process; this page
starts it, shows its state, and stops it."""

from __future__ import annotations

import subprocess
import sys
import threading

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QPlainTextEdit,
)

from livetrans.application.live.launcher import live_command, live_environment
from livetrans.config.runtime import no_window_flags
from livetrans.config.settings import get_settings, save_preferences
from livetrans.domain.types import Lang
from livetrans.gui.widgets import (
    Card,
    Collapsible,
    Page,
    app_prefs,
    button,
    choice_button,
    form_layout,
    label,
    log_panel,
    overlay_scrolling,
    pref_bool,
    restyle,
    set_icon,
)
from livetrans.i18n import _
from livetrans.presentation.labels import LANG_LABELS, style_options

PRIVACY_URL = "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"


class _Bridge(QObject):
    line = Signal(str)
    ended = Signal(int)


class LivePage(Page):
    def __init__(self) -> None:
        super().__init__(
            _("Live translation"),
            _("Translate whatever is playing — a streaming site, a video player — as it plays."),
        )
        self.prefs = app_prefs()
        self.bridge = _Bridge()
        self.bridge.line.connect(self._line)
        self.bridge.ended.connect(self._ended)
        self._proc: subprocess.Popen[bytes] | None = None
        self._stopping = False  # stopped by the user: any exit code is fine

        self.body.addWidget(label(_("Listen to"), "section"))
        self.body.addLayout(self._source_choices())
        self.body.addWidget(self._options_card())
        if sys.platform == "darwin":
            self.body.addWidget(self._permission_note())
        self.body.addWidget(self._run_card())
        self.log_view = QPlainTextEdit()
        overlay_scrolling(self.log_view)
        self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(160)
        self.body.addWidget(Collapsible(_("Details"), log_panel(self.log_view)))
        self.body.addStretch(1)
        self._target_changed()
        run = QShortcut(QKeySequence("Ctrl+Return"), self)  # ⌘↩ on macOS: Start, or Stop while running
        run.activated.connect(self.start_btn.click)

    def _source_choices(self) -> QHBoxLayout:
        choices = QHBoxLayout()
        self.sources = QButtonGroup(self)
        for value, title, text in (
            ("audio", _("The sound"), _("Recognizes what is said. Works with any video.")),
            (
                "screen",
                _("On-screen subtitles"),
                _("Reads subtitles that are already shown (drag a box around them)."),
            ),
        ):
            choice = choice_button(title, text, "sound" if value == "audio" else "subtitles")
            choice.setProperty("value", value)
            self.sources.addButton(choice)
            choices.addWidget(choice)
        saved = str(self.prefs.value("live/source", "audio"))
        for b in self.sources.buttons():
            b.setChecked(b.property("value") == saved)

        return choices

    def _options_card(self) -> Card:
        card = Card()
        form = form_layout()
        self.target = QComboBox()
        for lang, name in LANG_LABELS.items():
            self.target.addItem(name, lang.value)
        if (i := self.target.findData(str(self.prefs.value("live/target", Lang.VI.value)))) >= 0:
            self.target.setCurrentIndex(i)
        self.target.currentIndexChanged.connect(self._target_changed)
        form.addRow(_("Translate into"), self.target)
        outputs = QHBoxLayout()
        self.out_text = QCheckBox(_("Subtitles over the video"))
        self.out_speech = QCheckBox(_("Voice-over"))
        self.out_text.setChecked(pref_bool(self.prefs, "live/subtitles", True))
        self.out_speech.setChecked(pref_bool(self.prefs, "live/voice_over", False))
        outputs.setSpacing(20)
        outputs.addWidget(self.out_text)
        outputs.addWidget(self.out_speech)
        outputs.addStretch(1)
        form.addRow(_("Show as"), outputs)
        self.style_box = QComboBox()
        for text, value in style_options():
            self.style_box.addItem(text, value)
        if (i := self.style_box.findData(get_settings().style.value)) >= 0:
            self.style_box.setCurrentIndex(i)
        form.addRow(_("Style"), self.style_box)
        self.show_source = QCheckBox(_("Also show the original line"))
        self.show_source.setChecked(pref_bool(self.prefs, "live/show_source", False))
        form.addRow("", self.show_source)
        card.layout_.addLayout(form)

        return card

    def _permission_note(self) -> Card:
        note = Card()
        row = QHBoxLayout()
        row.addWidget(
            label(
                _(
                    "macOS asks once for Screen & System Audio Recording permission. "
                    "DRM-protected films usually capture as a black screen."
                ),
                "hint",
                wrap=True,
            ),
            1,
        )
        row.addWidget(button(_("Open Privacy settings"), on_click=self._open_privacy, icon_name="open"))
        note.layout_.addLayout(row)

        return note

    def _run_card(self) -> Card:
        run = Card()
        row = QHBoxLayout()
        self.state = label(_("Not running."), "section")
        row.addWidget(self.state, 1)
        self.start_btn = button(_("Start"), "primary", self._start_or_stop, icon_name="play")
        self.start_btn.setMinimumWidth(130)
        row.addWidget(self.start_btn)
        run.layout_.addLayout(row)
        return run

    def _target_changed(self) -> None:
        vi = self.target.currentData() == Lang.VI.value
        self.out_speech.setEnabled(vi)
        if not vi:
            self.out_speech.setChecked(False)

    def _open_privacy(self) -> None:
        QDesktopServices.openUrl(QUrl(PRIVACY_URL))

    # -------------------------------------------------------------------- run
    def _start_or_stop(self) -> None:
        if self._proc is not None:
            self.stop()
            return
        outputs = [k for k, box in (("text", self.out_text), ("speech", self.out_speech)) if box.isChecked()]
        if not outputs:
            self.state.setText(_("Choose subtitles, voice-over or both."))
            return
        checked = self.sources.checkedButton()
        source = str(checked.property("value")) if checked else "audio"
        style = str(self.style_box.currentData())
        if style != get_settings().style.value:
            save_preferences(style=style)
        for key, value in (
            ("live/source", source),
            ("live/target", self.target.currentData()),
            ("live/subtitles", self.out_text.isChecked()),
            ("live/voice_over", self.out_speech.isChecked()),
            ("live/show_source", self.show_source.isChecked()),
        ):
            self.prefs.setValue(key, value)
        cmd = live_command(
            source, str(self.target.currentData()), outputs, self.show_source.isChecked(), True, style
        )
        self.log_view.appendPlainText("$ livetrans " + " ".join(cmd[cmd.index("live") :]))
        self._proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,  # closed to stop it, see application.live.launcher
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env=live_environment(NO_COLOR="1"),
            creationflags=no_window_flags(),
        )
        self._set_running(True)
        proc = self._proc

        def read() -> None:
            assert proc.stdout is not None
            for raw in proc.stdout:
                self.bridge.line.emit(raw.decode("utf-8", errors="replace").rstrip())
            self.bridge.ended.emit(proc.wait())

        threading.Thread(target=read, daemon=True, name="live-output").start()

    def stop(self) -> None:
        if self._proc and self._proc.poll() is None:
            self._stopping = True
            if self._proc.stdin:
                self._proc.stdin.close()
            self.state.setText(_("Stopping…"))

    def _line(self, text: str) -> None:
        if text:
            self.log_view.appendPlainText(text)

    def _ended(self, code: int) -> None:
        self._proc = None
        self._set_running(False)
        ok = self._stopping or code == 0
        self._stopping = False
        self.state.setText(_("Stopped.") if ok else _("Stopped with an error — see Details."))

    def _set_running(self, running: bool) -> None:
        self.start_btn.setText(_("Stop") if running else _("Start"))
        self.start_btn.setProperty("role", "danger" if running else "primary")
        set_icon(self.start_btn, "stop" if running else "play")
        restyle(self.start_btn)
        if running:
            self.state.setText(_("Running — play your video. Subtitles appear over it."))
        for w in (self.target, self.out_text, self.out_speech, self.style_box, self.show_source):
            w.setEnabled(not running)
        for b in self.sources.buttons():
            b.setEnabled(not running)
