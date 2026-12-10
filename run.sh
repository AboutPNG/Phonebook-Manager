#!/bin/sh
# Start Phonebook Manager (Linux/macOS). Runs ./install.sh first if it is not installed yet.
# Options are passed on to the app, for example:
#   ./run.sh --demo                      the demo phonebook with sample data
#   ./run.sh --db ~/work/phonebook.db    a specific database file
cd "$(dirname "$0")" || exit 1

venv_dir() {
    if [ -f .phonebook-venv ]; then cat .phonebook-venv; else echo .venv; fi
}

VENV=$(venv_dir)
if [ ! -x "$VENV/bin/python" ]; then
    echo "Phonebook Manager is not installed yet - running the installer first."
    ./install.sh || exit 1
    VENV=$(venv_dir)
fi
exec "$VENV/bin/python" -m phonebook "$@"
