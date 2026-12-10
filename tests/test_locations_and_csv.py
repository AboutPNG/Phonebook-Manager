import pytest

from phonebook import database
from phonebook.csv_io import COLUMNS, apply_import, export_csv, plan_import
from phonebook.models import Entry, PhonebookError, Status, ValidationError
from phonebook.seed import load_sample_data
from phonebook.service import PhonebookService


class TestLocations:
    def test_ensure_location_creates_only_missing_levels(self, service):
        scope = service.ensure_location("North", "Hall", "101")
        assert (scope.kind, scope.label) == ("room", "North › Hall › 101")
        again = service.ensure_location("north", "HALL", "102")
        assert service.last_created == ["room/office “102”"]
        assert again.label == "North › Hall › 102"

    def test_rename_and_conflicts(self, service):
        service.ensure_location("North", "Hall A")
        hall_b = service.ensure_location("North", "Hall B")
        with pytest.raises(ValidationError, match="already"):
            service.rename_location("building", hall_b.id, "hall a")
        service.rename_location("building", hall_b.id, "Hall C")
        names = [b.name for b in service.location_tree()[0].buildings]
        assert names == ["Hall A", "Hall C"]

    def test_delete_only_when_empty(self, service):
        room = service.ensure_location("North", "Hall", "101")
        entry = service.add_entry(Entry(number="1", user_name="A", campus="North", building="Hall", room="101"))
        with pytest.raises(PhonebookError, match="still holds 1 number"):
            service.delete_location("campus", room_campus_id(service))
        service.delete_entry(entry.id)
        service.delete_location("campus", room_campus_id(service))  # cascades to empty building/room
        assert service.location_tree() == []
        assert room.kind == "room"

    def test_department_merge_and_delete(self, service):
        service.add_entry(Entry(number="1", user_name="A", department="I.T."))
        service.add_entry(Entry(number="2", user_name="B", department="Information Technology"))
        usage = {name: (dept_id, uses) for dept_id, name, uses in service.department_usage()}
        service.rename_department(usage["I.T."][0], "information technology")  # merges
        assert service.department_usage()[0][1:] == ("Information Technology", 2)
        with pytest.raises(PhonebookError):
            service.delete_department(service.department_usage()[0][0])


def room_campus_id(service):
    return service.location_tree()[0].id


class TestCsv:
    def test_round_trip_into_new_database(self, seeded, tmp_path):
        path = tmp_path / "export.csv"
        assert export_csv(seeded.list_entries(), path) == 46

        target = PhonebookService(database.connect(":memory:"))
        plan = plan_import(target, path)
        assert plan.errors == [] and plan.new_count == 46
        result = apply_import(target, plan)
        assert result.created == 46

        def snapshot(svc):
            return sorted((e.number, e.status, e.user_name, e.location_path, e.department, e.forward_target,
                           e.reserved_for, e.separated_on) for e in svc.list_entries())
        assert snapshot(target) == snapshot(seeded)

    def test_import_updates_existing_numbers_with_given_columns_only(self, seeded, tmp_path):
        path = tmp_path / "update.csv"
        path.write_text("Extension;Job Title\n2210;Dean of Science\n", encoding="utf-8")  # aliases + ';'
        plan = plan_import(seeded, path)
        assert (plan.new_count, plan.update_count, plan.errors) == (0, 1, [])
        result = apply_import(seeded, plan)
        assert (result.updated, result.created) == (1, 0)
        grace = seeded.find_by_number("2210")
        assert grace.position == "Dean of Science" and grace.user_name == "Grace Kim"
        assert seeded.history(grace.id)[0].action == "imported"

    def test_import_reports_bad_rows_and_infers_status(self, service, tmp_path):
        path = tmp_path / "new.csv"
        path.write_text(
            "Number,User,Status,Campus,Building,Room / Office\n"
            "100,Ann,,North,Hall,1\n"        # status inferred: Active
            "101,,,North,Hall,2\n"           # status inferred: Available
            "102,Bob,Retired,North,Hall,3\n"  # unknown status
            "103,,Active,,,\n"               # active without user
            "100,Dup,,,,\n",                 # duplicate number within the file
            encoding="utf-8",
        )
        plan = plan_import(service, path)
        assert [row.entry.status for row in plan.rows] == [Status.ACTIVE, Status.AVAILABLE]
        assert [line for line, _ in plan.errors] == [4, 5, 6]
        apply_import(service, plan)
        assert len(service.list_entries()) == 2

    def test_import_needs_a_number_column(self, service, tmp_path):
        path = tmp_path / "bad.csv"
        path.write_text("Name,Room\nAnn,1\n", encoding="utf-8")
        with pytest.raises(PhonebookError, match="Number"):
            plan_import(service, path)

    def test_export_header(self, seeded, tmp_path):
        path = tmp_path / "x.csv"
        export_csv(seeded.list_entries(), path)
        header = path.read_text(encoding="utf-8-sig").splitlines()[0].split(",")
        assert header[: len(COLUMNS)] == [title for title, _ in COLUMNS]


def test_seed_only_loads_into_empty_database(seeded):
    with pytest.raises(PhonebookError, match="empty"):
        load_sample_data(seeded.conn)
    assert seeded.status_counts() == {
        "active": 35, "separated": 4, "reserved": 5, "available": 2, "forwarded": 8,
    }
