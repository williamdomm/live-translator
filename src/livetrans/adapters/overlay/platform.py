"""OS-specific window tweaks Qt does not expose.

- Hide the overlay from screen capture, so OCR never reads our own translation back
  (Windows: SetWindowDisplayAffinity; macOS: NSWindow.sharingType = none).
- macOS: keep the overlay above full-screen video on every Space.
"""

from __future__ import annotations

import logging
import sys

from livetrans.i18n import _

log = logging.getLogger(__name__)

WDA_EXCLUDEFROMCAPTURE = 0x11


def prepare_overlay_window(win_id: int, qt_platform: str) -> None:
    """`qt_platform` is QGuiApplication.platformName(): the native handle is only an HWND / NSView on the
    native platforms ('windows', 'cocoa'), never on 'offscreen' or 'minimal'."""
    try:
        if sys.platform == "win32" and qt_platform == "windows":
            import ctypes

            if not ctypes.windll.user32.SetWindowDisplayAffinity(win_id, WDA_EXCLUDEFROMCAPTURE):
                log.warning(
                    _(
                        "Could not hide the subtitle window from screen capture, so on-screen text "
                        "recognition may read it (Windows 10 version 2004 or later is needed)"
                    )
                )
        elif sys.platform == "darwin" and qt_platform == "cocoa":
            import AppKit
            import objc

            view = objc.objc_object(c_void_p=win_id)
            window = view.window()
            window.setSharingType_(AppKit.NSWindowSharingNone)
            window.setLevel_(AppKit.NSScreenSaverWindowLevel)
            window.setCollectionBehavior_(
                AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
                | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary
                | AppKit.NSWindowCollectionBehaviorStationary
            )
    except Exception:  # cosmetic: the overlay still works without these
        log.exception("could not apply platform window settings")
