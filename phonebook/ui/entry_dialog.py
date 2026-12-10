"""Add / Edit Entry dialog (all fields, status toggle, forwarding, history)."""
from __future__ import annotations

import re
from dataclasses import replace
from typing import Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..models import (
    EDITABLE_FIELDS,
    STATUS_DESCRIPTIONS,
    USER_FIELDS,
    Entry,
    Event,
    NumberType,
    PhonebookError,
    Status,
    ValidationError,
)
from ..service import PhonebookService
from . import theme
from .icons import dot_icon
from .widgets import (
    EditableCombo,
    EntryHeader,
    ForwardingEditor,
    LocationPicker,
    MessageLabel,
    OptionalDate,
    date_edit,
    muted_label,
)

_PERSON_TITLES = {
    Status.ACTIVE: "Assigned user",
    Status.SEPARATED: "Former user (separated)",
    Status.RESERVED: "Intended user (optional)",
    Status.AVAILABLE: "User (normally empty for a spare number)",
}


def increment_number(number: str) -> str:
    """Suggest the next number: '2214' -> '2215', '(555) 201-2299' -> '(555) 201-2300'."""
    match = re.search(r"(\d+)(?!.*\d)", number)
    if not match:
        return number
    digits = match.group(1)
    bumped = str(int(digits) + 1).zfill(len(digits))
    return number[: match.start()] + bumped + number[match.end():]


class HistoryTable(QTableWidget):
    """Read-only table of an entry's history events (newest first)."""

    def __init__(self, events: Sequence[Event], parent: Optional[QWidget] = None) -> None:
        super().__init__(len(events), 5, parent)
        self.setHorizontalHeaderLabels(["When", "Action", "Details", "Ticket", "By"])
        self.verticalHeader().hide()
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setAlternatingRowColors(True)
        self.setWordWrap(True)
        for row, event in enumerate(events):
            values = (event.local_time(), event.action_label, event.summary, event.ticket_number, event.actor)
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                self.setItem(row, column, item)
        header = self.horizontalHeader()
        for column in (0, 1, 3, 4):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.resizeRowsToContents()


