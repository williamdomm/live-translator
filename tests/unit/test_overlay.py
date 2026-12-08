"""Overlay widget smoke test on Qt's offscreen platform (no display needed)."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication

from livetrans.adapters.overlay.window import OverlaySink, SubtitleOverlay
from livetrans.domain.types import Segment


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


async def test_overlay_sink_shows_partial_then_final_with_source(qapp):
    window = SubtitleOverlay(hold_s=1)
    window.show()  # must be QWidget.show, not the sink's coroutine
    sink = OverlaySink(window, show_source=True)
    await sink.show(Segment(0, "I'm sorry.", translation="Anh xin", is_final=False))
    assert window._label.text() == "Anh xin"
    await sink.show(Segment(0, "I'm sorry.", translation="Anh xin lỗi <em>.", is_final=True))
    assert "&lt;em&gt;" in window._label.text() and "I&#x27;m sorry." in window._label.text()
    window.close()
