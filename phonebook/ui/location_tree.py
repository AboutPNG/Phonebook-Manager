"""Campus › Building › Room tree with entry counts. Selecting a node scopes the list."""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Dict, List, Optional, Sequence, Set, Tuple

from PySide6.QtCore import QModelIndex, QPersistentModelIndex, QPoint, Qt, Signal
from PySide6.QtGui import QPen, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTreeView, QWidget

from ..models import Campus, Entry, Scope, Status
from . import theme
from .entry_table import ENTRY_MIME_TYPE
from .icons import icon

SCOPE_ROLE = Qt.ItemDataRole.UserRole + 1
Key = Tuple[str, Optional[int]]


def scope_for_entry(entry: Entry) -> Scope:
    """The deepest tree node that holds ``entry``."""
    if entry.room_id is not None:
        return Scope("room", entry.room_id, entry.campus, entry.building, entry.room)
    if entry.building_id is not None:
        return Scope("building", entry.building_id, entry.campus, entry.building)
    if entry.campus_id is not None:
        return Scope("campus", entry.campus_id, entry.campus)
    return Scope(Scope.UNPLACED)


def _keys_for(entry: Entry) -> List[Key]:
    keys: List[Key] = [(Scope.ALL, None)]
    if entry.campus_id is None:
        keys.append((Scope.UNPLACED, None))
        return keys
    keys.append(("campus", entry.campus_id))
    if entry.building_id is not None:
        keys.append(("building", entry.building_id))
    if entry.room_id is not None:
        keys.append(("room", entry.room_id))
    return keys