class HistoryDialog(QDialog):
    def __init__(self, entry: Entry, events: Sequence[Event], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"History – {entry.number}")
        self.resize(900, 480)
        layout = QVBoxLayout(self)
        layout.addWidget(EntryHeader(entry))
        layout.addWidget(HistoryTable(events), 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class EntryDialog(QDialog):
    """Create or edit an entry. ``saved`` lists every entry saved by the dialog."""

    def __init__(self, service: PhonebookService, *, entry: Optional[Entry] = None,
                 prefill: Optional[Entry] = None, suggestions: Sequence[Tuple[str, str]] = (),
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.service = service
        self.original = entry
        self.saved: List[Entry] = []
        self.created_nodes: List[str] = []
        self.setWindowTitle(f"Edit {entry.number}" if entry else "Add Entry")
        self.resize(980, 680)
        self._build(suggestions)
        self._load(entry or prefill or Entry())
        self._initial = self._snapshot()
        self.number.setFocus()

    # ------------------------------------------------------------------ #
    # Construction
    # ------------------------------------------------------------------ #
    def _build(self, suggestions: Sequence[Tuple[str, str]]) -> None:
        # Number
        self.number = QLineEdit()
        self.number.setPlaceholderText("e.g. 2210, x4410 or (555) 201-2210")
        self.number_type = QComboBox()
        for kind in NumberType:
            self.number_type.addItem(kind.label, kind.value)
        number_box = QGroupBox("Phone number")
        form = self._form(number_box)
        form.addRow("Number *:", self.number)
        form.addRow("Type:", self.number_type)

        # Status
        status_box = QGroupBox("Status")
        self.status_group = QButtonGroup(self)
        self._status_buttons: Dict[Status, QRadioButton] = {}
        row = QHBoxLayout()
        for index, status in enumerate(Status):
            button = QRadioButton(status.label)
            button.setIcon(dot_icon(theme.STATUS_COLORS[status]))
            button.setToolTip(STATUS_DESCRIPTIONS[status])
            self.status_group.addButton(button, index)
            self._status_buttons[status] = button
            row.addWidget(button)
        row.addStretch(1)
        self.status_help = muted_label()
        status_layout = QVBoxLayout(status_box)
        status_layout.addLayout(row)
        status_layout.addWidget(self.status_help)
        self.status_group.idToggled.connect(lambda _id, checked: checked and self._on_status_changed())

        # Person
        self.person_box = QGroupBox(_PERSON_TITLES[Status.ACTIVE])
        self.user_name = QLineEdit()
        self.user_name.setPlaceholderText("Full name, or a label such as “Conference Room A”")
        self.user_email = QLineEdit()
        self.user_email.setPlaceholderText("name@example.org")
        self.user_phone = QLineEdit()
        self.user_phone.setPlaceholderText("Mobile or alternate number")
        self.employee_id = QLineEdit()
        self.clear_user_row = QWidget()
        clear_layout = QHBoxLayout(self.clear_user_row)
        clear_layout.setContentsMargins(0, 0, 0, 0)
        self.clear_user_label = muted_label()
        clear_button = QPushButton("Clear user details")
        clear_button.clicked.connect(self._clear_user)
        clear_layout.addWidget(self.clear_user_label, 1)
        clear_layout.addWidget(clear_button)
        form = self._form(self.person_box)
        form.addRow("Name:", self.user_name)
        form.addRow("Email:", self.user_email)
        form.addRow("Mobile / alt. phone:", self.user_phone)
        form.addRow("Employee ID:", self.employee_id)
        form.addRow(self.clear_user_row)
        for widget in (self.user_name, self.user_email, self.user_phone, self.employee_id):
            widget.textChanged.connect(self._update_clear_user_row)

        # Role & ticket
        role_box = QGroupBox("Role and ticket")
        self.position = EditableCombo(self.service.positions(), "e.g. Lab Manager")
        self.department = EditableCombo(self.service.departments(), "e.g. Science Faculty")
        self.ticket = QLineEdit()
        self.ticket.setPlaceholderText("Provisioning, move or change ticket")
        self.ticket.setToolTip("The most recent ticket for this number. Earlier tickets stay in the history "
                               "and remain searchable.")
        form = self._form(role_box)
        form.addRow("Position / title:", self.position)
        form.addRow("Department:", self.department)
        form.addRow("Ticket #:", self.ticket)

        # Location
        location_box = QGroupBox("Location")
        self.location = LocationPicker(self.service.location_tree())
        QVBoxLayout(location_box).addWidget(self.location)

        # Separation
        self.separation_box = QGroupBox("Separation details")
        self.separated_on = date_edit()
        self.separation_ticket = QLineEdit()
        self.separation_ticket.setPlaceholderText("Offboarding / HR ticket")
        self.separation_note = QPlainTextEdit()
        self.separation_note.setPlaceholderText("Reason or notes")
        self.separation_note.setFixedHeight(64)
        form = self._form(self.separation_box)
        form.addRow("Effective date:", self.separated_on)
        form.addRow("Separation ticket #:", self.separation_ticket)
        form.addRow("Reason / notes:", self.separation_note)

        # Reservation
        self.reservation_box = QGroupBox("Reservation details")
        self.reserved_for = QLineEdit()
        self.reserved_for.setPlaceholderText("e.g. Upcoming hire: Research Assistant, or Nursing expansion")
        self.reserved_until = OptionalDate("Reserved until")
        form = self._form(self.reservation_box)
        form.addRow("Reserved for:", self.reserved_for)
        form.addRow("", self.reserved_until)
        form.addRow(muted_label("Tie the reservation to a department or place with the Department and "
                                "Location fields."))

        # Forwarding & notes
        self.forwarding = ForwardingEditor(suggestions)
        notes_box = QGroupBox("Notes")
        self.notes = QPlainTextEdit()
        self.notes.setPlaceholderText("Anything else worth knowing: equipment, jack/port, special routing…")
        self.notes.setMinimumHeight(80)
        self.notes.setMaximumHeight(150)  # a smaller preferred height keeps the form free of scroll bars
        QVBoxLayout(notes_box).addWidget(self.notes)

        # Layout: two columns inside a scroll area
        left = QVBoxLayout()
        for box in (number_box, status_box, self.person_box, role_box):
            left.addWidget(box)
        left.addStretch(1)
        right = QVBoxLayout()
        for box in (location_box, self.separation_box, self.reservation_box, self.forwarding, notes_box):
            right.addWidget(box)
        right.addStretch(1)
        columns = QHBoxLayout()
        columns.addLayout(left, 1)
        columns.addLayout(right, 1)
        details = QWidget()
        details.setLayout(columns)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidget(details)

        self.tabs = QTabWidget()
        self.tabs.setTabBarAutoHide(True)   # a new entry has no History tab: no tab bar
        self.tabs.addTab(self.scroll, "Details")
        if self.original is not None:
            events = self.service.history(self.original.id)
            self.tabs.addTab(HistoryTable(events), f"History ({len(events)})")

        self.message = MessageLabel()
        buttons = QDialogButtonBox()
        self.save_button = buttons.addButton("Save", QDialogButtonBox.ButtonRole.AcceptRole)
        self.save_button.setDefault(True)
        if self.original is None:
            self.save_new_button = buttons.addButton("Save && Add Another", QDialogButtonBox.ButtonRole.ActionRole)
            self.save_new_button.setToolTip("Save, then start the next entry in the same location")
            self.save_new_button.clicked.connect(self._save_and_new)
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs, 1)
        layout.addWidget(self.message)
        layout.addWidget(buttons)
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self.accept)

    @staticmethod
    def _form(box: QGroupBox) -> QFormLayout:
        form = QFormLayout(box)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        return form

    # ------------------------------------------------------------------ #
    # Status-dependent behaviour
    # ------------------------------------------------------------------ #
    def current_status(self) -> Status:
        for status, button in self._status_buttons.items():
            if button.isChecked():
                return status
        return Status.ACTIVE

    def set_status(self, status: Status) -> None:
        self._status_buttons[status].setChecked(True)

    def _on_status_changed(self) -> None:
        status = self.current_status()
        self.status_help.setText(STATUS_DESCRIPTIONS[status])
        self.person_box.setTitle(_PERSON_TITLES[status])
        self.separation_box.setVisible(status is Status.SEPARATED)
        self.reservation_box.setVisible(status is Status.RESERVED)
        self._update_clear_user_row()

    def _update_clear_user_row(self, *_: object) -> None:
        has_user = any(w.text().strip() for w in (self.user_name, self.user_email, self.user_phone,
                                                  self.employee_id))
        show = has_user and self.current_status() in (Status.RESERVED, Status.AVAILABLE)
        if show:
            name = self.user_name.text().strip() or "a user"
            self.clear_user_label.setText(f"This entry still lists {name}. Clear it if the number is no longer "
                                          "theirs (the history keeps the old value).")
        self.clear_user_row.setVisible(show)

    def _clear_user(self) -> None:
        for widget in (self.user_name, self.user_email, self.user_phone, self.employee_id):
            widget.clear()

    # ------------------------------------------------------------------ #
    # Loading and collecting values
    # ------------------------------------------------------------------ #
    def _load(self, entry: Entry) -> None:
        self.number.setText(entry.number)
        self.number_type.setCurrentIndex(max(0, self.number_type.findData(NumberType.parse(entry.number_type).value)))
        self.set_status(Status.parse(entry.status))
        self.user_name.setText(entry.user_name)
        self.user_email.setText(entry.user_email)
        self.user_phone.setText(entry.user_phone)
        self.employee_id.setText(entry.employee_id)
        self.position.setText(entry.position)
        self.department.setText(entry.department)
        self.ticket.setText(entry.ticket_number)
        self.location.set_location(entry.campus, entry.building, entry.room)
        separated = QDate.fromString(entry.separated_on, "yyyy-MM-dd")
        self.separated_on.setDate(separated if separated.isValid() else QDate.currentDate())
        self.separation_ticket.setText(entry.separation_ticket)
        self.separation_note.setPlainText(entry.separation_note)
        self.reserved_for.setText(entry.reserved_for)
        self.reserved_until.set_value(entry.reserved_until)
        self.forwarding.set_forwarding(entry.forwarding)
        self.notes.setPlainText(entry.notes)
        self._on_status_changed()

    def _collect(self) -> Entry:
        status = self.current_status()
        campus, building, room = self.location.location()
        forwarding = self.forwarding.forwarding()
        values = dict(
            number=self.number.text(),
            number_type=NumberType(self.number_type.currentData()),
            status=status,
            user_name=self.user_name.text(),
            user_email=self.user_email.text(),
            user_phone=self.user_phone.text(),
            employee_id=self.employee_id.text(),
            position=self.position.text(),
            department=self.department.text(),
            ticket_number=self.ticket.text(),
            campus=campus,
            building=building,
            room=room,
            notes=self.notes.toPlainText(),
            separated_on=self.separated_on.date().toString("yyyy-MM-dd") if status is Status.SEPARATED else "",
            separation_ticket=self.separation_ticket.text() if status is Status.SEPARATED else "",
            separation_note=self.separation_note.toPlainText() if status is Status.SEPARATED else "",
            reserved_for=self.reserved_for.text() if status is Status.RESERVED else "",
            reserved_until=self.reserved_until.value() if status is Status.RESERVED else "",
            forward_enabled=forwarding.enabled,
            forward_type=forwarding.type,
            forward_target=forwarding.target,
            forward_condition=forwarding.condition,
        )
        return replace(self.original, **values) if self.original is not None else Entry(**values)

    def _snapshot(self) -> Tuple[object, ...]:
        entry = self._collect()
        return tuple(str(getattr(entry, name)).strip() for name in EDITABLE_FIELDS)

    # ------------------------------------------------------------------ #
    # Saving
    # ------------------------------------------------------------------ #
    def _field_widget(self, field: Optional[str]) -> Optional[QWidget]:
        widgets = {
            "number": self.number, "user_name": self.user_name, "user_email": self.user_email,
            "user_phone": self.user_phone, "employee_id": self.employee_id, "position": self.position,
            "department": self.department, "ticket_number": self.ticket, "separated_on": self.separated_on,
            "separation_ticket": self.separation_ticket, "separation_note": self.separation_note,
            "reserved_for": self.reserved_for, "reserved_until": self.reserved_until.date,
            "forward_target": self.forwarding.target, "notes": self.notes,
        }
        return widgets.get(field or "") or self.location.widget_for(field or "")

    def _show_error(self, message: str, field: Optional[str]) -> None:
        self.message.show_error(message)
        widget = self._field_widget(field)
        if widget is not None:
            self.tabs.setCurrentIndex(0)
            self.scroll.ensureWidgetVisible(widget)
            widget.setFocus()
            if isinstance(widget, QLineEdit):
                widget.selectAll()

    def save(self) -> Optional[Entry]:
        """Validate and save; on error show it inline and return ``None``."""
        self.message.clear_message()
        entry = self._collect()
        try:
            saved = self.service.update_entry(entry) if self.original else self.service.add_entry(entry)
        except ValidationError as exc:
            self._show_error(str(exc), exc.field)
            return None
        except PhonebookError as exc:
            self._show_error(str(exc), None)
            return None
        self.saved.append(saved)
        self.created_nodes.extend(self.service.last_created)
        if self.original is not None:
            self.original = saved
        self._initial = self._snapshot()
        return saved

    def accept(self) -> None:
        if self.save() is not None:
            super().accept()

    def _save_and_new(self) -> None:
        saved = self.save()
        if saved is None:
            return
        self.location.set_campuses(self.service.location_tree())
        self.position.set_items(self.service.positions())
        self.department.set_items(self.service.departments())
        follow_up = Entry(
            number=increment_number(saved.number),
            number_type=saved.number_type,
            status=saved.status if saved.status is not Status.SEPARATED else Status.ACTIVE,
            department=saved.department,
            campus=saved.campus,
            building=saved.building,
            room=saved.room,
            ticket_number=saved.ticket_number,
            reserved_for=saved.reserved_for,
            reserved_until=saved.reserved_until,
        )
        self._load(follow_up)
        self._initial = self._snapshot()
        where = saved.location_path or "Unplaced numbers"
        self.message.show_info(f"Saved {saved.number} in {where}. Enter the next number "
                               f"({len(self.saved)} added so far) or close the dialog.")
        self.number.setFocus()
        self.number.selectAll()

    def reject(self) -> None:
        if self._snapshot() != self._initial:
            answer = QMessageBox.question(
                self, "Discard changes?", "You have unsaved changes. Discard them?",
                QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Discard:
                return
        super().reject()
