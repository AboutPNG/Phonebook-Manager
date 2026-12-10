"""GUI tests: run the real widgets offscreen (no display needed).

Modal dialogs are driven by replacing their ``exec`` with a function that
fills in the fields and presses OK, so every test exercises the same code
paths as a user clicking through the dialogs.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

import pytest

pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import QSettings, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QWidget  # noqa: E402

from phonebook import database  # noqa: E402
from phonebook.models import Entry, Scope, Status  # noqa: E402
from phonebook.seed import load_sample_data  # noqa: E402
from phonebook.service import PhonebookService  # noqa: E402
from phonebook.ui import action_dialogs, entry_dialog  # noqa: E402
from phonebook.ui import main_window as main_window_module  # noqa: E402
from phonebook.ui.location_tree import scope_for_entry  # noqa: E402
from phonebook.ui.main_window import MainWindow  # noqa: E402


@pytest.fixture(scope="session")
def qapp(tmp_path_factory):
    # Keep the tests away from the real user settings.
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                      str(tmp_path_factory.mktemp("qsettings")))
    app = QApplication.instance() or QApplication(["phonebook-tests"])
    yield app


@pytest.fixture
def make_window(qapp, tmp_path):
    windows = []

    def make(seed: bool = True, demo: bool = False) -> MainWindow:
        path = tmp_path / f"phonebook-{len(windows)}.db"
        conn = database.connect(path)
        if seed:
            load_sample_data(conn)
        settings = QSettings(str(tmp_path / f"settings-{len(windows)}.ini"), QSettings.Format.IniFormat)
        window = MainWindow(PhonebookService(conn, actor="tester"), path, demo=demo, settings=settings)
        window.resize(1400, 850)
        window.show()
        qapp.processEvents()
        windows.append(window)
        return window

    yield make
    for window in windows:
        window.close()
        window.close_database()


@pytest.fixture
def window(make_window) -> MainWindow:
    return make_window()


def drive(monkeypatch, dialog_class, fill: Callable[[QDialog], None]) -> list:
    """Replace ``dialog_class.exec``: fill the dialog, press OK, record the dialog."""
    seen = []

    def fake_exec(self):
        seen.append(self)
        fill(self)
        self.accept()
        return self.result()

    monkeypatch.setattr(dialog_class, "exec", fake_exec)
    return seen


def numbers(window: MainWindow):
    return [e.number for e in window.table.entry_model.entries()]


def select(window: MainWindow, number: str) -> Entry:
    entry = window.service.find_by_number(number)
    window.reveal_entry(entry.id)
    assert window.table.current_entry().number == entry.number
    return entry


# --------------------------------------------------------------------------- #
# Browsing and search
# --------------------------------------------------------------------------- #


def test_window_shows_sample_data(window):
    assert window.table.entry_model.rowCount() == 46
    assert window._chips["all"].text().split() == ["All", "46"]
    assert window._chips["separated"].text().split() == ["Separated", "4"]
    assert window._chips["forwarded"].text().split() == ["Forwarded", "8"]
    assert window.banner.isHidden()
    assert "46 numbers" in window.db_label.text()


def test_clicking_a_row_shows_that_entry(window, qapp):
    table = window.table

    def click(row):
        rect = table.visualRect(table.entry_model.index(row, 0))
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         rect.center())
        return table.entry_model.entry_at(row).number

    for row in (0, 3, 1):
        number = click(row)
        assert window.current_entry().number == number
        assert window.detail.number.text() == number
    QTest.keyClick(table, Qt.Key.Key_Down)
    assert window.detail.number.text() == table.entry_model.entry_at(2).number


@pytest.mark.parametrize("dialog_name, number", [
    ("SeparateDialog", "2210"), ("ReserveDialog", "3199"), ("AssignDialog", "3302"),
    ("ForwardingDialog", "2211"), ("MoveDialog", "2210"), ("ReleaseDialog", "3012"),
])
def test_action_dialogs_never_squeeze_rows_together(window, qapp, dialog_name, number):
    """Short or high-DPI screens start windows small; wrapped text must still fit."""
    dialog_class = getattr(action_dialogs, dialog_name)
    dialog = dialog_class(window.service, window.service.find_by_number(number), parent=window)
    dialog.show()

    def assert_fits():
        dialog.resize(dialog.width(), 50)         # as small as the window system allows
        qapp.processEvents()
        assert dialog.height() >= dialog.layout().totalHeightForWidth(dialog.width())
        children = [w for w in dialog.findChildren(QWidget) if w.parent() is dialog and w.isVisible()]
        for i, first in enumerate(children):
            for second in children[i + 1:]:
                assert not first.geometry().intersects(second.geometry()), (first, second)

    assert_fits()
    dialog.message.show_error("This error message is long enough to wrap onto a second line. " * 3)
    assert_fits()
    dialog.hide()


def test_live_search_updates_while_typing(window, qapp):
    QTest.keyClicks(window.search, "kim")
    QTest.qWait(300)  # debounce timer fires on its own - no Search button
    assert numbers(window) == ["2210"]
    assert window.table.current_entry().number == "2210"  # a single match is selected
    assert window.detail.number.text() == "2210"
    QTest.keyClick(window.search, Qt.Key.Key_Escape)
    assert window.search.text() == "" and window.table.entry_model.rowCount() == 46


def test_search_covers_tickets_forwarding_and_previous_users(window):
    for query, expected in [
        ("HR-OFF-2291", ["2212"]),              # separation ticket
        ("was:okafor", ["2212"]),
        ("2012200", ["2212", "(555) 201-2200"]),  # forwarded to / the number itself
        ("status:reserved science", ["2215"]),
    ]:
        window.search.setText(query)
        window.apply_filters()
        assert sorted(numbers(window)) == sorted(expected), query


def test_tree_scopes_list_and_chips(window, qapp):
    campus = next(c for c in window.service.location_tree() if c.name == "North Campus")
    window.tree.select_scope(Scope("campus", campus.id, campus.name))
    qapp.processEvents()
    assert window.table.entry_model.rowCount() == 18
    assert all(e.campus == "North Campus" for e in window.table.entry_model.entries())
    assert window._chips["all"].text().split() == ["All", "18"]
    assert "North Campus" in window.scope_label.text()

    window.search.setText("Kowalski")  # Julia Kowalski works on South Campus
    window.apply_filters()
    assert window.list_stack.currentWidget() is window.empty
    assert any(text.startswith("Show 1 match in all locations") for text in window.empty.button_texts)
    window.search_all_locations()
    assert window.tree.current_scope().kind == Scope.ALL
    assert numbers(window) != []


def test_status_chip_filters(window):
    window.set_status_filter("reserved")
    assert sorted(numbers(window)) == sorted(["2215", "3120", "3121", "4412", "(555) 203-4500"])
    window.set_status_filter("forwarded")
    assert all(e.is_forwarded for e in window.table.entry_model.entries())
    window.clear_filters()
    assert window.table.entry_model.rowCount() == 46


def test_reveal_clears_filters_that_hide_the_entry(window):
    target = window.service.find_by_number("3302")
    window.search.setText("kim")
    window.apply_filters()
    window.reveal_entry(target.id)
    assert window.search.text() == ""
    assert window.table.current_entry().id == target.id
    assert window.tree.current_scope() == scope_for_entry(target)


# --------------------------------------------------------------------------- #
# Adding and editing
# --------------------------------------------------------------------------- #


def test_add_entry_creates_location_and_selects_it(window, monkeypatch):
    def fill(dialog):
        dialog.number.setText("2299")
        dialog.user_name.setText("Nora Quinn")
        dialog.position.setText("Research Assistant")
        dialog.department.setText("science faculty")  # matched case-insensitively
        dialog.location.set_location("north campus", "Science Hall", "Room 299")

    drive(monkeypatch, entry_dialog.EntryDialog, fill)
    window.add_entry()
    entry = window.service.find_by_number("2299")
    assert entry.location_path == "North Campus › Science Hall › Room 299"
    assert entry.department == "Science Faculty"
    assert window.tree.current_scope() == scope_for_entry(entry)
    assert window.tree.current_scope().room == "Room 299"
    assert window.table.current_entry().id == entry.id
    assert "created room/office “Room 299”" in window.statusBar().currentMessage()


def test_add_entry_prefills_selected_location(window, monkeypatch):
    building = next(b for c in window.service.location_tree() for b in c.buildings if b.name == "Library")
    window.tree.select_scope(Scope("building", building.id, "North Campus", "Library"))
    seen = drive(monkeypatch, entry_dialog.EntryDialog,
                 lambda d: (d.number.setText("2500"), d.set_status(Status.AVAILABLE)))
    window.add_entry()
    assert seen[0].location.location() == ("North Campus", "Library", "")
    assert window.service.find_by_number("2500").status is Status.AVAILABLE


def test_entry_dialog_reports_validation_errors_inline(window, qapp):
    dialog = entry_dialog.EntryDialog(window.service, prefill=Entry(campus="North Campus"))
    dialog.number.setText("2210")  # already in use
    dialog.user_name.setText("Someone")
    assert dialog.save() is None
    assert "already in the phonebook" in dialog.message.text()
    dialog.number.setText("2298")
    dialog.location.set_location("", "", "Room 1")
    assert dialog.save() is None
    assert "building" in dialog.message.text().lower()


def test_edit_entry_keeps_entry_visible_after_status_change(window, monkeypatch):
    window.set_status_filter("active")
    select(window, "2211")
    drive(monkeypatch, entry_dialog.EntryDialog, lambda d: d.set_status(Status.SEPARATED))
    window.edit_entry()
    entry = window.service.find_by_number("2211")
    assert entry.status is Status.SEPARATED and entry.user_name == "Hiroshi Tanaka"
    assert window.table.current_entry().id == entry.id  # sticky although the filter says "active"


# --------------------------------------------------------------------------- #
# Lifecycle dialogs
# --------------------------------------------------------------------------- #


def test_separate_keeps_everything_and_forwards(window, monkeypatch):
    before = select(window, "2210")

    def fill(dialog):
        dialog.ticket.setText("HR-1234")
        dialog.reason.setPlainText("Retired")
        dialog.forwarding.setChecked(True)
        dialog.forwarding.target.setText("(555) 201-2200")

    drive(monkeypatch, action_dialogs.SeparateDialog, fill)
    window.separate_entry()
    after = window.service.find_by_number("2210")
    assert after.status is Status.SEPARATED
    assert after.separation_ticket == "HR-1234"
    for name in ("number", "user_name", "position", "department", "campus", "building", "room", "ticket_number"):
        assert getattr(after, name) == getattr(before, name), name
    assert after.is_forwarded and after.forward_target == "(555) 201-2200"
    assert "Separated Grace Kim" in window.statusBar().currentMessage()
    assert not window.action_map["separate"].isEnabled()  # already separated


def test_reserve_assign_release_and_forwarding(window, monkeypatch):
    select(window, "2213")
    drive(monkeypatch, action_dialogs.ReserveDialog,
          lambda d: (d.reserved_for.setText("Upcoming hire: Lab Tech"), d.ticket.setText("REQ-9")))
    window.reserve_entry()
    entry = window.service.find_by_number("2213")
    assert entry.status is Status.RESERVED and entry.user_name == "" and entry.ticket_number == "REQ-9"
    assert "Ella Martin" in entry.past_users

    drive(monkeypatch, action_dialogs.AssignDialog, lambda d: d.user_name.setText("Omar Haddad"))
    window.assign_entry()
    entry = window.service.find_by_number("2213")
    assert entry.status is Status.ACTIVE and entry.user_name == "Omar Haddad"

    def forward(d):
        d.editor.target.setText("Science Faculty queue")
        d.editor.type_combo.setCurrentIndex(d.editor.type_combo.findData("queue"))

    drive(monkeypatch, action_dialogs.ForwardingDialog, forward)
    window.forward_entry()
    entry = window.service.find_by_number("2213")
    assert entry.is_forwarded and entry.forward_type.value == "queue"

    drive(monkeypatch, action_dialogs.ReleaseDialog, lambda d: None)
    window.release_entry()
    entry = window.service.find_by_number("2213")
    assert entry.status is Status.AVAILABLE and entry.user_name == "" and not entry.is_forwarded
    assert entry.room == "Room 212"  # location kept


def test_move_dialog_and_drag_drop(window, monkeypatch, qapp):
    entry = select(window, "2213")
    drive(monkeypatch, action_dialogs.MoveDialog,
          lambda d: (d.location.set_location("South Campus", "Operations Center", "Room 101"),
                     d.ticket.setText("MOV-1")))
    window.move_entry()
    moved = window.service.find_by_number("2213")
    assert moved.location_path == "South Campus › Operations Center › Room 101"
    assert window.tree.current_scope() == scope_for_entry(moved)  # the view follows the move

    # Drag & drop onto a tree node opens the move dialog pre-filled with that node.
    library = next(b for c in window.service.location_tree() for b in c.buildings if b.name == "Library")
    target = Scope("building", library.id, "North Campus", "Library")
    seen = drive(monkeypatch, action_dialogs.MoveDialog, lambda d: None)
    window.tree.entriesDropped.emit([entry.id], target)
    assert seen[0].location.location() == ("North Campus", "Library", "")
    assert window.service.find_by_number("2213").building == "Library"


def test_delete_entry_asks_first(window, monkeypatch):
    select(window, "2230")
    monkeypatch.setattr(QMessageBox, "exec", lambda self: None)  # closed without choosing Delete
    window.delete_entry()
    assert window.service.find_by_number("2230") is not None

    def choose_delete(box):
        delete = next(b for b in box.buttons() if b.text() == "Delete")
        box.clickedButton = lambda: delete

    monkeypatch.setattr(QMessageBox, "exec", lambda self: choose_delete(self))
    window.delete_entry()
    assert window.service.find_by_number("2230") is None


# --------------------------------------------------------------------------- #
# Locations, departments, files
# --------------------------------------------------------------------------- #


def test_new_rename_and_delete_location(window, monkeypatch):
    north = next(c for c in window.service.location_tree() if c.name == "North Campus")
    window.tree.select_scope(Scope("campus", north.id, north.name))
    drive(monkeypatch, action_dialogs.NewLocationDialog, lambda d: d.picker.building.setText("Gym"))
    window.new_location("building")
    scope = window.tree.current_scope()
    assert scope.kind == "building" and scope.label == "North Campus › Gym"
    assert window.list_stack.currentWidget() is window.empty
    assert "Add Number Here" in window.empty.button_texts

    monkeypatch.setattr(main_window_module.QInputDialog, "getText", lambda *a, **k: ("Gymnasium", True))
    window.rename_location()
    assert window.tree.current_scope().label == "North Campus › Gymnasium"

    monkeypatch.setattr(main_window_module.QMessageBox, "question",
                        lambda *a, **k: QMessageBox.StandardButton.Yes)
    window.delete_location()
    assert window.tree.current_scope() == Scope("campus", north.id)
    assert all(b.name != "Gymnasium" for c in window.service.location_tree() for b in c.buildings)


def test_departments_dialog_merges(window, qapp, monkeypatch):
    dialog = action_dialogs.DepartmentsDialog(window.service)
    names = [dialog.table.item(r, 0).text() for r in range(dialog.table.rowCount())]
    assert "Science Faculty" in names
    row = names.index("Library Services") if "Library Services" in names else 0
    dialog.table.selectRow(row)
    monkeypatch.setattr(action_dialogs.QInputDialog, "getText", lambda *a, **k: ("science faculty", True))
    monkeypatch.setattr(action_dialogs.QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    dialog._rename()
    assert dialog.changed
    remaining = [dialog.table.item(r, 0).text() for r in range(dialog.table.rowCount())]
    assert len(remaining) == len(names) - 1


def test_empty_database_shows_getting_started(make_window):
    window = make_window(seed=False)
    assert window.list_stack.currentWidget() is window.empty
    assert window.empty.title.text() == "Your phonebook is empty"
    assert window.empty.button_texts == ["Add First Number", "Import CSV…", "Open Demo Phonebook"]
    assert window.action_map["load_sample"].isEnabled()


def test_switch_database_and_demo(make_window, tmp_path, monkeypatch):
    window = make_window(seed=False)
    demo_path = tmp_path / "demo.db"
    monkeypatch.setattr(main_window_module, "demo_db_path", lambda: demo_path)
    window.open_demo()
    assert window.demo and window.banner.isVisible()
    assert window.table.entry_model.rowCount() == 46
    assert "(demo data)" in window.windowTitle()

    monkeypatch.setattr(main_window_module.QMessageBox, "question",
                        lambda *a, **k: QMessageBox.StandardButton.Yes)
    window.service.delete_entry(window.service.find_by_number("2210").id)
    window.reset_demo()
    assert window.service.find_by_number("2210") is not None

    other = tmp_path / "other.db"
    assert window.switch_database(other)
    assert not window.demo and window.db_path == other and window.table.entry_model.rowCount() == 0
    assert window.settings.value("lastDatabase") == str(other)


def test_export_and_import_round_trip(window, tmp_path, monkeypatch):
    target = tmp_path / "out.csv"
    monkeypatch.setattr(main_window_module.QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), ""))
    window.export_entries(current_view=False)
    assert target.read_text(encoding="utf-8-sig").count("\n") == 47

    text = target.read_text(encoding="utf-8-sig").replace("Grace Kim", "Grace Kim-Lee")
    target.write_text(text, encoding="utf-8-sig")
    monkeypatch.setattr(main_window_module.QFileDialog, "getOpenFileName", lambda *a, **k: (str(target), ""))

    def press_import(box):
        button = next(b for b in box.buttons() if b.text() == "Import")
        box.clickedButton = lambda: button

    monkeypatch.setattr(main_window_module.QMessageBox, "exec", lambda self: press_import(self))
    window.import_csv()
    assert window.service.find_by_number("2210").user_name == "Grace Kim-Lee"
    assert "1 updated" in window.statusBar().currentMessage()


def test_settings_are_saved(window):
    window.save_settings()
    assert window.settings.value("lastDatabase") == str(window.db_path)
    assert window.settings.value("table/columns", type=int) > 0


def test_app_resolves_database(tmp_path, monkeypatch, qapp):
    from phonebook import app as app_module

    settings = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    parser = app_module.build_parser()
    monkeypatch.delenv("PHONEBOOK_DB", raising=False)
    args, extra = parser.parse_known_args(["--db", str(tmp_path / "x.db"), "-style", "Fusion"])
    assert app_module.resolve_database(args, settings) == (tmp_path / "x.db", False)
    assert extra == ["-style", "Fusion"]
    args, _ = parser.parse_known_args(["--demo"])
    assert app_module.resolve_database(args, settings)[1] is True
    last = tmp_path / "last.db"
    last.touch()
    settings.setValue("lastDatabase", str(last))
    args, _ = parser.parse_known_args([])
    assert app_module.resolve_database(args, settings) == (last, False)

    demo = tmp_path / "demo.db"
    conn = app_module.open_database(demo, demo=True)
    assert PhonebookService(conn).is_empty() is False
    conn.close()
