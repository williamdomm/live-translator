"""Settings: app language, where results go, and what livetrans chose for this computer."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QComboBox, QFileDialog, QHBoxLayout

from livetrans import __version__
from livetrans.config.catalog import CANDIDATES
from livetrans.config.hardware import detect
from livetrans.config.profiles import Profile
from livetrans.config.settings import get_settings, save_preferences
from livetrans.gui.widgets import Card, Page, button, form_layout, label, open_path
from livetrans.i18n import LANGUAGES, _

RELEASES_URL = "https://github.com/williamdomm/live-translator/releases"


class SettingsPage(Page):
    language_changed = Signal(str)
    out_dir_changed = Signal(object)  # Path, or None for next to each video

    def __init__(self, profile: Profile) -> None:
        super().__init__(_("Settings"), _("Everything here is remembered for next time."))
        settings = get_settings()

        general = Card()
        general.layout_.addWidget(label(_("General"), "section"))
        form = form_layout()
        self.language = QComboBox()
        for code, name in LANGUAGES.items():
            self.language.addItem(name, code)
        self.language.setCurrentIndex(max(0, self.language.findData(settings.ui_language)))
        self.language.currentIndexChanged.connect(self._language)
        form.addRow(_("App language"), self.language)

        out_row = QHBoxLayout()
        self.out_label = label("")
        out_row.addWidget(self.out_label, 1)
        out_row.addWidget(button(_("Choose…"), on_click=self._choose_out, icon_name="folder"))
        out_row.addWidget(button(_("Next to each video"), on_click=lambda: self._set_out(None)))
        form.addRow(_("Results of video translation"), out_row)
        self._show_out(settings.batch_out_dir)
        general.layout_.addLayout(form)
        self.body.addWidget(general)

        machine = Card()
        machine.layout_.addWidget(label(_("This computer"), "section"))
        hw = detect()
        mt = CANDIDATES[profile.mt]
        facts = [
            (_("Detected"), hw.describe()),
            (_("Translation model"), f"{mt.name} ({mt.size_mb / 1000:.1f} GB)"),
            (_("Scenes translated at once"), str(profile.mt_slots)),
            (
                _("Recognition and translation"),
                _("side by side") if profile.overlap_stages else _("one after the other"),
            ),
        ]
        facts_form = form_layout()
        for name, value in facts:
            facts_form.addRow(name, label(value))
        machine.layout_.addLayout(facts_form)
        machine.layout_.addWidget(
            label(_("livetrans picks these from the computer's memory and graphics card."), "hint", wrap=True)
        )
        self.body.addWidget(machine)

        folders = Card()
        folders.layout_.addWidget(label(_("Folders"), "section"))
        row = QHBoxLayout()
        row.addWidget(
            button(
                _("Open models folder"), on_click=lambda: open_path(settings.models_dir), icon_name="folder"
            )
        )
        row.addWidget(
            button(
                _("Open logs folder"),
                on_click=lambda: open_path(settings.models_dir.parent / "logs"),
                icon_name="folder",
            )
        )
        row.addStretch(1)
        folders.layout_.addLayout(row)
        self.body.addWidget(folders)
        about = QHBoxLayout()
        self.version = label(_("livetrans {version}").format(version=__version__), "hint")
        about.addWidget(self.version)
        about.addWidget(button(_("Releases"), "link", lambda: QDesktopServices.openUrl(QUrl(RELEASES_URL))))
        about.addStretch(1)
        self.body.addLayout(about)
        self.body.addStretch(1)

    def _language(self) -> None:
        code = str(self.language.currentData())
        if code != get_settings().ui_language:
            save_preferences(ui_language=code)
            self.language_changed.emit(code)

    def _choose_out(self) -> None:
        start = str(get_settings().batch_out_dir or Path.home())
        folder = QFileDialog.getExistingDirectory(self, _("Save results in"), start)
        if folder:
            self._set_out(Path(folder))

    def _set_out(self, folder: Path | None) -> None:
        save_preferences(batch_out_dir=folder)
        self._show_out(folder)
        self.out_dir_changed.emit(folder)

    def refresh(self) -> None:
        """A run started on the Translate videos page may have saved another results folder."""
        self._show_out(get_settings().batch_out_dir)

    def _show_out(self, folder: Path | None) -> None:
        self.out_label.setText(str(folder) if folder else _("Next to each video"))
