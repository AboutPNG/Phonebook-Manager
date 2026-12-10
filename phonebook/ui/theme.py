"""Colors shared by the widgets. Pill colors keep >= 4.5:1 contrast with white text."""
from __future__ import annotations

from typing import List, Optional, Tuple

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from ..models import Entry, Status

STATUS_COLORS = {
    Status.ACTIVE: "#2E7D32",
    Status.SEPARATED: "#B3261E",
    Status.RESERVED: "#9A5B00",
    Status.AVAILABLE: "#546E7A",
}
FORWARD_COLOR = "#6A1B9A"
ACCENT_COLOR = "#1565C0"


def _palette(palette: Optional[QPalette] = None) -> QPalette:
    return palette or QApplication.palette()


def is_dark(palette: Optional[QPalette] = None) -> bool:
    return _palette(palette).color(QPalette.ColorRole.Window).lightness() < 128


def muted_color(palette: Optional[QPalette] = None) -> QColor:
    """Secondary text: an opaque mix of the text and window colors (readable in light and dark themes)."""
    p = _palette(palette)
    text = p.color(QPalette.ColorRole.WindowText)
    window = p.color(QPalette.ColorRole.Window)
    weight = 0.62
    return QColor(
        round(text.red() * weight + window.red() * (1 - weight)),
        round(text.green() * weight + window.green() * (1 - weight)),
        round(text.blue() * weight + window.blue() * (1 - weight)),
    )


def error_color(palette: Optional[QPalette] = None) -> str:
    return "#FF8A80" if is_dark(palette) else "#B3261E"


def info_color(palette: Optional[QPalette] = None) -> str:
    return "#90CAF9" if is_dark(palette) else ACCENT_COLOR


def success_color(palette: Optional[QPalette] = None) -> str:
    return "#A5D6A7" if is_dark(palette) else "#2E7D32"


def status_pills(entry: Entry) -> List[Tuple[str, str]]:
    """(label, color) badges describing an entry: its status plus "Forwarded"."""
    pills = [(entry.status.label, STATUS_COLORS[entry.status])]
    if entry.is_forwarded:
        pills.append(("Forwarded", FORWARD_COLOR))
    return pills