class LocationTree(QTreeView):
    scopeChanged = Signal(object)                 # Scope
    contextMenuRequestedFor = Signal(object, QPoint)  # Scope, global position
    entriesDropped = Signal(list, object)         # [entry ids], target Scope

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._model = QStandardItemModel(0, 2, self)
        self._model.setHorizontalHeaderLabels(["Location", "Numbers"])
        self.setModel(self._model)
        self.setUniformRowHeights(True)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setAnimated(True)
        self.setIndentation(16)
        header = self.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_context_menu)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DropOnly)
        self.selectionModel().currentChanged.connect(self._on_current_changed)
        self._items: Dict[Key, QStandardItem] = {}
        self._rebuilding = False
        self._drop_index: Optional[QPersistentModelIndex] = None

    # ------------------------------------------------------------------ #
    # Building the tree
    # ------------------------------------------------------------------ #
    def rebuild(self, campuses: Sequence[Campus], entries: Sequence[Entry]) -> None:
        """Re-create all nodes, keeping expansion state and the current node."""
        expanded = self._expanded_keys() if self._items else None
        current = self.current_scope()
        counts: Counter = Counter()
        breakdown: Dict[Key, Counter] = defaultdict(Counter)
        for entry in entries:
            for key in _keys_for(entry):
                counts[key] += 1
                breakdown[key][entry.status] += 1
                breakdown[key]["forwarded"] += int(entry.is_forwarded)

        self._rebuilding = True
        try:
            self._model.removeRows(0, self._model.rowCount())
            self._items.clear()
            root = self._add(self._model.invisibleRootItem(), Scope(), "All locations", "all", counts, breakdown)
            for campus in campuses:
                campus_scope = Scope("campus", campus.id, campus.name)
                campus_item = self._add(root, campus_scope, campus.name, "campus", counts, breakdown)
                for building in campus.buildings:
                    building_scope = Scope("building", building.id, campus.name, building.name)
                    building_item = self._add(campus_item, building_scope, building.name, "building", counts,
                                              breakdown)
                    for room in building.rooms:
                        room_scope = Scope("room", room.id, campus.name, building.name, room.name)
                        self._add(building_item, room_scope, room.name, "room", counts, breakdown)
            if counts[(Scope.UNPLACED, None)]:
                self._add(root, Scope(Scope.UNPLACED), "Unplaced numbers", "unplaced", counts, breakdown)

            if expanded is None:  # first build: show campuses and their buildings
                expanded = {(Scope.ALL, None)} | {("campus", c.id) for c in campuses}
            for key in expanded | {(Scope.ALL, None)}:
                item = self._items.get(key)
                if item is not None:
                    self.setExpanded(item.index(), True)
            target = self._items.get(current.key) or self._items[(Scope.ALL, None)]
            self.setCurrentIndex(target.index())
        finally:
            self._rebuilding = False

    def _add(self, parent: QStandardItem, scope: Scope, text: str, icon_name: str,
             counts: Counter, breakdown: Dict[Key, Counter]) -> QStandardItem:
        count = counts[scope.key]
        name_item = QStandardItem(icon(icon_name), text)
        name_item.setData(scope, SCOPE_ROLE)
        name_item.setEditable(False)
        name_item.setToolTip(self._tooltip(scope, count, breakdown[scope.key]))
        count_item = QStandardItem(str(count))
        count_item.setEditable(False)
        count_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if count == 0:
            count_item.setForeground(theme.muted_color())
        parent.appendRow([name_item, count_item])
        self._items[scope.key] = name_item
        return name_item

    @staticmethod
    def _tooltip(scope: Scope, count: int, stats: Counter) -> str:
        if count == 0:
            return f"{scope.label}\nNo numbers here yet – right-click to add one."
        parts = [f"{stats[s]} {s.label.lower()}" for s in Status if stats[s]]
        if stats["forwarded"]:
            parts.append(f"{stats['forwarded']} forwarded")
        noun = "number" if count == 1 else "numbers"
        return f"{scope.label}\n{count} {noun}: " + ", ".join(parts)

    def _expanded_keys(self) -> Set[Key]:
        return {key for key, item in self._items.items() if self.isExpanded(item.index())}

    # ------------------------------------------------------------------ #
    # Scope access
    # ------------------------------------------------------------------ #
    def current_scope(self) -> Scope:
        index = self.currentIndex()
        if not index.isValid():
            return Scope()
        scope = index.siblingAtColumn(0).data(SCOPE_ROLE)
        return scope if isinstance(scope, Scope) else Scope()

    def scope_at(self, pos: QPoint) -> Optional[Scope]:
        index = self.indexAt(pos)
        if not index.isValid():
            return None
        scope = index.siblingAtColumn(0).data(SCOPE_ROLE)
        return scope if isinstance(scope, Scope) else None

    def select_scope(self, scope: Scope) -> bool:
        item = self._items.get(scope.key)
        if item is None:
            return False
        parent = item.parent()
        while parent is not None:
            self.setExpanded(parent.index(), True)
            parent = parent.parent()
        self.setCurrentIndex(item.index())
        self.scrollTo(item.index())
        return True

    def has_scope(self, scope: Scope) -> bool:
        return scope.key in self._items

    def parent_scope(self, scope: Scope) -> Scope:
        """The node above ``scope`` (``All locations`` for campuses and unknown nodes)."""
        item = self._items.get(scope.key)
        parent = item.parent() if item is not None else None
        data = parent.data(SCOPE_ROLE) if parent is not None else None
        return data if isinstance(data, Scope) else Scope()

    def child_count(self, scope: Scope) -> int:
        """Number of location nodes below ``scope`` (all levels)."""
        item = self._items.get(scope.key)
        if item is None:
            return 0
        total = 0
        pending = [item]
        while pending:
            node = pending.pop()
            for row in range(node.rowCount()):
                child = node.child(row, 0)
                total += 1
                pending.append(child)
        return total

    def expand_locations(self) -> None:
        self.expandAll()

    def collapse_locations(self) -> None:
        self.collapseAll()
        root = self._items.get((Scope.ALL, None))
        if root is not None:
            self.setExpanded(root.index(), True)

    def _on_current_changed(self, current: QModelIndex, previous: QModelIndex) -> None:
        if not self._rebuilding:
            self.scopeChanged.emit(self.current_scope())

    def _on_context_menu(self, pos: QPoint) -> None:
        scope = self.scope_at(pos)
        if scope is not None:
            self.select_scope(scope)
        self.contextMenuRequestedFor.emit(scope or Scope(), self.viewport().mapToGlobal(pos))

    # ------------------------------------------------------------------ #
    # Drag entries from the table onto a location to move them
    # ------------------------------------------------------------------ #
    def _drop_scope(self, event) -> Optional[Scope]:
        if not event.mimeData().hasFormat(ENTRY_MIME_TYPE):
            return None
        scope = self.scope_at(event.position().toPoint())
        if scope is None or not (scope.is_location or scope.kind == Scope.UNPLACED):
            return None
        return scope

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasFormat(ENTRY_MIME_TYPE):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        scope = self._drop_scope(event)
        index = self.indexAt(event.position().toPoint()) if scope else QModelIndex()
        self._drop_index = QPersistentModelIndex(index.siblingAtColumn(0)) if index.isValid() else None
        self.viewport().update()
        if scope is None:
            event.ignore()
        else:
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self._drop_index = None
        self.viewport().update()
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802
        scope = self._drop_scope(event)
        self._drop_index = None
        self.viewport().update()
        if scope is None:
            event.ignore()
            return
        raw = bytes(event.mimeData().data(ENTRY_MIME_TYPE).data()).decode("ascii")
        ids = [int(part) for part in raw.split(",") if part.strip().isdigit()]
        event.setDropAction(Qt.DropAction.MoveAction)
        event.accept()
        if ids:
            self.entriesDropped.emit(ids, scope)

    def drawRow(self, painter, option, index) -> None:  # noqa: N802
        super().drawRow(painter, option, index)
        if self._drop_index is not None and self._drop_index.isValid() and \
                index.siblingAtColumn(0) == QModelIndex(self._drop_index):
            painter.save()
            pen = QPen(self.palette().highlight().color(), 2)
            painter.setPen(pen)
            painter.drawRoundedRect(option.rect.adjusted(1, 1, -2, -2), 4, 4)
            painter.restore()
