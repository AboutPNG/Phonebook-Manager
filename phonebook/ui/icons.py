"""Small line icons drawn from inline SVG, so the app ships no image files."""
from __future__ import annotations

from functools import lru_cache
from typing import Optional

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

# 24x24 stroke paths (drawn for this app).
_PATHS = {
    "add": '<path d="M12 5v14M5 12h14"/>',
    "edit": '<path d="M4 20h4L18.5 9.5a2.1 2.1 0 0 0-3-3L5 17v3z"/><path d="M13.5 6.5l3 3"/>',
    "separate": '<circle cx="9" cy="8" r="4"/><path d="M2.5 21v-1a6 6 0 0 1 6-6h1a6 6 0 0 1 6 6v1"/>'
                '<path d="M17 11h5"/>',
    "assign": '<circle cx="9" cy="8" r="4"/><path d="M2.5 21v-1a6 6 0 0 1 6-6h1a6 6 0 0 1 6 6v1"/>'
              '<path d="M19.5 8.5v5M17 11h5"/>',
    "reserve": '<path d="M6.5 3.5h11v17l-5.5-4-5.5 4z"/>',
    "available": '<circle cx="12" cy="12" r="8.5"/><path d="M8.5 12.2l2.4 2.4 4.6-5"/>',
    "forward": '<path d="M14.5 5.5l5 5-5 5"/><path d="M4.5 19v-2.5a6 6 0 0 1 6-6h9"/>',
    "move": '<path d="M12 3v18M3 12h18M9 6l3-3 3 3M9 18l3 3 3-3M6 9l-3 3 3 3M18 9l3 3-3 3"/>',
    "delete": '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>',
    "refresh": '<path d="M20 11a8 8 0 1 0-2.4 5.7"/><path d="M20 4v7h-7"/>',
    "search": '<circle cx="11" cy="11" r="6.5"/><path d="M20 20l-4.3-4.3"/>',
    "campus": '<path d="M12 21s-6.5-5.8-6.5-10.5a6.5 6.5 0 0 1 13 0C18.5 15.2 12 21 12 21z"/>'
              '<circle cx="12" cy="10.5" r="2.3"/>',
    "building": '<rect x="5" y="3" width="14" height="18" rx="1"/>'
                '<path d="M9 7h2M13 7h2M9 11h2M13 11h2M9 15h2M13 15h2M11 21v-2.5h2V21"/>',
    "room": '<path d="M6 21V4.5a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1V21"/><path d="M3.5 21h17"/>'
            '<path d="M14.5 12.5h.5"/>',
    "all": '<circle cx="12" cy="12" r="8.5"/><path d="M3.5 12h17M12 3.5a13 13 0 0 1 0 17M12 3.5a13 13 0 0 0 0 17"/>',
    "unplaced": '<path d="M4 13.5l2.5-7.5h11l2.5 7.5V19a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1z"/>'
                '<path d="M4 13.5h4.5l1 2h5l1-2H20"/>',
    "export": '<path d="M12 15V3.5M7.5 8L12 3.5 16.5 8"/><path d="M4.5 14v5.5h15V14"/>',
    "import": '<path d="M12 3.5V15M7.5 10.5L12 15l4.5-4.5"/><path d="M4.5 14v5.5h15V14"/>',
    "database": '<ellipse cx="12" cy="6" rx="7" ry="2.8"/><path d="M5 6v12c0 1.5 3.1 2.8 7 2.8s7-1.3 7-2.8V6"/>'
                '<path d="M5 12c0 1.5 3.1 2.8 7 2.8s7-1.3 7-2.8"/>',
    "history": '<path d="M3.5 12a8.5 8.5 0 1 0 2.6-6.1L3.5 8.5"/><path d="M3.5 3.5v5h5"/><path d="M12 7.5V12l3 2"/>',
    "locate": '<circle cx="12" cy="12" r="6.5"/><circle cx="12" cy="12" r="1.5"/>'
              '<path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3"/>',
    "copy": '<rect x="8.5" y="8.5" width="11" height="11" rx="1.5"/><path d="M15.5 8.5v-3a1 1 0 0 0-1-1h-9a1 1 0 0 0-1 1v9a1 1 0 0 0 1 1h3"/>',
    "phone": '<path d="M5.5 3.5h3.2l1.8 4.6-2.3 1.5a11 11 0 0 0 6.2 6.2l1.5-2.3 4.6 1.8v3.2a2 2 0 0 1-2 2'
             'A16.5 16.5 0 0 1 3.5 5.5a2 2 0 0 1 2-2z"/>',
    "tag": '<path d="M3.5 12.5V4.5a1 1 0 0 1 1-1h8l8 8-9 9z"/><circle cx="8" cy="8" r="1.4"/>',
}


def _render(svg: str, size: int) -> QPixmap:
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter, QRectF(0, 0, size, size))
    painter.end()
    return pixmap


def default_icon_color() -> str:
    text = QApplication.palette().color(QPalette.ColorRole.WindowText)
    return "#CFD8DC" if text.lightness() > 128 else "#37474F"


@lru_cache(maxsize=None)
def _icon(name: str, color: str) -> QIcon:
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
        f"{_PATHS[name]}</svg>"
    )
    result = QIcon()
    for size in (16, 20, 24, 32, 48, 64):
        result.addPixmap(_render(svg, size))
    return result


def icon(name: str, color: Optional[str] = None) -> QIcon:
    return _icon(name, color or default_icon_color())


@lru_cache(maxsize=None)
def dot_icon(color: str, size: int = 12) -> QIcon:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(QColor(color)))
    painter.drawEllipse(1, 1, size - 2, size - 2)
    painter.end()
    return QIcon(pixmap)


@lru_cache(maxsize=None)
def app_icon() -> QIcon:
    """Window/taskbar icon: a white handset on a blue rounded square."""
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        '<rect x="1" y="1" width="22" height="22" rx="5" fill="#1565C0"/>'
        '<g transform="translate(3.2 3.2) scale(0.73)" fill="none" stroke="#FFFFFF" stroke-width="2.2" '
        f'stroke-linecap="round" stroke-linejoin="round">{_PATHS["phone"]}</g></svg>'
    )
    result = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        result.addPixmap(_render(svg, size))
    return result


ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)


def write_icon_files(directory) -> dict:
    """Write ``phonebook-manager.png`` (256 px) and a multi-size ``phonebook-manager.ico``.

    Used for desktop shortcuts. Needs a running QGuiApplication. The ICO file
    stores PNG images, which Windows supports since Vista.
    """
    import struct
    from pathlib import Path

    from PySide6.QtCore import QBuffer, QIODevice

    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)
    images = []
    source = app_icon()
    for size in ICON_SIZES:
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        source.pixmap(size, size).toImage().save(buffer, "PNG")
        images.append((size, bytes(buffer.data())))
        buffer.close()
    png = target / "phonebook-manager.png"
    png.write_bytes(images[-1][1])
    header = struct.pack("<HHH", 0, 1, len(images))
    directory_entries = b""
    payload = b""
    offset = 6 + 16 * len(images)
    for size, data in images:
        side = 0 if size >= 256 else size  # 0 means 256 in the ICO format
        directory_entries += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(data), offset + len(payload))
        payload += data
    ico = target / "phonebook-manager.ico"
    ico.write_bytes(header + directory_entries + payload)
    return {"png": str(png), "ico": str(ico)}

