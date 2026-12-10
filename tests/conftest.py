import os
import sys
from pathlib import Path

import pytest

# Make the package importable when running `pytest` from the project root
# without installing it, and let Qt run without a display.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from phonebook import database  # noqa: E402
from phonebook.seed import load_sample_data  # noqa: E402
from phonebook.service import PhonebookService  # noqa: E402


@pytest.fixture
def conn():
    connection = database.connect(":memory:")
    yield connection
    connection.close()


@pytest.fixture
def service(conn):
    return PhonebookService(conn, actor="tester")


@pytest.fixture
def seeded(conn):
    load_sample_data(conn)
    return PhonebookService(conn, actor="tester")
