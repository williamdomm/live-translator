"""Look of the desktop app: the platform's own widgets and fonts, light or dark as the system is, plus a few
rules for the app's own surfaces (sidebar, cards, drop zone, banners)."""

from __future__ import annotations

from PySide6.QtGui import QColor, QGuiApplication, QPalette

ACCENT = "#2f6feb"


def is_dark() -> bool:
    return QGuiApplication.palette().color(QPalette.ColorRole.Window).lightness() < 128


def stylesheet() -> str:
    dark = is_dark()
    surface = "#1f2125" if dark else "#f4f5f7"  # sidebar and cards
    border = "#3a3d43" if dark else "#d9dce1"
    muted = "#9aa0a6" if dark else "#5f6368"
    hover = "#2a2d32" if dark else "#e8eaee"
    warn_bg = "#3b3220" if dark else "#fff4d6"
    warn_fg = "#f3d27a" if dark else "#6b4e00"
    ok = "#3fb950" if dark else "#1a7f37"
    bad = "#f85149" if dark else "#cf222e"
    return f"""
    #sidebar {{ background: {surface}; border-right: 1px solid {border}; }}
    #sidebar QPushButton {{
        text-align: left; padding: 9px 14px; border: none; border-radius: 8px; font-size: 14px;
        background: transparent;
    }}
    #sidebar QPushButton:hover {{ background: {hover}; }}
    #sidebar QPushButton:checked {{ background: {ACCENT}; color: white; }}
    #brand {{ font-size: 18px; font-weight: 600; padding: 4px 14px 14px 14px; }}
    #machine {{ color: {muted}; padding: 8px 14px; font-size: 11px; }}

    QLabel[role="title"] {{ font-size: 22px; font-weight: 600; }}
    QLabel[role="subtitle"] {{ color: {muted}; font-size: 13px; }}
    QLabel[role="section"] {{ font-size: 13px; font-weight: 600; }}
    QLabel[role="hint"] {{ color: {muted}; font-size: 12px; }}
    QLabel[role="ok"] {{ color: {ok}; }}
    QLabel[role="bad"] {{ color: {bad}; }}

    QFrame[role="card"] {{ background: {surface}; border: 1px solid {border}; border-radius: 12px; }}
    QFrame[role="banner"] {{ background: {warn_bg}; border-radius: 10px; }}
    QFrame[role="banner"] QLabel {{ color: {warn_fg}; }}

    #dropzone {{
        border: 2px dashed {border}; border-radius: 14px; background: {surface};
    }}
    #dropzone[active="true"] {{ border-color: {ACCENT}; background: {hover}; }}
    #dropzone QLabel#dropTitle {{ font-size: 16px; font-weight: 600; }}

    QPushButton[role="primary"] {{
        background: {ACCENT}; color: white; border: none; border-radius: 8px;
        padding: 9px 22px; font-size: 14px; font-weight: 600;
    }}
    QPushButton[role="primary"]:disabled {{ background: {border}; color: {muted}; }}
    QPushButton[role="danger"] {{
        background: {bad}; color: white; border: none; border-radius: 8px;
        padding: 9px 22px; font-size: 14px; font-weight: 600;
    }}
    QPushButton[role="choice"] {{
        text-align: left; padding: 14px; border: 1px solid {border}; border-radius: 12px;
        background: {surface};
    }}
    QPushButton[role="choice"]:checked {{ border: 2px solid {ACCENT}; }}

    QTableWidget {{ border: 1px solid {border}; border-radius: 10px; gridline-color: transparent; }}
    QProgressBar {{ border: none; border-radius: 4px; background: {hover}; height: 8px; text-align: center; }}
    QProgressBar::chunk {{ background: {ACCENT}; border-radius: 4px; }}
    QPlainTextEdit {{
        border: 1px solid {border}; border-radius: 10px; font-family: monospace; font-size: 12px;
    }}
    """


def status_color(kind: str) -> QColor:
    dark = is_dark()
    colors = {
        "ok": "#3fb950" if dark else "#1a7f37",
        "error": "#f85149" if dark else "#cf222e",
        "warning": "#d29922" if dark else "#9a6700",
        "running": ACCENT,
    }
    return QColor(colors.get(kind, "#9aa0a6" if dark else "#5f6368"))
