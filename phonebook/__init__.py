"""Phonebook Manager - a desktop phonebook for campus / building / room phone numbers.

Layers (each only uses the ones above it):

* :mod:`phonebook.models`     - dataclasses, enums and validation errors (no I/O)
* :mod:`phonebook.database`   - SQLite connection, schema and migrations
* :mod:`phonebook.repository` - all SQL queries
* :mod:`phonebook.service`    - business rules: validation, auto-placement, number lifecycle, history
* :mod:`phonebook.search`     - live-search query parsing and matching
* :mod:`phonebook.csv_io`     - CSV import/export
* :mod:`phonebook.seed`       - sample data
* :mod:`phonebook.ui`         - the Qt (PySide6) desktop interface
"""

__version__ = "1.0.0"
APP_NAME = "Phonebook Manager"
