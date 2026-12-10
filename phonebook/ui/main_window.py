"""Main window: location tree | live search + entry list | details of the selected number."""
from __future__ import annotations

import csv
import html
import sqlite3
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from PySide6 import __version__ as PYSIDE_VERSION
from PySide6.QtCore import QByteArray, QEvent, QObject, QPoint, QSettings, QSize, Qt, QTimer, QUrl, qVersion
from PySide6.QtGui import QAction, QDesktopServices, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTextBrowser,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, __version__
from ..csv_io import apply_import, export_csv, plan_import
from ..database import DatabaseError, backup, connect, delete_database_files
from ..models import (
    LOCATION_KIND_LABELS,
    STATUS_DESCRIPTIONS,
    Entry,
    NotFoundError,
    PhonebookError,
    Scope,
    Status,
    digits_only,
    natural_key,
)
from ..paths import default_db_path, demo_db_path
from ..search import SearchIndex, status_matches
from ..seed import load_sample_data
from ..service import PhonebookService
from . import theme
from .action_dialogs import (
    ActionDialog,
    AssignDialog,
    DepartmentsDialog,
    ForwardingDialog,
    MoveDialog,
    NewLocationDialog,
    ReleaseDialog,
    ReserveDialog,
    SeparateDialog,
)
from .detail_panel import DetailPanel
from .entry_dialog import EntryDialog, HistoryDialog
from .entry_table import COLUMNS, EntryTable
from .icons import app_icon, dot_icon, icon
from .location_tree import LocationTree, scope_for_entry
from .widgets import muted_label

# (filter key, label, dot color)
STATUS_CHIPS: Tuple[Tuple[str, str, Optional[str]], ...] = (
    ("all", "All", None),
    ("active", "Active", theme.STATUS_COLORS[Status.ACTIVE]),
    ("separated", "Separated", theme.STATUS_COLORS[Status.SEPARATED]),
    ("reserved", "Reserved", theme.STATUS_COLORS[Status.RESERVED]),
    ("available", "Available", theme.STATUS_COLORS[Status.AVAILABLE]),
    ("forwarded", "Forwarded", theme.FORWARD_COLOR),
)

_CHIP_STYLE = """
QToolButton#chip { border: 1px solid palette(mid); border-radius: 11px; padding: 2px 10px; }
QToolButton#chip:hover { border-color: palette(highlight); }
QToolButton#chip:checked { background: palette(highlight); color: palette(highlighted-text);
                           border-color: palette(highlight); }
"""

SEARCH_TIPS_HTML = """
<p>Results update as you type. Every word has to match the <i>start of a word</i> in the number, user, email,
position, department, campus, building, room/office, ticket numbers (including earlier tickets), status,
forwarding, reservation or separation details, or notes.</p>
<table cellpadding="3">
<tr><td><code>kim</code></td><td>“Grace Kim”, “Kimball Hall”… but not “Akim”</td></tr>
<tr><td><code>2012200</code></td><td>three or more digits also match inside phone numbers, however they are
formatted – e.g. (555) 201-2200 and numbers forwarded to it</td></tr>
<tr><td><code>"science hall"</code></td><td>quotes keep a phrase together</td></tr>
<tr><td><code>dept:finance</code></td><td>search one field: <code>number</code>, <code>user</code>,
<code>email</code>, <code>position</code>, <code>dept</code>, <code>campus</code>, <code>building</code>,
<code>room</code>, <code>ticket</code>, <code>notes</code>, <code>reserved</code>, <code>fwd</code></td></tr>
<tr><td><code>was:okafor</code></td><td>current <i>or previous</i> users of a number</td></tr>
<tr><td><code>status:reserved</code>, <code>is:forwarded</code></td><td>status and forwarding</td></tr>
<tr><td><code>-tower</code></td><td>exclude matches</td></tr>
</table>
<p>The search covers the location selected in the tree – pick <b>All locations</b> to search everywhere.
<b>↓</b> or <b>Enter</b> jumps to the results, <b>Esc</b> clears the search.</p>
"""


def _guide_html() -> str:
    rows = "".join(
        f'<tr><td style="color:{theme.STATUS_COLORS[s]};"><b>{s.label}</b></td>'
        f"<td>{html.escape(STATUS_DESCRIPTIONS[s])}</td></tr>"
        for s in Status
    )
    return f"""
<h2>{APP_NAME} – quick guide</h2>
<h3>Browse by location</h3>
<p>The tree on the left groups numbers by <b>Campus › Building › Room/office</b>. Select a node to list the numbers
there, including everything below it. Right-click a node to add a number there or to create, rename or delete
locations. Drag a number from the list onto another location to move it.</p>
<h3>Add numbers</h3>
<p><b>Add Entry</b> (Ctrl+N) opens a form pre-filled with the selected location. Type any campus, building and
room/office: existing ones are suggested, and new ones are created automatically, so the number is filed in the
right place in the tree. <b>Save &amp; Add Another</b> keeps the location and suggests the next number.</p>
<h3>Statuses</h3>
<table cellpadding="3">{rows}</table>
<p><b>Forwarding</b> is independent of the status: any number can forward calls to another number, a department
queue, voicemail or an external number, while keeping its own user and location.</p>
<h3>Lifecycle actions</h3>
<ul>
<li><b>Separate</b> – the user left the organization. Only the status changes; the number, location, position,
department and tickets are kept, and the separation date and ticket are recorded. Optionally forward the calls.</li>
<li><b>Reserve</b> – hold the number for an upcoming hire, a department and/or a location.</li>
<li><b>Assign</b> – give the number to a (new) user; earlier users stay in the history (search <code>was:name</code>).</li>
<li><b>Mark available</b> – make it a spare number.</li>
<li><b>Move</b> – change the location, with an optional move ticket.</li>
</ul>
<p>Every change is written to the number's history with the date, the Windows/Linux user who made it and the
ticket number. Double-click a number (or press Enter) to edit all of its fields.</p>
<h3>Live search</h3>
{SEARCH_TIPS_HTML}
"""


