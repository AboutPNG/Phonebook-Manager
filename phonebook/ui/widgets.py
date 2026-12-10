"""Reusable widgets: status pills, editable combos, location picker, forwarding editor."""
from __future__ import annotations

import html
from typing import Iterable, List, Optional, Sequence, Tuple

from PySide6.QtCore import QDate, QEvent, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QCompleter,
    QDateEdit,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..models import (
    Building,
    Campus,
    Entry,
    ForwardCondition,
    Forwarding,
    ForwardType,
    clean,
)
from . import theme

PILL_HPAD = 8
PILL_GAP = 5


class FittedDialog(QDialog):
    """A dialog that always stays tall enough for its word-wrapped text.

    Qt ignores height-for-width (wrapped labels) when it works out a window's
    minimum size. Where a new window starts out smaller than it would like - on
    short or high-DPI screens - rows were squeezed on top of each other. This
    keeps the minimum height at what the layout needs for the current width
    (but no taller than the screen).
    """

    SCREEN_MARGIN = 48   # room for the title bar

    def fit_height(self) -> None:
        layout = self.layout()
        if layout is None or not layout.hasHeightForWidth():
            return
        needed = layout.totalHeightForWidth(self.width())
        screen = self.screen()
        if screen is not None:
            needed = min(needed, screen.availableGeometry().height() - self.SCREEN_MARGIN)
        needed = max(needed, layout.totalMinimumSize().height())
        if needed != self.minimumHeight():
            self.setMinimumHeight(needed)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        self.fit_height()
        super().showEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self.fit_height()

    def event(self, event: QEvent) -> bool:
        handled = super().event(event)
        if event.type() == QEvent.Type.LayoutRequest:   # e.g. an error message appeared
            self.fit_height()
        return handled


# --------------------------------------------------------------------------- #
# Pills
# --------------------------------------------------------------------------- #


def pill_font(base: QFont) -> QFont:
    font = QFont(base)
    font.setBold(True)
    if base.pointSizeF() > 0:
        font.setPointSizeF(base.pointSizeF() * 0.86)
    return font


def pill_size(font: QFont, text: str) -> Tuple[int, int]:
    metrics = QFontMetrics(font)
    return metrics.horizontalAdvance(text) + 2 * PILL_HPAD, metrics.height() + 4


def paint_pill(painter: QPainter, x: float, center_y: float, text: str, color: str, font: QFont) -> int:
    """Draw a rounded badge; returns its width."""
    width, height = pill_size(font, text)
    rect = QRectF(x, center_y - height / 2, width, height)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawRoundedRect(rect, height / 2, height / 2)
    painter.setPen(QColor("#FFFFFF"))
    painter.setFont(font)
    painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
    painter.restore()
    return width


def pills_width(font: QFont, pills: Sequence[Tuple[str, str]]) -> int:
    if not pills:
        return 0
    return sum(pill_size(font, text)[0] for text, _ in pills) + PILL_GAP * (len(pills) - 1)


class PillBar(QWidget):
    """A row of colored badges, e.g. [Separated] [Forwarded]."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._pills: List[Tuple[str, str]] = []
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def set_pills(self, pills: Iterable[Tuple[str, str]]) -> None:
        self._pills = list(pills)
        self.updateGeometry()
        self.update()

    def sizeHint(self) -> QSize:
        font = pill_font(self.font())
        return QSize(pills_width(font, self._pills), pill_size(font, "Ag")[1] + 2)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        font = pill_font(self.font())
        x = 0
        for text, color in self._pills:
            x += paint_pill(painter, x, self.height() / 2, text, color, font) + PILL_GAP
        painter.end()


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #


def muted_label(text: str = "", *, wrap: bool = True) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(wrap)
    palette = label.palette()
    palette.setColor(label.foregroundRole(), theme.muted_color())
    label.setPalette(palette)
    return label


class MessageLabel(QLabel):
    """Inline error/info message shown above a dialog's buttons."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWordWrap(True)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.hide()

    def show_error(self, text: str) -> None:
        self._show(text, theme.error_color())

    def show_info(self, text: str) -> None:
        self._show(text, theme.success_color())

    def _show(self, text: str, color: str) -> None:
        self.setStyleSheet(f"color: {color}; font-weight: 600;")
        self.setText(text)
        self.show()

    def clear_message(self) -> None:
        self.clear()
        self.hide()


def date_edit(value: str = "") -> QDateEdit:
    widget = QDateEdit()
    widget.setCalendarPopup(True)
    widget.setDisplayFormat("yyyy-MM-dd")
    date = QDate.fromString(value, "yyyy-MM-dd") if value else QDate.currentDate()
    widget.setDate(date if date.isValid() else QDate.currentDate())
    return widget


