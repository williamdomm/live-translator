"""OS-specific window tweaks Qt does not expose.

- Hide the overlay from screen capture, so OCR never reads our own translation back
  (Windows: SetWindowDisplayAffinity; macOS: NSWindow.sharingType = none).
- macOS: keep the overlay above full-screen video on every Space.
"""

from __future__ import annotations

import logging
import sys

log = logging.getLogger(__name__)

WDA_EXCLUDEFROMCAPTURE = 0x11


def prepare_overlay_window(win_id: int) -> None:
    try:
        if sys.platform == "win32":
            import ctypes

            if not ctypes.windll.user32.SetWindowDisplayAffinity(win_id, WDA_EXCLUDEFROMCAPTURE):
                log.warning(
                    "SetWindowDisplayAffinity failed; OCR may read the overlay (Windows 10 2004+ needed)"
                )
        elif sys.platform == "darwin":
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