class MainWindow(QMainWindow):
    """The application window. Owns the database connection of ``service``."""

    def __init__(self, service: PhonebookService, db_path: Path, *, demo: bool = False,
                 settings: Optional[QSettings] = None) -> None:
        super().__init__()
        self.service = service
        self.db_path = Path(db_path)
        self.demo = demo
        self.settings = settings if settings is not None else QSettings()
        self._entries: List[Entry] = []
        self._index = SearchIndex([])
        self._by_id: Dict[int, Entry] = {}
        self._by_digits: Dict[str, Entry] = {}
        self._forwarded_from: Dict[str, List[Entry]] = {}
        self._status_filter = "all"
        self._sticky_id: Optional[int] = None   # keep a just-edited entry visible until filters change
        self._quiet = False                     # ignore tree selection signals while we drive the tree
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(90)
        self._search_timer.timeout.connect(self.apply_filters)

        self.setWindowIcon(app_icon())
        self._default_size()
        self._create_actions()
        self._create_widgets()
        self._create_menus()
        self._create_toolbar()
        self._restore_settings()
        self.refresh()
        self._update_title()
        self.search.setFocus()

    # ================================================================== #
    # Construction
    # ================================================================== #
    def _default_size(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            available = screen.availableGeometry()
            self.resize(min(1480, int(available.width() * 0.92)), min(900, int(available.height() * 0.9)))
        else:
            self.resize(1400, 860)

    def _action(self, key: str, text: str, slot: Callable[[], object], *, icon_name: str = "",
                shortcut: object = None, icon_text: str = "", tip: str = "") -> QAction:
        action = QAction(text, self)
        if icon_name:
            action.setIcon(icon(icon_name))
        if icon_text:
            action.setIconText(icon_text)
        if isinstance(shortcut, QKeySequence.StandardKey):
            action.setShortcuts(shortcut)
        elif shortcut:
            action.setShortcut(QKeySequence(shortcut))
        plain = text.replace("&&", "\0").replace("&", "").replace("\0", "&").rstrip(".…")
        keys = action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
        action.setToolTip(f"{tip or plain}" + (f" ({keys})" if keys else ""))
        if tip:
            action.setStatusTip(tip)
        action.triggered.connect(lambda _checked=False: slot())
        self.action_map[key] = action
        return action

    def _create_actions(self) -> None:
        self.action_map: Dict[str, QAction] = {}
        a = self._action
        # Entry
        a("add", "&Add Entry…", self.add_entry, icon_name="add", shortcut=QKeySequence.StandardKey.New,
          icon_text="Add Entry", tip="Add a number; it is filed under the campus/building/room you enter")
        a("edit", "&Edit Entry…", self.edit_entry, icon_name="edit", shortcut="Ctrl+E", icon_text="Edit",
          tip="Edit all fields of the selected number")
        a("forward", "Call &Forwarding…", self.forward_entry, icon_name="forward", shortcut="Ctrl+Shift+F",
          icon_text="Forward", tip="Forward calls to another number, a queue, voicemail or an external number")
        a("separate", "&Separate Employee…", self.separate_entry, icon_name="separate", icon_text="Separate",
          tip="Mark the user as a former employee; the number and its details are kept")
        a("reserve", "&Reserve Number…", self.reserve_entry, icon_name="reserve", icon_text="Reserve",
          tip="Hold the number for an upcoming hire, a department or a location")
        a("assign", "Assi&gn to User…", self.assign_entry, icon_name="assign", icon_text="Assign",
          tip="Give the number to a (new) user")
        a("release", "Mark A&vailable…", self.release_entry, icon_name="available", icon_text="Mark available",
          tip="Make the number a spare: removes the user, keeps the location")
        a("move", "&Move to Location…", self.move_entry, icon_name="move", shortcut="Ctrl+M", icon_text="Move",
          tip="Move the number to another campus/building/room")
        a("delete", "&Delete Entry…", self.delete_entry, icon_name="delete", shortcut=QKeySequence.StandardKey.Delete,
          icon_text="Delete", tip="Permanently delete the number and its history")
        a("history", "Show &History…", self.show_history, icon_name="history", shortcut="Ctrl+H",
          tip="Every change made to the number")
        a("copy", "&Copy Number", self.copy_number, icon_name="copy", shortcut=QKeySequence.StandardKey.Copy)
        a("reveal", "Show in &Location Tree", lambda: self.reveal_entry(), icon_name="locate", shortcut="Ctrl+L")
        # Locations
        a("new_campus", "New &Campus…", lambda: self.new_location("campus"), icon_name="campus")
        a("new_building", "New &Building…", lambda: self.new_location("building"), icon_name="building")
        a("new_room", "New &Room/Office…", lambda: self.new_location("room"), icon_name="room")
        a("rename_location", "Re&name Location…", self.rename_location, shortcut="F2")
        a("delete_location", "Delete &Location…", self.delete_location)
        a("departments", "&Departments…", self.manage_departments, icon_name="tag",
          tip="Rename, merge or delete departments")
        # File
        a("new_db", "&New Database…", self.new_database, tip="Start an empty phonebook in a new file")
        a("open_db", "&Open Database…", self.open_database, icon_name="database", shortcut=QKeySequence.StandardKey.Open)
        a("show_folder", "Show Database in &Folder", self.show_database_folder)
        a("backup", "&Back Up Database…", self.backup_database, tip="Save a copy of the whole database")
        a("import", "&Import CSV…", self.import_csv, icon_name="import", icon_text="Import",
          tip="Add or update numbers from a CSV file (e.g. exported from a spreadsheet)")
        a("export_all", "&Export All to CSV…", lambda: self.export_entries(current_view=False), icon_name="export",
          icon_text="Export")
        a("export_view", "Export C&urrent View to CSV…", lambda: self.export_entries(current_view=True))
        a("load_sample", "Load &Sample Data", self.load_sample, tip="Fill this empty database with the sample "
                                                                    "organization")
        a("open_demo", "Open &Demo Phonebook", self.open_demo, tip="Explore sample data in a separate database")
        a("leave_demo", "Switch to &My Phonebook", self.leave_demo)
        a("reset_demo", "&Reset Demo Data…", self.reset_demo)
        a("quit", "&Quit", self.close, shortcut=QKeySequence.StandardKey.Quit)
        # View / help
        a("find", "&Find…", self.focus_search, icon_name="search", shortcut=QKeySequence.StandardKey.Find)
        a("clear_filters", "&Clear Search and Filters", self.clear_filters)
        a("expand", "&Expand All Locations", lambda: self.tree.expand_locations())
        a("collapse", "Co&llapse All Locations", lambda: self.tree.collapse_locations())
        a("refresh", "&Refresh", lambda: self.refresh(), icon_name="refresh", shortcut=QKeySequence.StandardKey.Refresh)
        a("guide", "&Quick Guide", self.show_guide, shortcut=QKeySequence.StandardKey.HelpContents)
        a("search_tips", "&Search Tips", self.show_search_tips)
        a("about", f"&About {APP_NAME}", self.show_about)

    def _create_widgets(self) -> None:
        # -- location tree -------------------------------------------------
        self.tree = LocationTree()
        self.tree.scopeChanged.connect(self._on_scope_changed)
        self.tree.contextMenuRequestedFor.connect(self._tree_menu)
        self.tree.entriesDropped.connect(self._on_entries_dropped)
        tree_title = QLabel("<b>Locations</b>")
        new_location = QToolButton()
        new_location.setIcon(icon("add"))
        new_location.setToolTip("New campus, building or room/office")
        new_location.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        new_location.setAutoRaise(True)
        new_menu = QMenu(new_location)
        for key in ("new_campus", "new_building", "new_room"):
            new_menu.addAction(self.action_map[key])
        new_location.setMenu(new_menu)
        tree_header = QHBoxLayout()
        tree_header.setContentsMargins(4, 0, 0, 0)
        tree_header.addWidget(tree_title)
        tree_header.addStretch(1)
        tree_header.addWidget(new_location)
        tree_panel = QWidget()
        tree_layout = QVBoxLayout(tree_panel)
        tree_layout.setContentsMargins(4, 4, 0, 4)
        tree_layout.addLayout(tree_header)
        tree_layout.addWidget(self.tree, 1)
        tree_layout.addWidget(muted_label("Tip: drag a number onto a location to move it."))

        # -- search + status chips -------------------------------------------
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search numbers, people, positions, departments, locations, tickets, "
                                       "status, forwarding…")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icon("search"), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setToolTip("Live search – results update as you type (Ctrl+F). Press F1 for tips.")
        self.search.textChanged.connect(self._on_search_text)
        self.search.installEventFilter(self)
        font = self.search.font()
        font.setPointSizeF(max(font.pointSizeF(), 9) * 1.1)
        self.search.setFont(font)
        self.search.setMinimumHeight(self.search.sizeHint().height() + 6)
        tips = QToolButton()
        tips.setText("?")
        tips.setToolTip("Search tips")
        tips.setAutoRaise(True)
        tips.clicked.connect(self.show_search_tips)
        search_row = QHBoxLayout()
        search_row.addWidget(self.search, 1)
        search_row.addWidget(tips)

        self.chip_group = QButtonGroup(self)
        self.chip_group.setExclusive(True)
        self._chips: Dict[str, QToolButton] = {}
        chips = QWidget()
        chips.setStyleSheet(_CHIP_STYLE)
        chip_row = QHBoxLayout(chips)
        chip_row.setContentsMargins(0, 0, 0, 0)
        chip_row.setSpacing(6)
        for index, (key, label, color) in enumerate(STATUS_CHIPS):
            chip = QToolButton()
            chip.setObjectName("chip")
            chip.setCheckable(True)
            chip.setText(label)
            chip.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            if color:
                chip.setIcon(dot_icon(color, 10))
            chip.setToolTip("Show all numbers" if key == "all" else
                            "Show forwarded numbers" if key == "forwarded" else
                            f"{label}: {STATUS_DESCRIPTIONS[Status(key)]}")
            self.chip_group.addButton(chip, index)
            self._chips[key] = chip
            chip_row.addWidget(chip)
        chip_row.addStretch(1)
        self._chips["all"].setChecked(True)
        self.chip_group.idClicked.connect(lambda index: self.set_status_filter(STATUS_CHIPS[index][0]))

        # -- scope header ----------------------------------------------------
        self.scope_label = QLabel()
        self.scope_label.setTextFormat(Qt.TextFormat.RichText)
        self.scope_label.setWordWrap(True)
        self.scope_label.linkActivated.connect(self._on_header_link)
        self.add_here = QToolButton()
        self.add_here.setIcon(icon("add"))
        self.add_here.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.add_here.clicked.connect(lambda: self.add_entry())
        header_row = QHBoxLayout()
        header_row.addWidget(self.scope_label, 1)
        header_row.addWidget(self.add_here)

        # -- table + empty state --------------------------------------------
        self.table = EntryTable()
        self.table.entryActivated.connect(self.edit_entry)
        self.table.currentEntryChanged.connect(self._on_entry_changed)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_menu)
        for key in ("delete", "copy"):
            # Delete / Ctrl+C only act on the list, never while typing elsewhere.
            action = self.action_map[key]
            action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            self.table.addAction(action)
        self.empty = _EmptyState()
        self.list_stack = QStackedWidget()
        self.list_stack.addWidget(self.table)
        self.list_stack.addWidget(self.empty)

        middle = QWidget()
        middle_layout = QVBoxLayout(middle)
        middle_layout.setContentsMargins(6, 4, 6, 4)
        middle_layout.addLayout(search_row)
        middle_layout.addWidget(chips)
        middle_layout.addSpacing(2)
        middle_layout.addLayout(header_row)
        middle_layout.addWidget(self.list_stack, 1)

        # -- details -----------------------------------------------------------
        self.detail = DetailPanel(self.action_map)
        self.detail.linkActivated.connect(self._on_detail_link)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.addWidget(tree_panel)
        self.splitter.addWidget(middle)
        self.splitter.addWidget(self.detail)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 0)
        self.splitter.setCollapsible(1, False)
        self._splitter_restored = False
        self._shown_once = False

        # -- demo banner ---------------------------------------------------------
        self.banner = QFrame()
        self.banner.setObjectName("demoBanner")
        self.banner.setStyleSheet("QFrame#demoBanner { background: #FFF4CE; border-bottom: 1px solid #E0C97A; }"
                                  "QFrame#demoBanner QLabel { color: #4A3B00; }")
        banner_text = QLabel("<b>Demo phonebook.</b> You are exploring sample data stored in a separate demo "
                             "database – try the tree, the live search and the Separate / Reserve / Forward "
                             "actions. Your own phonebook is not affected.")
        banner_text.setWordWrap(True)
        reset = QPushButton("Reset Demo Data")
        reset.clicked.connect(self.reset_demo)
        leave = QPushButton("Switch to My Phonebook")
        leave.clicked.connect(self.leave_demo)
        banner_layout = QHBoxLayout(self.banner)
        banner_layout.setContentsMargins(10, 6, 10, 6)
        banner_layout.addWidget(banner_text, 1)
        banner_layout.addWidget(reset)
        banner_layout.addWidget(leave)

        central = QWidget()
        central_layout = QVBoxLayout(central)
        central_layout.setContentsMargins(0, 0, 0, 0)
        central_layout.setSpacing(0)
        central_layout.addWidget(self.banner)
        central_layout.addWidget(self.splitter, 1)
        self.setCentralWidget(central)

        self.db_label = QLabel()
        self.db_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.statusBar().addPermanentWidget(self.db_label)

    def _create_menus(self) -> None:
        m = self.action_map
        bar = self.menuBar()
        file_menu = bar.addMenu("&File")
        for key in ("new_db", "open_db", "show_folder", None, "backup", None, "import", "export_all",
                    "export_view", None, "load_sample", "open_demo", "leave_demo", "reset_demo", None, "quit"):
            file_menu.addSeparator() if key is None else file_menu.addAction(m[key])
        entry_menu = bar.addMenu("&Entry")
        for key in ("add", "edit", None, "forward", "separate", "reserve", "assign", "release", "move", None,
                    "history", "copy", "reveal", None, "delete"):
            entry_menu.addSeparator() if key is None else entry_menu.addAction(m[key])
        location_menu = bar.addMenu("&Location")
        for key in ("new_campus", "new_building", "new_room", None, "rename_location", "delete_location", None,
                    "departments"):
            location_menu.addSeparator() if key is None else location_menu.addAction(m[key])
        view_menu = bar.addMenu("&View")
        for key in ("find", "clear_filters", None, "expand", "collapse", None, "refresh"):
            view_menu.addSeparator() if key is None else view_menu.addAction(m[key])
        columns = view_menu.addMenu("&Columns")
        columns.aboutToShow.connect(lambda: self._fill_columns_menu(columns))
        help_menu = bar.addMenu("&Help")
        for key in ("guide", "search_tips", None, "about"):
            help_menu.addSeparator() if key is None else help_menu.addAction(m[key])

    def _fill_columns_menu(self, menu: QMenu) -> None:
        menu.clear()
        for index, column in enumerate(COLUMNS):
            action = menu.addAction(column.title)
            action.setCheckable(True)
            action.setChecked(not self.table.isColumnHidden(index))
            action.setEnabled(column.key != "number")
            action.toggled.connect(lambda checked, i=index: self.table.setColumnHidden(i, not checked))

    def _create_toolbar(self) -> None:
        bar = self.addToolBar("Main toolbar")
        bar.setObjectName("mainToolbar")
        bar.setMovable(False)
        bar.setIconSize(QSize(18, 18))
        bar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        bar.addAction(self.action_map["add"])
        new_location = QToolButton()
        new_location.setText("New Location")
        new_location.setIcon(icon("building"))
        new_location.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        new_location.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(new_location)
        for key in ("new_campus", "new_building", "new_room"):
            menu.addAction(self.action_map[key])
        new_location.setMenu(menu)
        bar.addWidget(new_location)
        bar.addAction(self.action_map["departments"])
        bar.addSeparator()
        for key in ("edit", "forward", "separate", "reserve", "assign", "release", "move"):
            bar.addAction(self.action_map[key])
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        bar.addWidget(spacer)
        bar.addAction(self.action_map["import"])
        bar.addAction(self.action_map["export_all"])

    # ================================================================== #
    # Settings
    # ================================================================== #
    def _restore_settings(self) -> None:
        s = self.settings
        geometry = s.value("window/geometry")
        if isinstance(geometry, QByteArray) and not geometry.isEmpty():
            self.restoreGeometry(geometry)
        state = s.value("window/state")
        if isinstance(state, QByteArray) and not state.isEmpty():
            self.restoreState(state)
        splitter = s.value("window/splitter")
        if isinstance(splitter, QByteArray) and not splitter.isEmpty():
            self._splitter_restored = self.splitter.restoreState(splitter)
        header = s.value("table/header")
        if isinstance(header, QByteArray) and not header.isEmpty() and \
                s.value("table/columns", 0, type=int) == len(COLUMNS):
            self.table.horizontalHeader().restoreState(header)

    def save_settings(self) -> None:
        s = self.settings
        s.setValue("window/geometry", self.saveGeometry())
        s.setValue("window/state", self.saveState())
        s.setValue("window/splitter", self.splitter.saveState())
        s.setValue("table/header", self.table.horizontalHeader().saveState())
        s.setValue("table/columns", len(COLUMNS))
        if not self.demo:
            s.setValue("lastDatabase", str(self.db_path))
        s.sync()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        if not self._shown_once:
            self._shown_once = True
            if not self._splitter_restored:
                self.size_panes()

    def size_panes(self) -> None:
        """Default pane widths: tree and details keep their width, the list gets the rest."""
        total = max(self.splitter.width(), self.width() - 20)
        tree, detail = 300, 400
        self.splitter.setSizes([tree, max(420, total - tree - detail), detail])

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        self.save_settings()
        super().closeEvent(event)

    def close_database(self) -> None:
        try:
            self.service.conn.close()
        except sqlite3.Error:  # pragma: no cover - closing never matters at exit
            pass

    # ================================================================== #
    # Loading and filtering
    # ================================================================== #
    def refresh(self, select_id: Optional[int] = None) -> None:
        """Reload everything from the database (keeps the tree node and the selection)."""
        entries = self.service.list_entries()
        self._entries = entries
        self._index = SearchIndex(entries)
        self._by_id = {e.id: e for e in entries}
        self._by_digits = {}
        for e in entries:
            self._by_digits.setdefault(digits_only(e.number), e)
        self._forwarded_from = defaultdict(list)
        for e in entries:
            target = digits_only(e.forward_target) if e.is_forwarded else ""
            if target and target in self._by_digits:
                self._forwarded_from[target].append(e)
        self._quiet = True
        try:
            self.tree.rebuild(self.service.location_tree(), entries)
        finally:
            self._quiet = False
        self.apply_filters(select_id)
        self._update_status_bar()
        self._update_demo_ui()

    def apply_filters(self, select_id: Optional[int] = None) -> None:
        """Show the entries of the selected tree node that match the search and status filter."""
        self._search_timer.stop()
        scope = self.tree.current_scope()
        query = self.search.text()
        in_scope = self._index.filter(query, scope=scope)
        results = [e for e in in_scope if status_matches(e, self._status_filter)]
        if self._sticky_id is not None and all(e.id != self._sticky_id for e in results):
            sticky = self._by_id.get(self._sticky_id)
            if sticky is not None and scope.contains(sticky):
                results.append(sticky)
        if select_id is None:
            current = self.table.current_entry()
            select_id = current.id if current is not None else None
        self.table.set_entries(results, select_id)
        if self.table.current_entry() is None and len(results) == 1 and query.strip():
            self.table.select_first()
        self._update_chips(in_scope)
        self._update_scope_header(scope, query, results)
        self._update_empty_state(scope, query, results)
        self._update_location_actions(scope)

    def _update_chips(self, in_scope: Sequence[Entry]) -> None:
        counts: Dict[str, int] = {key: 0 for key, _, _ in STATUS_CHIPS}
        counts["all"] = len(in_scope)
        for e in in_scope:
            counts[e.status.value] += 1
            counts["forwarded"] += int(e.is_forwarded)
        for key, label, _ in STATUS_CHIPS:
            self._chips[key].setText(f"{label}  {counts[key]}")

    def _scope_total(self, scope: Scope) -> int:
        return sum(1 for e in self._entries if scope.contains(e))

    def _update_scope_header(self, scope: Scope, query: str, results: Sequence[Entry]) -> None:
        muted = theme.muted_color().name()
        total = self._scope_total(scope)
        where = html.escape(scope.label)
        noun = "number" if total == 1 else "numbers"
        filtered = bool(query.strip()) or self._status_filter != "all"
        if not filtered:
            text = f"<b>{where}</b> &nbsp;<span style='color:{muted};'>{total} {noun}</span>"
        else:
            parts = [f"<b>{len(results)}</b> of {total} {noun} in <b>{where}</b>"]
            if query.strip():
                parts.append(f"match “{html.escape(query.strip())}”")
            if self._status_filter != "all":
                parts.append(f"({html.escape(self._chip_label(self._status_filter).lower())} only)")
            links = []
            if scope.kind != Scope.ALL and query.strip():
                links.append('<a href="all">Search all locations</a>')
            links.append('<a href="clear">Clear filters</a>')
            text = " ".join(parts) + f" &nbsp;<span style='color:{muted};'>·</span> " + " · ".join(links)
        self.scope_label.setText(text)
        if scope.is_location:
            self.add_here.setText("Add number here")
            self.add_here.setToolTip(f"Add a number in {scope.label} (Ctrl+N)")
        else:
            self.add_here.setText("Add number")
            self.add_here.setToolTip("Add a number (Ctrl+N)")

    @staticmethod
    def _chip_label(key: str) -> str:
        return next(label for k, label, _ in STATUS_CHIPS if k == key)

    def _update_empty_state(self, scope: Scope, query: str, results: Sequence[Entry]) -> None:
        if results:
            self.list_stack.setCurrentWidget(self.table)
            return
        buttons: List[Tuple[str, Callable[[], object]]] = []
        if not self._entries:
            title = "Your phonebook is empty"
            text = ("Add your first number – the campus, building and room/office you type are created "
                    "automatically – or import a CSV file.")
            buttons.append(("Add First Number", self.add_entry))
            buttons.append(("Import CSV…", self.import_csv))
            if not self.demo:
                text += " Want to look around first? Open the demo phonebook with sample data."
                buttons.append(("Open Demo Phonebook", self.open_demo))
        elif query.strip() or self._status_filter != "all":
            title = "No matching numbers"
            what = f"“{query.strip()}”" if query.strip() else "the filter"
            text = f"Nothing in {scope.label} matches {what}"
            if self._status_filter != "all":
                text += f" with status {self._chip_label(self._status_filter)}"
            text += "."
            elsewhere = len([e for e in self._index.filter(query) if status_matches(e, self._status_filter)])
            if scope.kind != Scope.ALL and elsewhere:
                noun = "match" if elsewhere == 1 else "matches"
                buttons.append((f"Show {elsewhere} {noun} in all locations", self.search_all_locations))
            if query.strip():
                buttons.append(("Clear Search", self.clear_search))
            if self._status_filter != "all":
                buttons.append(("Show All Statuses", lambda: self.set_status_filter("all")))
        elif scope.kind == Scope.UNPLACED:
            title = "No unplaced numbers"
            text = "Every number has a location."
        else:
            title = f"No numbers in {scope.name} yet"
            text = ("Add a number here, or drag numbers from the list onto this location in the tree to move "
                    "them here.")
            buttons.append(("Add Number Here", self.add_entry))
        self.empty.show_state(title, text, buttons)
        self.list_stack.setCurrentWidget(self.empty)

    def _update_status_bar(self) -> None:
        total = len(self._entries)
        noun = "number" if total == 1 else "numbers"
        label = "Demo database" if self.demo else "Database"
        self.db_label.setText(f"{total} {noun} · {label}: {self.db_path}")
        self.db_label.setToolTip(str(self.db_path))

    def _update_title(self) -> None:
        suffix = " (demo data)" if self.demo else ""
        self.setWindowTitle(f"{APP_NAME} – {self.db_path.name}{suffix}")

    def _update_demo_ui(self) -> None:
        self.banner.setVisible(self.demo)
        self.action_map["open_demo"].setVisible(not self.demo)
        self.action_map["leave_demo"].setVisible(self.demo)
        self.action_map["reset_demo"].setVisible(self.demo)
        self.action_map["load_sample"].setEnabled(not self._entries)

    # -- filter controls -------------------------------------------------------
    def _on_search_text(self, _text: str) -> None:
        self._sticky_id = None
        self._search_timer.start()

    def set_status_filter(self, key: str) -> None:
        self._sticky_id = None
        self._status_filter = key
        chip = self._chips[key]
        if not chip.isChecked():
            chip.setChecked(True)
        self.apply_filters()

    def clear_search(self) -> None:
        self._sticky_id = None
        blocked = self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(blocked)
        self.apply_filters()

    def clear_filters(self) -> None:
        self._status_filter = "all"
        self._chips["all"].setChecked(True)
        self.clear_search()

    def search_all_locations(self) -> None:
        self._select_scope_quietly(Scope())
        self.apply_filters()

    def focus_search(self) -> None:
        self.search.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.search.selectAll()

    def _select_scope_quietly(self, scope: Scope) -> bool:
        self._quiet = True
        try:
            return self.tree.select_scope(scope)
        finally:
            self._quiet = False

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        if obj is self.search and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key in (Qt.Key.Key_Down, Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_PageDown):
                if self._search_timer.isActive():
                    self.apply_filters()
                if self.table.entry_model.rowCount():
                    if self.table.current_entry() is None:
                        self.table.select_first()
                    self.table.setFocus(Qt.FocusReason.OtherFocusReason)
                return True
            if key == Qt.Key.Key_Escape:
                if self.search.text():
                    self.clear_search()
                elif self._status_filter != "all":
                    self.set_status_filter("all")
                return True
        return super().eventFilter(obj, event)

    def _on_scope_changed(self, scope: Scope) -> None:
        if self._quiet:
            return
        self._sticky_id = None
        self.apply_filters()

    def _on_header_link(self, link: str) -> None:
        if link == "all":
            self.search_all_locations()
        elif link == "clear":
            self.clear_filters()

    # ================================================================== #
    # Selection and details
    # ================================================================== #
    def _on_entry_changed(self, entry: Optional[Entry]) -> None:
        self._update_entry_actions(entry)
        if entry is None:
            self.detail.set_entry(None)
            return
        target = self._by_digits.get(digits_only(entry.forward_target)) if entry.is_forwarded else None
        sources = [e for e in self._forwarded_from.get(digits_only(entry.number), []) if e.id != entry.id]
        self.detail.set_entry(entry, history=self.service.history(entry.id, limit=5), forward_target=target,
                              forwarded_from=sources)

    def _update_entry_actions(self, entry: Optional[Entry]) -> None:
        m = self.action_map
        has = entry is not None
        for key in ("edit", "forward", "move", "delete", "history", "copy", "reveal", "reserve", "assign"):
            m[key].setEnabled(has)
        m["separate"].setEnabled(bool(has and entry.status is Status.ACTIVE and entry.user_name))
        m["release"].setEnabled(bool(has and entry.status is not Status.AVAILABLE))
        active = bool(has and entry.status is Status.ACTIVE)
        m["assign"].setText("Reassi&gn to Another User…" if active else "Assi&gn to User…")
        m["assign"].setIconText("Reassign" if active else "Assign")
        reserved = bool(has and entry.status is Status.RESERVED)
        m["reserve"].setText("Edit &Reservation…" if reserved else "&Reserve Number…")
        m["reserve"].setIconText("Reservation" if reserved else "Reserve")
        m["forward"].setIconText("Forwarding" if has and entry.is_forwarded else "Forward")
        if has and not m["separate"].isEnabled():
            m["separate"].setToolTip("Only active numbers with a user can be separated")
        else:
            m["separate"].setToolTip("Mark the user as a former employee; the number and its details are kept")

    def _update_location_actions(self, scope: Scope) -> None:
        m = self.action_map
        m["new_building"].setEnabled(scope.kind in ("campus", "building", "room"))
        m["new_room"].setEnabled(scope.kind in ("building", "room"))
        m["rename_location"].setEnabled(scope.is_location)
        m["delete_location"].setEnabled(scope.is_location)

    def _on_detail_link(self, link: str) -> None:
        if link == "reveal":
            self.reveal_entry()
        elif link == "history":
            self.show_history()
        elif link.startswith("entry:"):
            try:
                self.reveal_entry(int(link.split(":", 1)[1]))
            except ValueError:
                pass

    def current_entry(self) -> Optional[Entry]:
        return self.table.current_entry()

    def _fresh(self, entry_id: Optional[int] = None) -> Optional[Entry]:
        """The entry as currently stored (``None`` if nothing is selected or it was deleted)."""
        if entry_id is None:
            current = self.table.current_entry()
            if current is None:
                return None
            entry_id = current.id
        try:
            return self.service.get_entry(entry_id)
        except NotFoundError as exc:
            QMessageBox.information(self, APP_NAME, str(exc))
            self.refresh()
            return None

    def reveal_entry(self, entry_id: Optional[int] = None, *, keep_filters: bool = False) -> None:
        """Select the entry's location in the tree and the entry in the list.

        If the search or status filter would hide it, the filters are cleared
        (or, with ``keep_filters``, the entry is kept visible anyway).
        """
        if entry_id is None:
            current = self.table.current_entry()
            if current is None:
                return
            entry_id = current.id
        entry = self._by_id.get(entry_id)
        if entry is None:
            return
        scope = scope_for_entry(entry)
        self._select_scope_quietly(scope)
        visible = any(e.id == entry_id for e in self._index.filter(self.search.text(), scope=scope)
                      if status_matches(e, self._status_filter))
        if keep_filters:
            self._sticky_id = entry_id
        elif not visible:
            self._status_filter = "all"
            self._chips["all"].setChecked(True)
            blocked = self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(blocked)
        self.apply_filters(select_id=entry_id)
        self.table.setFocus(Qt.FocusReason.OtherFocusReason)

    # ================================================================== #
    # Context menus and drag & drop
    # ================================================================== #
    def _table_menu(self, pos: QPoint) -> None:
        menu = QMenu(self)
        index = self.table.indexAt(pos)
        m = self.action_map
        if index.isValid() and self.table.current_entry() is not None:
            for key in ("edit", None, "forward", "separate", "reserve", "assign", "release", "move", None,
                        "history", "copy", "reveal", None, "delete"):
                menu.addSeparator() if key is None else menu.addAction(m[key])
        else:
            menu.addAction(m["add"])
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _tree_menu(self, scope: Scope, global_pos: QPoint) -> None:
        menu = QMenu(self)
        m = self.action_map
        if scope.is_location:
            add = menu.addAction(icon("add"), f"Add Number in {scope.name}…")
            add.triggered.connect(lambda: self.add_entry(scope))
            menu.addSeparator()
            if scope.kind == "campus":
                menu.addAction(m["new_building"])
            else:
                menu.addAction(m["new_room"])
            menu.addSeparator()
            menu.addAction(m["rename_location"])
            menu.addAction(m["delete_location"])
        elif scope.kind == Scope.UNPLACED:
            add = menu.addAction(icon("add"), "Add Unplaced Number…")
            add.triggered.connect(lambda: self.add_entry(scope))
        else:
            menu.addAction(m["add"])
            menu.addAction(m["new_campus"])
            menu.addSeparator()
            menu.addAction(m["expand"])
            menu.addAction(m["collapse"])
        menu.exec(global_pos)

    def _on_entries_dropped(self, ids: List[int], scope: Scope) -> None:
        entry = self._fresh(ids[0]) if ids else None
        if entry is None:
            return
        if scope_for_entry(entry) == scope:
            self.statusBar().showMessage(f"{entry.number} is already in {scope.label}.", 5000)
            return
        self._run_action(entry, MoveDialog(self.service, entry, target=scope, parent=self), follow=False)

    # ================================================================== #
    # Entry actions
    # ================================================================== #
    def _forward_suggestions(self) -> List[Tuple[str, str]]:
        suggestions: List[Tuple[str, str]] = []
        for e in sorted(self._entries, key=lambda x: natural_key(x.number)):
            label = (e.user_name or (f"reserved: {e.reserved_for}" if e.reserved_for else "")
                     or e.position or e.department or e.location_path)
            suggestions.append((e.number, label))
        queues = sorted({e.forward_target for e in self._entries
                         if e.is_forwarded and digits_only(e.forward_target) not in self._by_digits},
                        key=natural_key)
        suggestions.extend((target, "used as a forwarding target") for target in queues)
        return suggestions

    def add_entry(self, scope: Optional[Scope] = None) -> None:
        scope = scope if scope is not None else self.tree.current_scope()
        status = {"reserved": Status.RESERVED, "available": Status.AVAILABLE}.get(self._status_filter,
                                                                                  Status.ACTIVE)
        prefill = Entry(status=status)
        if scope.is_location:
            prefill.campus, prefill.building, prefill.room = scope.campus, scope.building, scope.room
        dialog = EntryDialog(self.service, prefill=prefill, suggestions=self._forward_suggestions(), parent=self)
        dialog.exec()
        if not dialog.saved:
            return
        last = dialog.saved[-1]
        self.refresh(select_id=last.id)
        self.reveal_entry(last.id, keep_filters=True)
        if len(dialog.saved) == 1:
            message = f"Added {last.number} to {last.location_path or 'Unplaced numbers'}"
        else:
            message = f"Added {len(dialog.saved)} numbers"
        if dialog.created_nodes:
            message += f" – created {_join(dialog.created_nodes)}"
        self.statusBar().showMessage(message, 12000)

    def edit_entry(self, entry_id: Optional[int] = None) -> None:
        entry = self._fresh(entry_id)
        if entry is None:
            return
        dialog = EntryDialog(self.service, entry=entry, suggestions=self._forward_suggestions(), parent=self)
        dialog.exec()
        if not dialog.saved:
            return
        saved = dialog.saved[-1]
        self._after_change(entry, saved, follow=True)
        message = f"Saved {saved.number}"
        if dialog.created_nodes:
            message += f" – created {_join(dialog.created_nodes)}"
        self.statusBar().showMessage(message, 10000)

    def _after_change(self, before: Entry, after: Entry, *, follow: bool) -> None:
        moved = (before.campus_id, before.building_id, before.room_id) != \
                (after.campus_id, after.building_id, after.room_id)
        self._sticky_id = after.id
        self.refresh(select_id=after.id)
        if moved and follow:
            self.reveal_entry(after.id, keep_filters=True)

    def _run_action(self, entry: Entry, dialog: ActionDialog, *, follow: bool = True) -> None:
        if dialog.exec() != QDialog.DialogCode.Accepted or dialog.result_entry is None:
            return
        if not dialog.changed:
            self.statusBar().showMessage(f"No changes were needed for {entry.number}.", 6000)
            return
        result = dialog.result_entry
        self._after_change(entry, result, follow=follow)
        events = self.service.history(result.id, limit=1)
        message = f"{result.number}: {events[0].summary}" if events else f"Saved {result.number}"
        if dialog.created_nodes:
            message += f" (created {_join(dialog.created_nodes)})"
        self.statusBar().showMessage(message, 12000)

    def _lifecycle(self, factory: Callable[[Entry], ActionDialog]) -> None:
        entry = self._fresh()
        if entry is not None:
            self._run_action(entry, factory(entry))

    def separate_entry(self) -> None:
        entry = self._fresh()
        if entry is None:
            return
        if entry.status is not Status.ACTIVE or not entry.user_name:
            QMessageBox.information(self, "Separate Employee",
                                    f"{entry.number} is {entry.status.label.lower()} – only active numbers with "
                                    "a current user can be separated.")
            return
        self._run_action(entry, SeparateDialog(self.service, entry, self._forward_suggestions(), self))

    def reserve_entry(self) -> None:
        self._lifecycle(lambda e: ReserveDialog(self.service, e, self))

    def assign_entry(self) -> None:
        self._lifecycle(lambda e: AssignDialog(self.service, e, self))

    def release_entry(self) -> None:
        self._lifecycle(lambda e: ReleaseDialog(self.service, e, self))

    def forward_entry(self) -> None:
        self._lifecycle(lambda e: ForwardingDialog(self.service, e, self._forward_suggestions(), self))

    def move_entry(self) -> None:
        self._lifecycle(lambda e: MoveDialog(self.service, e, parent=self))

    def delete_entry(self) -> None:
        entry = self._fresh()
        if entry is None:
            return
        who = ", ".join(p for p in (entry.user_name, entry.location_path) if p)
        box = QMessageBox(QMessageBox.Icon.Warning, "Delete Entry", f"Delete {entry.number}"
                          + (f" ({who})" if who else "") + "?", QMessageBox.StandardButton.NoButton, self)
        box.setInformativeText("This permanently removes the number and its history.\n\nTo keep the record, use "
                               "Separate (former employee), Reserve or Mark Available instead.")
        delete = box.addButton("Delete", QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel)
        box.exec()
        if box.clickedButton() is not delete:
            return
        self.service.delete_entry(entry.id)
        self.refresh()
        self.statusBar().showMessage(f"Deleted {entry.number}.", 8000)

    def show_history(self) -> None:
        entry = self._fresh()
        if entry is not None:
            HistoryDialog(entry, self.service.history(entry.id), self).exec()

    def copy_number(self) -> None:
        entry = self.table.current_entry()
        if entry is not None:
            QApplication.clipboard().setText(entry.number)
            self.statusBar().showMessage(f"Copied {entry.number} to the clipboard.", 4000)

    # ================================================================== #
    # Locations and departments
    # ================================================================== #
    def new_location(self, level: str, scope: Optional[Scope] = None) -> None:
        scope = scope if scope is not None else self.tree.current_scope()
        dialog = NewLocationDialog(self.service, scope, level, self)
        if dialog.exec() != QDialog.DialogCode.Accepted or dialog.result_scope is None:
            return
        self.refresh()
        self._sticky_id = None
        self._select_scope_quietly(dialog.result_scope)
        self.apply_filters()
        if dialog.created_nodes:
            self.statusBar().showMessage(f"Created {_join(dialog.created_nodes)}.", 8000)
        else:
            self.statusBar().showMessage(f"{dialog.result_scope.label} already exists.", 8000)

    def rename_location(self, scope: Optional[Scope] = None) -> None:
        scope = scope if scope is not None else self.tree.current_scope()
        if not scope.is_location:
            return
        label = LOCATION_KIND_LABELS[scope.kind]
        name, ok = QInputDialog.getText(self, f"Rename {label}", f"New name for the {label.lower()} "
                                        f"“{scope.name}”:", QLineEdit.EchoMode.Normal, scope.name)
        if not ok or not name.strip() or name.strip() == scope.name:
            return
        try:
            self.service.rename_location(scope.kind, scope.id, name)
        except PhonebookError as exc:
            QMessageBox.warning(self, f"Rename {label}", str(exc))
            return
        self.refresh()
        self.statusBar().showMessage(f"Renamed {label.lower()} “{scope.name}” to “{name.strip()}”.", 8000)

    def delete_location(self, scope: Optional[Scope] = None) -> None:
        scope = scope if scope is not None else self.tree.current_scope()
        if not scope.is_location:
            return
        label = LOCATION_KIND_LABELS[scope.kind]
        count = self._scope_total(scope)
        if count:
            noun = "number" if count == 1 else "numbers"
            QMessageBox.information(self, f"Delete {label}",
                                    f"“{scope.name}” still holds {count} {noun}. Move them to another location "
                                    "first (drag them onto a location in the tree), or delete them.")
            return
        children = self.tree.child_count(scope)
        extra = f"\n\nIts {children} empty sub-location(s) are deleted too." if children else ""
        answer = QMessageBox.question(self, f"Delete {label}", f"Delete the {label.lower()} “{scope.label}”?"
                                      + extra)
        if answer != QMessageBox.StandardButton.Yes:
            return
        parent = self.tree.parent_scope(scope)
        try:
            self.service.delete_location(scope.kind, scope.id)
        except PhonebookError as exc:
            QMessageBox.warning(self, f"Delete {label}", str(exc))
            return
        self._select_scope_quietly(parent)
        self.refresh()
        self.statusBar().showMessage(f"Deleted {label.lower()} “{scope.name}”.", 8000)

    def manage_departments(self) -> None:
        dialog = DepartmentsDialog(self.service, self)
        dialog.exec()
        if dialog.changed:
            self.refresh()
        if dialog.show_department:
            self._status_filter = "all"
            self._chips["all"].setChecked(True)
            self._select_scope_quietly(Scope())
            name = dialog.show_department.replace('"', "")
            self.search.setText(f'dept:"{name}"')
            self.apply_filters()

    # ================================================================== #
    # Files: databases, CSV, sample data
    # ================================================================== #
    def switch_database(self, path: Path, *, demo: bool = False, seed: bool = False) -> bool:
        path = Path(path).expanduser()
        try:
            conn = connect(path)
            try:
                if seed and PhonebookService(conn).is_empty():
                    load_sample_data(conn)
            except Exception:
                conn.close()
                raise
        except (DatabaseError, PhonebookError, sqlite3.Error, OSError) as exc:
            QMessageBox.critical(self, "Open Database", f"Could not open {path}:\n\n{exc}")
            return False
        if not self.demo:
            self.settings.setValue("lastDatabase", str(self.db_path))
        self.close_database()
        self.service = PhonebookService(conn)
        self.db_path = path
        self.demo = demo
        if not demo:
            self.settings.setValue("lastDatabase", str(path))
        self._sticky_id = None
        self._status_filter = "all"
        self._chips["all"].setChecked(True)
        blocked = self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(blocked)
        self._select_scope_quietly(Scope())
        self.table.set_entries([])
        self.refresh()
        self._update_title()
        self.statusBar().showMessage(f"Opened {path}", 8000)
        return True

    def _dialog_dir(self) -> str:
        return str(self.settings.value("lastFolder", str(Path.home()), type=str))

    def _remember_dir(self, path: str) -> None:
        self.settings.setValue("lastFolder", str(Path(path).parent))

    def open_database(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open Phonebook Database", str(self.db_path.parent),
                                              "Phonebook databases (*.db *.sqlite *.sqlite3);;All files (*)")
        if path:
            self.switch_database(Path(path))

    def new_database(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "New Phonebook Database",
                                              str(self.db_path.parent / "new-phonebook.db"),
                                              "Phonebook databases (*.db)", "",
                                              QFileDialog.Option.DontConfirmOverwrite)
        if not path:
            return
        target = Path(path)
        if not target.suffix:
            target = target.with_suffix(".db")
        if target.exists():
            answer = QMessageBox.question(self, "New Database", f"{target.name} already exists. Open it instead?")
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.switch_database(target)

    def show_database_folder(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.db_path.parent)))

    def backup_database(self) -> None:
        stamp = datetime.now().strftime("%Y%m%d-%H%M")
        default = self.db_path.with_name(f"{self.db_path.stem}-backup-{stamp}.db")
        path, _ = QFileDialog.getSaveFileName(self, "Back Up Database", str(default), "Phonebook databases (*.db)")
        if not path:
            return
        target = Path(path)
        if target.expanduser().resolve() == self.db_path.resolve():
            QMessageBox.warning(self, "Back Up Database", "Choose a different file than the open database.")
            return
        try:
            backup(self.service.conn, target)
        except (sqlite3.Error, OSError) as exc:
            QMessageBox.critical(self, "Back Up Database", f"The backup failed:\n\n{exc}")
            return
        self.statusBar().showMessage(f"Backed up the database to {target}", 10000)

    def import_csv(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import CSV", self._dialog_dir(),
                                              "CSV files (*.csv *.txt);;All files (*)")
        if not path:
            return
        self._remember_dir(path)
        try:
            plan = plan_import(self.service, path)
        except (PhonebookError, OSError, UnicodeDecodeError, ValueError, csv.Error) as exc:
            QMessageBox.warning(self, "Import CSV", f"Could not read {Path(path).name}:\n\n{exc}")
            return
        details = [f"Line {line}: {message}" for line, message in plan.errors]
        if plan.ignored_columns:
            details.append("Ignored columns: " + ", ".join(plan.ignored_columns))
        box = QMessageBox(self)
        box.setWindowTitle("Import CSV")
        if not plan.rows:
            box.setIcon(QMessageBox.Icon.Warning)
            box.setText(f"No rows of {Path(path).name} can be imported.")
            box.setInformativeText(f"{len(plan.errors)} row(s) have problems." if plan.errors else
                                   "The file has no data rows.")
            if details:
                box.setDetailedText("\n".join(details))
            box.exec()
            return
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(f"Import {Path(path).name}?")
        info = f"{plan.new_count} new number(s), {plan.update_count} update(s) to existing numbers."
        if plan.errors:
            info += f"\n{len(plan.errors)} row(s) have problems and will be skipped (see details)."
        info += "\n\nLocations and departments that don't exist yet are created automatically."
        box.setInformativeText(info)
        if details:
            box.setDetailedText("\n".join(details))
        do_import = box.addButton("Import", QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        if box.clickedButton() is not do_import:
            return
        try:
            result = apply_import(self.service, plan)
        except PhonebookError as exc:
            QMessageBox.warning(self, "Import CSV", f"Nothing was imported:\n\n{exc}")
            return
        self.refresh()
        self.statusBar().showMessage(f"Imported {Path(path).name}: {result.created} added, {result.updated} "
                                     f"updated, {result.unchanged} unchanged.", 12000)

    def export_entries(self, *, current_view: bool) -> None:
        entries = self.table.entry_model.entries() if current_view else self.service.list_entries()
        if not entries:
            QMessageBox.information(self, "Export to CSV", "There are no numbers to export.")
            return
        stamp = datetime.now().strftime("%Y-%m-%d")
        name = f"phonebook-{'view' if current_view else 'all'}-{stamp}.csv"
        path, _ = QFileDialog.getSaveFileName(self, "Export to CSV", str(Path(self._dialog_dir()) / name),
                                              "CSV files (*.csv)")
        if not path:
            return
        target = Path(path)
        if not target.suffix:
            target = target.with_suffix(".csv")
        self._remember_dir(str(target))
        try:
            count = export_csv(entries, target)
        except OSError as exc:
            QMessageBox.critical(self, "Export to CSV", f"Could not write {target}:\n\n{exc}")
            return
        self.statusBar().showMessage(f"Exported {count} numbers to {target}", 10000)

    def load_sample(self) -> None:
        if not self.service.is_empty():
            QMessageBox.information(self, "Load Sample Data", "Sample data can only be loaded into an empty "
                                    "database. Use File › Open Demo Phonebook to explore it separately.")
            return
        answer = QMessageBox.question(self, "Load Sample Data", "Fill this empty database with the sample "
                                      "organization (three campuses, 46 numbers)?")
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            count = load_sample_data(self.service.conn)
        except PhonebookError as exc:
            QMessageBox.warning(self, "Load Sample Data", str(exc))
            return
        self.refresh()
        self.statusBar().showMessage(f"Loaded {count} sample numbers.", 8000)

    def open_demo(self) -> None:
        self.switch_database(demo_db_path(), demo=True, seed=True)

    def _real_db_path(self) -> Path:
        last = self.settings.value("lastDatabase", "", type=str)
        if last and Path(last).exists() and Path(last) != demo_db_path():
            return Path(last)
        return default_db_path()

    def leave_demo(self) -> None:
        self.switch_database(self._real_db_path())

    def reset_demo(self) -> None:
        answer = QMessageBox.question(self, "Reset Demo Data", "Discard all changes made to the demo phonebook "
                                      "and reload the sample data?")
        if answer != QMessageBox.StandardButton.Yes:
            return
        path = demo_db_path()
        self.close_database()
        try:
            delete_database_files(path)
        except OSError as exc:
            QMessageBox.warning(self, "Reset Demo Data", f"Could not delete the demo database:\n\n{exc}")
        if not self.switch_database(path, demo=True, seed=True):
            self.switch_database(self._real_db_path())

    # ================================================================== #
    # Help
    # ================================================================== #
    def _html_dialog(self, title: str, body: str, size: QSize) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.resize(size)
        browser = QTextBrowser()
        browser.setOpenExternalLinks(True)
        browser.setHtml(body)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout = QVBoxLayout(dialog)
        layout.addWidget(browser, 1)
        layout.addWidget(buttons)
        dialog.exec()

    def show_guide(self) -> None:
        self._html_dialog("Quick Guide", _guide_html(), QSize(760, 720))

    def show_search_tips(self) -> None:
        self._html_dialog("Search Tips", "<h3>Live search</h3>" + SEARCH_TIPS_HTML, QSize(640, 520))

    def show_about(self) -> None:
        QMessageBox.about(
            self, f"About {APP_NAME}",
            f"<h3>{APP_NAME} {__version__}</h3>"
            "<p>Desktop phonebook for phone numbers organized by campus, building and room/office, with "
            "live search, number lifecycle (active, separated, reserved, available) and call forwarding.</p>"
            f"<p>Database: <code>{html.escape(str(self.db_path))}</code></p>"
            f"<p style='color:gray;'>Qt {qVersion()} · PySide6 {PYSIDE_VERSION} · SQLite {sqlite3.sqlite_version}</p>",
        )


class _EmptyState(QWidget):
    """Shown instead of the table when there is nothing to list."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.icon = QLabel()
        self.icon.setPixmap(icon("phone", theme.muted_color().name()).pixmap(48, 48))
        self.icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title = QLabel()
        font = self.title.font()
        font.setPointSizeF(max(font.pointSizeF(), 9) * 1.25)
        font.setBold(True)
        self.title.setFont(font)
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title.setWordWrap(True)
        self.text = muted_label()
        self.text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._buttons = QHBoxLayout()
        self._buttons.setSpacing(8)
        layout = QVBoxLayout(self)
        layout.addStretch(1)
        layout.addWidget(self.icon)
        layout.addWidget(self.title)
        layout.addWidget(self.text, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addSpacing(8)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addLayout(self._buttons)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addStretch(2)
        self.button_texts: List[str] = []

    TEXT_WIDTH = 520

    def _fit_text(self) -> None:
        # A word-wrapped label placed with an alignment gets the height of its unwrapped
        # text, so wrapped lines would be clipped: give it an explicit width and height.
        margins = self.layout().contentsMargins()
        width = max(160, min(self.TEXT_WIDTH, self.width() - margins.left() - margins.right() - 32))
        self.text.setFixedWidth(width)
        self.text.setFixedHeight(self.text.heightForWidth(width) if self.text.text() else 0)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self._fit_text()

    def show_state(self, title: str, text: str, buttons: Sequence[Tuple[str, Callable[[], object]]]) -> None:
        self.title.setText(title)
        self.text.setText(text)
        self._fit_text()
        while self._buttons.count():
            item = self._buttons.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self.button_texts = []
        for index, (label, callback) in enumerate(buttons):
            button = QPushButton(label)
            button.setDefault(index == 0)
            button.clicked.connect(lambda _checked=False, cb=callback: cb())
            self._buttons.addWidget(button)
            self.button_texts.append(label)


def _join(items: Sequence[str]) -> str:
    items = list(items)
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]