class OptionalDate(QWidget):
    """A date that can be left empty (checkbox + date edit)."""

    def __init__(self, label: str, parent: Optional[QWidget] = None, default_days: int = 30) -> None:
        super().__init__(parent)
        self.check = QCheckBox(label)
        self.date = date_edit()
        self.date.setDate(QDate.currentDate().addDays(default_days))
        self.date.setEnabled(False)
        self.check.toggled.connect(self.date.setEnabled)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.check)
        layout.addWidget(self.date, 1)

    def value(self) -> str:
        return self.date.date().toString("yyyy-MM-dd") if self.check.isChecked() else ""

    def set_value(self, iso: str) -> None:
        date = QDate.fromString(iso or "", "yyyy-MM-dd")
        self.check.setChecked(date.isValid())
        if date.isValid():
            self.date.setDate(date)


class EditableCombo(QComboBox):
    """Free-text combo box whose drop-down/completion suggests existing values."""

    def __init__(self, items: Iterable[str] = (), placeholder: str = "", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setMaxVisibleItems(15)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(14)
        completer = self.completer()
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        if placeholder:
            self.lineEdit().setPlaceholderText(placeholder)
        self.set_items(items, keep_text=False)

    def set_items(self, items: Iterable[str], keep_text: bool = True) -> None:
        text = self.currentText() if keep_text else ""
        blocked = self.blockSignals(True)
        self.clear()
        self.addItems(list(items))
        self.setCurrentIndex(-1)
        self.setEditText(text)
        self.blockSignals(blocked)

    def text(self) -> str:
        return clean(self.currentText())

    def setText(self, text: str) -> None:  # noqa: N802 - mirrors QLineEdit
        self.setEditText(text or "")


# --------------------------------------------------------------------------- #
# Location picker
# --------------------------------------------------------------------------- #


class LocationPicker(QWidget):
    """Campus / Building / Room-office fields with suggestions from the tree.

    Typing a name that doesn't exist yet is allowed: the hint underneath says
    which location nodes will be created when the entry is saved.
    """

    changed = Signal()

    def __init__(self, campuses: Sequence[Campus], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._campuses: List[Campus] = list(campuses)
        self.campus = EditableCombo(placeholder="e.g. North Campus")
        self.building = EditableCombo(placeholder="e.g. Science Hall")
        self.room = EditableCombo(placeholder="e.g. Room 210")
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setTextFormat(Qt.TextFormat.RichText)
        layout = QFormLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        layout.addRow("Campus:", self.campus)
        layout.addRow("Building:", self.building)
        layout.addRow("Room / office:", self.room)
        layout.addRow(self.hint)
        self.campus.set_items([c.name for c in self._campuses], keep_text=False)
        self.campus.editTextChanged.connect(self._on_campus_changed)
        self.building.editTextChanged.connect(self._on_building_changed)
        self.room.editTextChanged.connect(self._update_hint)
        self._update_hint()

    # -- data ----------------------------------------------------------------
    def set_campuses(self, campuses: Sequence[Campus]) -> None:
        """Refresh suggestions (e.g. after new locations were created)."""
        self._campuses = list(campuses)
        self.campus.set_items([c.name for c in self._campuses])
        self._on_campus_changed()

    def location(self) -> Tuple[str, str, str]:
        return self.campus.text(), self.building.text(), self.room.text()

    def set_location(self, campus: str = "", building: str = "", room: str = "") -> None:
        self.campus.setText(campus)
        self._on_campus_changed()
        self.building.setText(building)
        self._on_building_changed()
        self.room.setText(room)
        self._update_hint()

    def widget_for(self, field: str) -> Optional[QWidget]:
        return {"campus": self.campus, "building": self.building, "room": self.room}.get(field)

    # -- lookups ---------------------------------------------------------------
    def _find_campus(self) -> Optional[Campus]:
        key = self.campus.text().casefold()
        return next((c for c in self._campuses if c.name.casefold() == key), None) if key else None

    def _find_building(self, campus: Optional[Campus]) -> Optional[Building]:
        key = self.building.text().casefold()
        if not campus or not key:
            return None
        return next((b for b in campus.buildings if b.name.casefold() == key), None)

    # -- reactions -------------------------------------------------------------
    def _on_campus_changed(self, *_: object) -> None:
        campus = self._find_campus()
        self.building.set_items([b.name for b in campus.buildings] if campus else [])
        self._on_building_changed()

    def _on_building_changed(self, *_: object) -> None:
        building = self._find_building(self._find_campus())
        self.room.set_items([r.name for r in building.rooms] if building else [])
        self._update_hint()

    def _update_hint(self, *_: object) -> None:
        campus_name, building_name, room_name = self.location()
        campus = self._find_campus()
        building = self._find_building(campus)
        room = None
        if building and room_name:
            room = next((r for r in building.rooms if r.name.casefold() == room_name.casefold()), None)
        if room_name and not building_name:
            self._set_hint("Enter the building for this room/office.", theme.error_color())
        elif building_name and not campus_name:
            self._set_hint("Enter the campus for this building.", theme.error_color())
        elif not campus_name:
            self._set_hint("No location: the number will be listed under “Unplaced numbers”.", None)
        else:
            new = []
            if campus is None:
                new.append(f"campus “{campus_name}”")
            if building_name and building is None:
                new.append(f"building “{building_name}”")
            if room_name and room is None:
                new.append(f"room/office “{room_name}”")
            if new:
                listed = new[0] if len(new) == 1 else ", ".join(new[:-1]) + " and " + new[-1]
                self._set_hint(f"New {listed} will be created automatically.", theme.info_color(), bold=True)
            else:
                path = " › ".join(p for p in (campus_name if campus is None else campus.name,
                                              building.name if building else building_name,
                                              room.name if room else room_name) if p)
                self._set_hint(f"Existing location: {path}", None)
        self.changed.emit()

    def _set_hint(self, text: str, color: Optional[str], bold: bool = False) -> None:
        color = color or theme.muted_color().name()
        weight = "font-weight:600;" if bold else ""
        self.hint.setText(f'<span style="color:{color};{weight}">{html.escape(text)}</span>')


# --------------------------------------------------------------------------- #
# Forwarding editor
# --------------------------------------------------------------------------- #


class ForwardingEditor(QGroupBox):
    """Checkable group: forward calls to <target> (<type>) <when>."""

    def __init__(self, suggestions: Sequence[Tuple[str, str]] = (), parent: Optional[QWidget] = None,
                 title: str = "Forward calls") -> None:
        super().__init__(title, parent)
        self.setCheckable(True)
        self.setChecked(False)
        self.target = QLineEdit()
        self.type_combo = QComboBox()
        for kind in ForwardType:
            self.type_combo.addItem(kind.label, kind.value)
        self.condition_combo = QComboBox()
        for condition in ForwardCondition:
            self.condition_combo.addItem(condition.label, condition.value)
        layout = QFormLayout(self)
        layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        layout.addRow("Forward to:", self.target)
        layout.addRow("Destination type:", self.type_combo)
        layout.addRow("When:", self.condition_combo)
        self.type_combo.currentIndexChanged.connect(self._update_placeholder)
        self.set_suggestions(suggestions)
        self._update_placeholder()

    def set_suggestions(self, suggestions: Sequence[Tuple[str, str]]) -> None:
        items = [f"{number} — {label}" if label else number for number, label in suggestions]
        completer = QCompleter(items, self)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        completer.setMaxVisibleItems(12)
        completer.activated[str].connect(self._on_completion)
        self.target.setCompleter(completer)

    def _on_completion(self, text: str) -> None:
        # Keep only the number part of "2200 — Science Faculty Office".
        QTimer.singleShot(0, lambda: self.target.setText(text.split(" — ")[0]))

    def _update_placeholder(self, *_: object) -> None:
        placeholders = {
            ForwardType.INTERNAL.value: "Extension or number, e.g. 2200",
            ForwardType.QUEUE.value: "Queue or hunt group, e.g. IT Service Desk queue",
            ForwardType.VOICEMAIL.value: "Voicemail box (optional)",
            ForwardType.EXTERNAL.value: "External number, e.g. +1 (555) 010-7700",
            ForwardType.OTHER.value: "Destination",
        }
        self.target.setPlaceholderText(placeholders.get(self.type_combo.currentData(), ""))

    def set_forwarding(self, forwarding: Forwarding) -> None:
        self.setChecked(bool(forwarding.enabled))
        self.target.setText(forwarding.target)
        self.type_combo.setCurrentIndex(max(0, self.type_combo.findData(ForwardType.parse(forwarding.type).value)))
        self.condition_combo.setCurrentIndex(
            max(0, self.condition_combo.findData(ForwardCondition.parse(forwarding.condition).value)))

    def forwarding(self) -> Forwarding:
        return Forwarding(
            enabled=self.isChecked(),
            type=ForwardType(self.type_combo.currentData()),
            target=clean(self.target.text()),
            condition=ForwardCondition(self.condition_combo.currentData()),
        )


# --------------------------------------------------------------------------- #
# Entry header (used at the top of the action dialogs)
# --------------------------------------------------------------------------- #


class EntryHeader(QWidget):
    def __init__(self, entry: Entry, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        number = QLabel(entry.number)
        font = number.font()
        font.setPointSizeF(max(font.pointSizeF(), 9) * 1.45)
        font.setBold(True)
        number.setFont(font)
        number.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        pills = PillBar()
        pills.set_pills(theme.status_pills(entry))
        top = QHBoxLayout()
        top.addWidget(number)
        top.addSpacing(8)
        top.addWidget(pills, 0, Qt.AlignmentFlag.AlignVCenter)
        top.addStretch(1)
        who = " · ".join(p for p in (entry.user_name, entry.position, entry.department) if p)
        details = muted_label(" — ".join(p for p in (who, entry.location_path or "No location") if p))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 6)
        layout.addLayout(top)
        layout.addWidget(details)
