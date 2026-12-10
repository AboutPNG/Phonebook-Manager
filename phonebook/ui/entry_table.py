"""The entry list: table model, status-pill delegate and the view."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, List, Optional, Sequence

from PySide6.QtCore import QAbstractTableModel, QByteArray, QMimeData, QModelIndex, QPoint, QSize, Qt, Signal
from PySide6.QtGui import QFont, QKeyEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QHeaderView,
    QMenu,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableView,
    QWidget,
)

from ..models import Entry, ForwardCondition, Status, digits_only, format_timestamp, natural_key
from . import theme
from .widgets import PILL_GAP, paint_pill, pill_font, pills_width

ENTRY_ROLE = Qt.ItemDataRole.UserRole + 1
ENTRY_MIME_TYPE = "application/x-phonebook-entry-ids"
_STATUS_ORDER = {Status.ACTIVE: 0, Status.SEPARATED: 1, Status.RESERVED: 2, Status.AVAILABLE: 3}


def user_text(entry: Entry) -> str:
    """What the User column shows for each status."""
    if entry.user_name:
        return entry.user_name
    if entry.status is Status.RESERVED:
        return f"Reserved: {entry.reserved_for}" if entry.reserved_for else "Reserved"
    if entry.status is Status.AVAILABLE:
        return "Spare (unassigned)"
    return ""


def forwarding_text(entry: Entry) -> str:
    if not entry.is_forwarded:
        return ""
    text = f"→ {entry.forward_target}"
    if entry.forward_condition is not ForwardCondition.ALWAYS:
        text += f" ({entry.forward_condition.label.lower()})"
    return text


def _number_key(entry: Entry) -> Any:
    digits = digits_only(entry.number)
    return (len(digits), digits, entry.number)


def _text_key(getter: Callable[[Entry], str]) -> Callable[[Entry], Any]:
    def key(entry: Entry) -> Any:
        value = getter(entry)
        return (value == "", natural_key(value))  # blanks last
    return key


@dataclass(frozen=True)
class Column:
    key: str
    title: str
    text: Callable[[Entry], str]
    width: int = 120
    visible: bool = True
    sort_key: Optional[Callable[[Entry], Any]] = None

    def key_for(self, entry: Entry) -> Any:
        return (self.sort_key or _text_key(self.text))(entry)


COLUMNS: List[Column] = [
    Column("number", "Number", lambda e: e.number, 130, sort_key=_number_key),
    Column("status", "Status", lambda e: e.status.label + (" · Forwarded" if e.is_forwarded else ""), 170,
           sort_key=lambda e: (_STATUS_ORDER[e.status], not e.is_forwarded)),
    Column("user", "User / assignment", user_text, 210),
    Column("position", "Position", lambda e: e.position, 180),
    Column("department", "Department", lambda e: e.department, 150),
    Column("campus", "Campus", lambda e: e.campus, 120),
    Column("building", "Building", lambda e: e.building, 150),
    Column("room", "Room / office", lambda e: e.room, 120),
    Column("ticket", "Ticket #", lambda e: e.ticket_number, 100),
    Column("forwarding", "Forwarding", forwarding_text, 220),
    Column("type", "Type", lambda e: e.number_type.label, 110, visible=False),
    Column("email", "Email", lambda e: e.user_email, 200, visible=False),
    Column("mobile", "Mobile / alt. phone", lambda e: e.user_phone, 150, visible=False),
    Column("employee_id", "Employee ID", lambda e: e.employee_id, 100, visible=False),
    Column("notes", "Notes", lambda e: e.notes.splitlines()[0] if e.notes else "", 220, visible=False),
    Column("updated", "Last updated", lambda e: format_timestamp(e.updated_at), 130, visible=False,
           sort_key=lambda e: e.updated_at),
]
COLUMN_INDEX = {column.key: index for index, column in enumerate(COLUMNS)}


class EntryTableModel(QAbstractTableModel):
    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._rows: List[Entry] = []
        self._sort_column = 0
        self._sort_order = Qt.SortOrder.AscendingOrder
        self._bold = QFont()
        self._bold.setBold(True)
        self._italic = QFont()
        self._italic.setItalic(True)

    # -- data access -------------------------------------------------------
    def set_entries(self, entries: Sequence[Entry]) -> None:
        self.beginResetModel()
        self._rows = list(entries)
        self._sort_rows()
        self.endResetModel()

    def entries(self) -> List[Entry]:
        return list(self._rows)

    def entry_at(self, row: int) -> Optional[Entry]:
        return self._rows[row] if 0 <= row < len(self._rows) else None

    def row_of(self, entry_id: Optional[int]) -> int:
        for row, entry in enumerate(self._rows):
            if entry.id == entry_id:
                return row
        return -1

    # -- Qt model API ------------------------------------------------------
    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return COLUMNS[section].title
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        entry = self._rows[index.row()]
        column = COLUMNS[index.column()]
        if role == Qt.ItemDataRole.DisplayRole:
            return column.text(entry)
        if role == ENTRY_ROLE:
            return entry
        if role == Qt.ItemDataRole.ToolTipRole:
            return self._tooltip(entry, column)
        if role == Qt.ItemDataRole.FontRole:
            if column.key == "number":
                return self._bold
            if column.key == "user" and (entry.status is Status.SEPARATED or not entry.user_name):
                return self._italic
        if role == Qt.ItemDataRole.ForegroundRole and column.key == "user":
            if entry.status is Status.SEPARATED or not entry.user_name:
                return theme.muted_color()
        return None

    def _tooltip(self, entry: Entry, column: Column) -> Optional[str]:
        if column.key == "user" and entry.status is Status.SEPARATED:
            return f"Former user – separated {entry.separated_on}"
        if column.key == "status":
            parts = [entry.status.label]
            if entry.status is Status.SEPARATED:
                parts.append(f"since {entry.separated_on}")
            if entry.status is Status.RESERVED and entry.reserved_for:
                parts.append(f"for {entry.reserved_for}")
            if entry.is_forwarded:
                parts.append(f"forwarded to {entry.forward_target}")
            return " · ".join(parts)
        if column.key == "notes":
            return entry.notes or None
        return column.text(entry) or None

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsDragEnabled

    def mimeTypes(self) -> List[str]:  # noqa: N802
        return [ENTRY_MIME_TYPE]

    def mimeData(self, indexes: List[QModelIndex]) -> QMimeData:  # noqa: N802
        ids = sorted({str(self._rows[i.row()].id) for i in indexes if i.isValid()})
        mime = QMimeData()
        mime.setData(ENTRY_MIME_TYPE, QByteArray(",".join(ids).encode("ascii")))
        mime.setText("\n".join(self._rows[i.row()].number for i in indexes if i.isValid() and i.column() == 0))
        return mime

    def supportedDragActions(self) -> Qt.DropAction:  # noqa: N802
        return Qt.DropAction.MoveAction

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        self._sort_column, self._sort_order = column, order
        self.layoutAboutToBeChanged.emit()
        old_indexes = self.persistentIndexList()
        old_ids = [self._rows[i.row()].id for i in old_indexes]
        self._sort_rows()
        positions = {entry.id: row for row, entry in enumerate(self._rows)}
        new_indexes = [self.index(positions[entry_id], i.column()) for i, entry_id in zip(old_indexes, old_ids)]
        self.changePersistentIndexList(old_indexes, new_indexes)
        self.layoutChanged.emit()

    def _sort_rows(self) -> None:
        column = COLUMNS[self._sort_column]
        self._rows.sort(key=column.key_for, reverse=self._sort_order == Qt.SortOrder.DescendingOrder)


class StatusDelegate(QStyledItemDelegate):
    """Paints the Status column as colored pills."""

    def paint(self, painter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        entry: Entry = index.data(ENTRY_ROLE)
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        style = opt.widget.style() if opt.widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        if entry is None:
            return
        font = pill_font(opt.font)
        x = opt.rect.left() + 6
        center = opt.rect.center().y() + 0.5
        painter.save()
        painter.setClipRect(opt.rect)
        for text, color in theme.status_pills(entry):
            x += paint_pill(painter, x, center, text, color, font) + PILL_GAP
        painter.restore()

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:  # noqa: N802
        entry: Entry = index.data(ENTRY_ROLE)
        base = super().sizeHint(option, index)
        if entry is None:
            return base
        return QSize(pills_width(pill_font(option.font), theme.status_pills(entry)) + 14, base.height())


class EntryTable(QTableView):
    """Sortable entry list. Emits ``entryActivated`` on double-click/Enter."""

    entryActivated = Signal(int)
    currentEntryChanged = Signal(object)  # Entry or None

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.entry_model = EntryTableModel(self)
        self.setModel(self.entry_model)
        self.setItemDelegateForColumn(COLUMN_INDEX["status"], StatusDelegate(self))
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setAlternatingRowColors(True)
        self.setSortingEnabled(True)
        self.setWordWrap(False)
        self.setShowGrid(False)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(max(28, self.fontMetrics().height() + 12))
        header = self.horizontalHeader()
        header.setSectionsMovable(True)
        header.setHighlightSections(False)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header.customContextMenuRequested.connect(self._header_menu)
        header.setStretchLastSection(True)
        for index, column in enumerate(COLUMNS):
            self.setColumnWidth(index, column.width)
            self.setColumnHidden(index, not column.visible)
        self.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.doubleClicked.connect(self._on_double_click)
        # Follow the selection, not the current index: a mouse click moves the current index
        # first and selects the row afterwards, so the selection is what the user sees.
        self.selectionModel().selectionChanged.connect(self._on_selection_changed)

    # -- selection -----------------------------------------------------------
    def set_entries(self, entries: Sequence[Entry], select_id: Optional[int] = None) -> None:
        blocked = self.selectionModel().blockSignals(True)
        try:
            self.entry_model.set_entries(entries)
            row = self.entry_model.row_of(select_id) if select_id is not None else -1
            if row >= 0:
                self._select_row(row)
        finally:
            self.selectionModel().blockSignals(blocked)
        self.currentEntryChanged.emit(self.current_entry())

    def current_entry(self) -> Optional[Entry]:
        rows = self.selectionModel().selectedRows()
        return self.entry_model.entry_at(rows[0].row()) if rows else None

    def select_entry(self, entry_id: int) -> bool:
        row = self.entry_model.row_of(entry_id)
        if row < 0:
            return False
        self._select_row(row)
        return True

    def select_first(self) -> None:
        if self.entry_model.rowCount():
            self._select_row(0)

    def _select_row(self, row: int) -> None:
        index = self.entry_model.index(row, 0)
        self.selectionModel().setCurrentIndex(
            index,
            self.selectionModel().SelectionFlag.ClearAndSelect | self.selectionModel().SelectionFlag.Rows,
        )
        self.scrollTo(index, QAbstractItemView.ScrollHint.EnsureVisible)

    def _on_selection_changed(self, *_: object) -> None:
        self.currentEntryChanged.emit(self.current_entry())

    def _on_double_click(self, index: QModelIndex) -> None:
        entry = self.entry_model.entry_at(index.row())
        if entry is not None:
            self.entryActivated.emit(entry.id)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            entry = self.current_entry()
            if entry is not None:
                self.entryActivated.emit(entry.id)
                return
        super().keyPressEvent(event)

    # -- columns -------------------------------------------------------------
    def _header_menu(self, pos: QPoint) -> None:
        menu = QMenu(self)
        menu.addSection("Show columns")
        for index, column in enumerate(COLUMNS):
            action = menu.addAction(column.title)
            action.setCheckable(True)
            action.setChecked(not self.isColumnHidden(index))
            action.setEnabled(column.key != "number")
            action.toggled.connect(lambda checked, i=index: self.setColumnHidden(i, not checked))
        menu.exec(self.horizontalHeader().mapToGlobal(pos))
