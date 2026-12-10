"""Focused dialogs for the lifecycle actions and for managing locations/departments.

Each entry dialog calls exactly one service method (``separate``, ``reserve``,
``assign``, ``release``, ``set_forwarding`` or ``move``), so the history log
records a clear, single action with its ticket number.
"""
from __future__ import annotations

import html
from typing import List, Optional, Sequence, Tuple

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..models import (
    LOCATION_KIND_LABELS,
    Entry,
    PhonebookError,
    Scope,
    Status,
    ValidationError,
)
from ..service import PhonebookService
from .widgets import (
    EditableCombo,
    FittedDialog,
    EntryHeader,
    ForwardingEditor,
    LocationPicker,
    MessageLabel,
    OptionalDate,
    date_edit,
    muted_label,
)

Suggestions = Sequence[Tuple[str, str]]


def _html(text: str) -> str:
    return html.escape(text or "")


def _separator() -> QFrame:
    line = QFrame()
    line.setFrameShape(QFrame.Shape.HLine)
    line.setFrameShadow(QFrame.Shadow.Sunken)
    return line


class ActionDialog(FittedDialog):
    """Base class: entry header, explanation, a form, inline errors and OK/Cancel.

    Subclasses add their fields, call :meth:`finish` and implement
    :meth:`perform`, which calls the service and returns the updated entry.
    """

    def __init__(self, service: PhonebookService, entry: Entry, *, title: str, intro: str = "",
                 ok_text: str = "Save", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.service = service
        self.entry = entry
        self.result_entry: Optional[Entry] = None
        self.created_nodes: List[str] = []
        self.setWindowTitle(title)
        self.setMinimumWidth(540)
        self._layout = QVBoxLayout(self)
        self._layout.addWidget(EntryHeader(entry))
        self._layout.addWidget(_separator())
        if intro:
            label = QLabel(intro)
            label.setTextFormat(Qt.TextFormat.RichText)  # intros are HTML with escaped user data
            label.setWordWrap(True)
            self._layout.addWidget(label)
        self.form = QFormLayout()
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self._layout.addLayout(self.form)
        self.message = MessageLabel()
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok_button = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_button.setText(ok_text)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.ticket: Optional[QLineEdit] = None
        self.note: Optional[QLineEdit] = None

    # -- building blocks -------------------------------------------------------
    def add_widget(self, widget: QWidget) -> None:
        self._layout.addWidget(widget)

    def add_ticket_row(self, label: str = "Ticket #:", placeholder: str = "Change / provisioning ticket",
                       tooltip: str = "") -> QLineEdit:
        self.ticket = QLineEdit()
        self.ticket.setPlaceholderText(placeholder)
        self.ticket.setToolTip(tooltip or "Recorded with this change in the history (and searchable).")
        self.form.addRow(label, self.ticket)
        return self.ticket

    def add_note_row(self, placeholder: str = "Optional note for the history log") -> QLineEdit:
        self.note = QLineEdit()
        self.note.setPlaceholderText(placeholder)
        self.form.addRow("Note:", self.note)
        return self.note

    def finish(self, focus: Optional[QWidget] = None) -> None:
        self._layout.addStretch(1)
        self._layout.addWidget(self.message)
        self._layout.addWidget(self.buttons)
        if focus is not None:
            focus.setFocus()

    def ticket_text(self) -> str:
        return self.ticket.text() if self.ticket is not None else ""

    def note_text(self) -> str:
        return self.note.text() if self.note is not None else ""

    # -- behaviour ---------------------------------------------------------------
    def perform(self) -> Entry:  # pragma: no cover - abstract
        raise NotImplementedError

    def field_widget(self, field: Optional[str]) -> Optional[QWidget]:
        return None

    def accept(self) -> None:
        self.message.clear_message()
        try:
            self.result_entry = self.perform()
        except ValidationError as exc:
            self.message.show_error(str(exc))
            widget = self.field_widget(exc.field)
            if widget is not None:
                widget.setFocus()
            return
        except PhonebookError as exc:
            self.message.show_error(str(exc))
            return
        self.created_nodes = list(self.service.last_created)
        super().accept()

    @property
    def changed(self) -> bool:
        """True if the action actually changed the entry."""
        return self.result_entry is not None and self.result_entry.updated_at != self.entry.updated_at


# --------------------------------------------------------------------------- #
# Separate (former employee)
# --------------------------------------------------------------------------- #


class SeparateDialog(ActionDialog):
    def __init__(self, service: PhonebookService, entry: Entry, suggestions: Suggestions = (),
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(
            service, entry, parent=parent, ok_text="Mark as Separated",
            title=f"Separate Employee – {entry.number}",
            intro=(f"Mark <b>{_html(entry.user_name)}</b> as a former employee. The number, location, position, "
                   "department, tickets and history all stay on record – only the status changes, so the "
                   "number can later be reassigned, reserved or made available."),
        )
        self.effective = date_edit(service.today())
        self.form.addRow("Effective date:", self.effective)
        self.add_ticket_row("Separation ticket #:", "Offboarding / HR ticket",
                            "Kept separately: the number's current ticket is not overwritten.")
        self.reason = QPlainTextEdit()
        self.reason.setPlaceholderText("Reason or notes (optional)")
        self.reason.setFixedHeight(60)
        self.form.addRow("Reason / notes:", self.reason)
        self.clear_contact: Optional[QCheckBox] = None
        if entry.user_email or entry.user_phone:
            what = " and ".join(p for p in ("email" if entry.user_email else "",
                                            "mobile number" if entry.user_phone else "") if p)
            self.clear_contact = QCheckBox(f"Remove their {what} (name and employee ID are kept)")
            self.form.addRow("", self.clear_contact)
        self.forwarding = ForwardingEditor(suggestions, title="Forward calls (e.g. to the manager or a department "
                                                              "queue)")
        self.forwarding.set_forwarding(entry.forwarding)
        self.add_widget(self.forwarding)
        self.finish(self.ticket)

    def perform(self) -> Entry:
        return self.service.separate(
            self.entry.id,
            effective_date=self.effective.date().toString("yyyy-MM-dd"),
            ticket=self.ticket_text(),
            reason=self.reason.toPlainText(),
            clear_contact=bool(self.clear_contact and self.clear_contact.isChecked()),
            forwarding=self.forwarding.forwarding(),
        )

    def field_widget(self, field: Optional[str]) -> Optional[QWidget]:
        return {"forward_target": self.forwarding.target, "separated_on": self.effective}.get(field or "")


# --------------------------------------------------------------------------- #
# Reserve
# --------------------------------------------------------------------------- #


class ReserveDialog(ActionDialog):
    def __init__(self, service: PhonebookService, entry: Entry, parent: Optional[QWidget] = None) -> None:
        editing = entry.status is Status.RESERVED
        super().__init__(
            service, entry, parent=parent, ok_text="Save Reservation" if editing else "Reserve",
            title=f"{'Edit Reservation' if editing else 'Reserve Number'} – {entry.number}",
            intro=("Hold this number for future use, e.g. an upcoming hire or a department. "
                   "Optionally tie the reservation to a department and/or location."),
        )
        self.reserved_for = QLineEdit(entry.reserved_for)
        self.reserved_for.setPlaceholderText("e.g. Upcoming hire: Research Assistant")
        self.form.addRow("Reserved for:", self.reserved_for)
        self.until = OptionalDate("Reserved until")
        self.until.set_value(entry.reserved_until)
        self.form.addRow("", self.until)
        self.department = EditableCombo(service.departments(), "Department the number is held for (optional)")
        self.department.setText(entry.department)
        self.form.addRow("Department:", self.department)
        self.add_ticket_row(placeholder="Reservation / change ticket")
        self.add_note_row()
        self.clear_user: Optional[QCheckBox] = None
        if entry.user_name and not editing:
            self.clear_user = QCheckBox(f"Remove {entry.user_name} from this number (the history keeps them)")
            self.clear_user.setChecked(True)
            self.form.addRow("", self.clear_user)
        self.location = LocationPicker(service.location_tree())
        self.location.set_location(entry.campus, entry.building, entry.room)
        location_box = QFrame()
        box_layout = QVBoxLayout(location_box)
        box_layout.setContentsMargins(0, 6, 0, 0)
        box_layout.addWidget(muted_label("Location (where the number will be used):"))
        box_layout.addWidget(self.location)
        self.add_widget(location_box)
        self.finish(self.reserved_for)

    def perform(self) -> Entry:
        if self.clear_user is not None:
            clear_user = self.clear_user.isChecked()
        else:
            clear_user = self.entry.status is not Status.RESERVED
        return self.service.reserve(
            self.entry.id,
            reserved_for=self.reserved_for.text(),
            until=self.until.value() or None,
            department=self.department.text(),
            location=self.location.location(),
            ticket=self.ticket_text(),
            note=self.note_text(),
            clear_user=clear_user,
        )

    def field_widget(self, field: Optional[str]) -> Optional[QWidget]:
        widgets = {"reserved_for": self.reserved_for, "reserved_until": self.until.date,
                   "department": self.department}
        return widgets.get(field or "") or self.location.widget_for(field or "")


# --------------------------------------------------------------------------- #
# Assign / reassign
# --------------------------------------------------------------------------- #


class AssignDialog(ActionDialog):
    def __init__(self, service: PhonebookService, entry: Entry, parent: Optional[QWidget] = None) -> None:
        status = entry.status
        if status is Status.SEPARATED:
            intro = (f"Give this number to a new user. The former user, {_html(entry.user_name)}, stays in the "
                     "history and can still be found with a <i>was:</i> search.")
        elif status is Status.RESERVED:
            held = f" (reserved for {_html(entry.reserved_for)})" if entry.reserved_for else ""
            intro = f"Assign this reserved number{held} to its user. The reservation is recorded in the history."
        elif status is Status.AVAILABLE:
            intro = "Put this spare number back into service for a user."
        else:
            intro = (f"Hand this number to someone else. {_html(entry.user_name)} stays in the history. "
                     "To record that a person left the company, use <b>Separate</b> instead.")
        super().__init__(service, entry, parent=parent, ok_text="Assign",
                         title=f"{'Reassign' if status is Status.ACTIVE else 'Assign'} Number – {entry.number}",
                         intro=intro)
        keep_user = status is Status.RESERVED  # a reservation may already name the upcoming hire
        self.user_name = QLineEdit(entry.user_name if keep_user else "")
        self.user_name.setPlaceholderText("Full name, or a label such as “Conference Room A”")
        self.user_email = QLineEdit(entry.user_email if keep_user else "")
        self.user_email.setPlaceholderText("name@example.org")
        self.user_phone = QLineEdit(entry.user_phone if keep_user else "")
        self.user_phone.setPlaceholderText("Mobile or alternate number")
        self.employee_id = QLineEdit(entry.employee_id if keep_user else "")
        self.position = EditableCombo(service.positions(), "e.g. Lab Manager")
        self.position.setText(entry.position)
        self.department = EditableCombo(service.departments(), "e.g. Science Faculty")
        self.department.setText(entry.department)
        name_row = QHBoxLayout()
        name_row.addWidget(self.user_name, 1)
        if status is Status.SEPARATED and entry.user_name:
            reinstate = QPushButton(f"Reinstate {entry.user_name.split()[0]}")
            reinstate.setToolTip("Fill in the former user's details (e.g. a rehire or a separation recorded "
                                 "by mistake)")
            reinstate.clicked.connect(self._reinstate)
            name_row.addWidget(reinstate)
        self.form.addRow("Name *:", name_row)
        self.form.addRow("Email:", self.user_email)
        self.form.addRow("Mobile / alt. phone:", self.user_phone)
        self.form.addRow("Employee ID:", self.employee_id)
        self.form.addRow("Position / title:", self.position)
        self.form.addRow("Department:", self.department)
        self.add_ticket_row(placeholder="Provisioning / move / change ticket")
        self.add_note_row()
        self.clear_forwarding: Optional[QCheckBox] = None
        if entry.is_forwarded:
            self.clear_forwarding = QCheckBox(f"Stop forwarding calls to {entry.forward_target}")
            self.clear_forwarding.setChecked(status is not Status.ACTIVE)
            self.form.addRow("", self.clear_forwarding)
        self.finish(self.user_name)

    def _reinstate(self) -> None:
        self.user_name.setText(self.entry.user_name)
        self.user_email.setText(self.entry.user_email)
        self.user_phone.setText(self.entry.user_phone)
        self.employee_id.setText(self.entry.employee_id)

    def perform(self) -> Entry:
        if not self.user_name.text().strip():
            raise ValidationError("Enter the name of the user who gets this number.", "user_name")
        return self.service.assign(
            self.entry.id,
            user_name=self.user_name.text(),
            user_email=self.user_email.text(),
            user_phone=self.user_phone.text(),
            employee_id=self.employee_id.text(),
            position=self.position.text(),
            department=self.department.text(),
            ticket=self.ticket_text(),
            note=self.note_text(),
            clear_forwarding=bool(self.clear_forwarding and self.clear_forwarding.isChecked()),
        )

    def field_widget(self, field: Optional[str]) -> Optional[QWidget]:
        return {"user_name": self.user_name, "user_email": self.user_email, "user_phone": self.user_phone,
                "employee_id": self.employee_id, "position": self.position,
                "department": self.department}.get(field or "")


# --------------------------------------------------------------------------- #
# Mark available (spare)
# --------------------------------------------------------------------------- #


class ReleaseDialog(ActionDialog):
    def __init__(self, service: PhonebookService, entry: Entry, parent: Optional[QWidget] = None) -> None:
        who = f"{_html(entry.user_name)} and the position are" if entry.user_name else "The position is"
        super().__init__(
            service, entry, parent=parent, ok_text="Mark Available",
            title=f"Mark Available – {entry.number}",
            intro=(f"Make this a spare number. {who} removed from the entry (the history keeps them); the "
                   "location, department, tickets and notes are kept."),
        )
        self.add_ticket_row(placeholder="Change / disconnect ticket")
        self.add_note_row()
        self.clear_forwarding: Optional[QCheckBox] = None
        if entry.is_forwarded:
            self.clear_forwarding = QCheckBox(f"Stop forwarding calls to {entry.forward_target}")
            self.clear_forwarding.setChecked(True)
            self.form.addRow("", self.clear_forwarding)
        self.finish(self.ticket)

    def perform(self) -> Entry:
        return self.service.release(
            self.entry.id,
            ticket=self.ticket_text(),
            note=self.note_text(),
            clear_forwarding=bool(self.clear_forwarding and self.clear_forwarding.isChecked()),
        )


# --------------------------------------------------------------------------- #
# Forwarding
# --------------------------------------------------------------------------- #


class ForwardingDialog(ActionDialog):
    def __init__(self, service: PhonebookService, entry: Entry, suggestions: Suggestions = (),
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(
            service, entry, parent=parent, ok_text="Save Forwarding",
            title=f"Call Forwarding – {entry.number}",
            intro=("Forward calls to another number, a department queue, voicemail or an external number. "
                   "Forwarding works with any status; the entry keeps its user and location. "
                   "Untick the box to stop forwarding."),
        )
        self.editor = ForwardingEditor(suggestions)
        self.editor.set_forwarding(entry.forwarding)
        if not entry.is_forwarded:
            self.editor.setChecked(True)
        self.add_widget(self.editor)
        self.add_ticket_row(placeholder="Change ticket (optional)")
        self.add_note_row()
        self.finish(self.editor.target)

    def perform(self) -> Entry:
        return self.service.set_forwarding(self.entry.id, self.editor.forwarding(), ticket=self.ticket_text(),
                                           note=self.note_text())

    def field_widget(self, field: Optional[str]) -> Optional[QWidget]:
        return self.editor.target if field == "forward_target" else None


# --------------------------------------------------------------------------- #
# Move
# --------------------------------------------------------------------------- #


class MoveDialog(ActionDialog):
    def __init__(self, service: PhonebookService, entry: Entry, target: Optional[Scope] = None,
                 parent: Optional[QWidget] = None) -> None:
        current = entry.location_path or "no location (unplaced)"
        super().__init__(
            service, entry, parent=parent, ok_text="Move",
            title=f"Move Number – {entry.number}",
            intro=(f"Currently in <b>{_html(current)}</b>. Choose the new campus, building and room/office; "
                   "locations that don't exist yet are created automatically. Leave everything empty to "
                   "make the number unplaced."),
        )
        self.location = LocationPicker(service.location_tree())
        if target is not None and target.is_location:
            self.location.set_location(target.campus, target.building, target.room)
        elif target is not None and target.kind == Scope.UNPLACED:
            self.location.set_location()
        else:
            self.location.set_location(entry.campus, entry.building, entry.room)
        self.add_widget(self.location)
        self.add_ticket_row(placeholder="Move ticket")
        self.add_note_row()
        self.finish(self.ticket if target is not None else self.location.campus)

    def perform(self) -> Entry:
        campus, building, room = self.location.location()
        return self.service.move(self.entry.id, campus, building, room, ticket=self.ticket_text(),
                                 note=self.note_text())

    def field_widget(self, field: Optional[str]) -> Optional[QWidget]:
        return self.location.widget_for(field or "")


# --------------------------------------------------------------------------- #
# New location
# --------------------------------------------------------------------------- #


class NewLocationDialog(FittedDialog):
    """Create a campus, building or room/office (``level``) below ``scope``."""

    def __init__(self, service: PhonebookService, scope: Scope, level: str,
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.service = service
        self.result_scope: Optional[Scope] = None
        self.created_nodes: List[str] = []
        label = LOCATION_KIND_LABELS[level]
        self.setWindowTitle(f"New {label}")
        self.setMinimumWidth(460)
        self.picker = LocationPicker(service.location_tree())
        if level == "campus":
            self.picker.set_location()
            focus = self.picker.campus
        elif level == "building":
            self.picker.set_location(scope.campus)
            focus = self.picker.building
        else:
            self.picker.set_location(scope.campus, scope.building)
            focus = self.picker.room
        intro = QLabel(f"Enter the name of the new {label.lower()}. Parent locations that don't exist yet are "
                       "created too.")
        intro.setWordWrap(True)
        self.message = MessageLabel()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Create")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addWidget(self.picker)
        layout.addWidget(self.message)
        layout.addWidget(buttons)
        self._level = level
        focus.setFocus()

    def accept(self) -> None:
        campus, building, room = self.picker.location()
        needed = {"campus": campus, "building": building, "room": room}[self._level]
        label = LOCATION_KIND_LABELS[self._level].lower()
        if not needed:
            self.message.show_error(f"Enter a name for the new {label}.")
            self.picker.widget_for(self._level).setFocus()
            return
        try:
            self.result_scope = self.service.ensure_location(campus, building, room)
        except PhonebookError as exc:
            self.message.show_error(str(exc))
            widget = self.picker.widget_for(getattr(exc, "field", None) or "")
            if widget is not None:
                widget.setFocus()
            return
        self.created_nodes = list(self.service.last_created)
        super().accept()


# --------------------------------------------------------------------------- #
# Departments
# --------------------------------------------------------------------------- #


class DepartmentsDialog(QDialog):
    """Rename, merge or delete departments. ``changed`` tells the caller to refresh;
    ``show_department`` is set when the user asks to list a department's numbers."""

    def __init__(self, service: PhonebookService, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.service = service
        self.changed = False
        self.show_department: Optional[str] = None
        self.setWindowTitle("Departments")
        self.resize(520, 480)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Department", "Numbers"])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.table.itemDoubleClicked.connect(lambda *_: self._show_numbers())
        self.rename_button = QPushButton("Rename / Merge…")
        self.rename_button.setToolTip("Renaming to an existing department merges the two")
        self.delete_button = QPushButton("Delete")
        self.show_button = QPushButton("Show Numbers")
        self.rename_button.clicked.connect(self._rename)
        self.delete_button.clicked.connect(self._delete)
        self.show_button.clicked.connect(self._show_numbers)
        side = QVBoxLayout()
        for button in (self.show_button, self.rename_button, self.delete_button):
            side.addWidget(button)
        side.addStretch(1)
        row = QHBoxLayout()
        row.addWidget(self.table, 1)
        row.addLayout(side)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(muted_label("Departments are created automatically when you type a new name on an "
                                     "entry. Only departments without numbers can be deleted."))
        layout.addLayout(row, 1)
        layout.addWidget(close)
        self._reload()

    def _reload(self, select_name: str = "") -> None:
        usage = self.service.department_usage()
        self.table.setRowCount(len(usage))
        for row, (dept_id, name, uses) in enumerate(usage):
            item = QTableWidgetItem(name)
            item.setData(Qt.ItemDataRole.UserRole, (dept_id, name, uses))
            count = QTableWidgetItem(str(uses))
            count.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(row, 0, item)
            self.table.setItem(row, 1, count)
            if name.casefold() == select_name.casefold():
                self.table.selectRow(row)
        self._update_buttons()

    def _selected(self) -> Optional[Tuple[int, str, int]]:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return None
        return self.table.item(rows[0].row(), 0).data(Qt.ItemDataRole.UserRole)

    def _update_buttons(self) -> None:
        selected = self._selected()
        self.rename_button.setEnabled(selected is not None)
        self.show_button.setEnabled(bool(selected and selected[2]))
        self.delete_button.setEnabled(bool(selected and not selected[2]))
        self.delete_button.setToolTip("" if not selected or not selected[2] else
                                      "Still used by numbers – rename/merge it instead")

    def _rename(self) -> None:
        selected = self._selected()
        if selected is None:
            return
        dept_id, name, uses = selected
        new_name, ok = QInputDialog.getText(self, "Rename Department", "New name:", QLineEdit.EchoMode.Normal, name)
        if not ok or not new_name.strip() or new_name.strip() == name:
            return
        existing = next((n for i, n, _ in self.service.department_usage()
                         if n.casefold() == new_name.strip().casefold() and i != dept_id), None)
        if existing:
            answer = QMessageBox.question(
                self, "Merge Departments",
                f"“{existing}” already exists. Merge “{name}” into it?\n\n"
                f"{uses} number(s) will be moved to “{existing}”.",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        try:
            self.service.rename_department(dept_id, new_name)
        except PhonebookError as exc:
            QMessageBox.warning(self, "Rename Department", str(exc))
            return
        self.changed = True
        self._reload(existing or new_name.strip())

    def _delete(self) -> None:
        selected = self._selected()
        if selected is None:
            return
        try:
            self.service.delete_department(selected[0])
        except PhonebookError as exc:
            QMessageBox.warning(self, "Delete Department", str(exc))
            return
        self.changed = True
        self._reload()

    def _show_numbers(self) -> None:
        selected = self._selected()
        if selected and selected[2]:
            self.show_department = selected[1]
            self.accept()
