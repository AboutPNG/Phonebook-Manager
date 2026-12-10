#!/bin/sh
# Phonebook Manager - dependency checker and installer for Linux (also works on macOS).
#
#   ./install.sh               check everything and install what is missing
#   ./install.sh --check       only report what is missing (changes nothing)
#   ./install.sh --shortcut    also add Phonebook Manager to the applications menu
#   ./install.sh --yes         do not ask before installing
#   ./install.sh --help        all options
#
# This script makes sure a Python 3.9 or newer exists (offering to install it with
# apt, dnf, zypper, pacman or Homebrew) and then runs tools/install_deps.py, which
# does the actual checking and installing.

set -u
cd "$(dirname "$0")" || exit 1

CHECK_ONLY=0
ASSUME_YES=0
for arg in "$@"; do
    case "$arg" in
        --check) CHECK_ONLY=1 ;;
        -y|--yes) ASSUME_YES=1 ;;
    esac
done

python_ok() {
    "$1" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1
}

find_python() {
    for candidate in ${PYTHON:-} python3 python3.13 python3.12 python3.11 python3.10 python3.9 \
                     python3.14 python3.15 python; do
        if command -v "$candidate" >/dev/null 2>&1 && python_ok "$candidate"; then
            command -v "$candidate"
            return 0
        fi
    done
    return 1
}

confirm() {
    if [ "$ASSUME_YES" = 1 ]; then
        return 0
    fi
    if [ ! -t 0 ]; then
        return 1
    fi
    printf '%s [Y/n] ' "$1"
    read -r answer
    case "$answer" in
        [nN]*) return 1 ;;
        *) return 0 ;;
    esac
}

as_root() {
    if [ "$(id -u)" = 0 ]; then
        "$@"
    elif command -v sudo >/dev/null 2>&1; then
        sudo "$@"
    elif command -v doas >/dev/null 2>&1; then
        doas "$@"
    else
        echo "Please run this as root: $*"
        return 1
    fi
}

install_python() {
    if command -v apt-get >/dev/null 2>&1; then
        as_root apt-get update || return 1
        as_root env DEBIAN_FRONTEND=noninteractive apt-get install -y python3 python3-venv || return 1
        # Ubuntu 20.04 ships Python 3.8; Python 3.9 is available as a separate package there.
        find_python >/dev/null || as_root env DEBIAN_FRONTEND=noninteractive apt-get install -y python3.9 python3.9-venv
    elif command -v dnf >/dev/null 2>&1; then
        as_root dnf install -y python3 || return 1
        # RHEL/Rocky/Alma 8 ship Python 3.6 as python3; newer versions are separate packages.
        find_python >/dev/null || as_root dnf install -y python3.11 || as_root dnf install -y python39
    elif command -v zypper >/dev/null 2>&1; then
        as_root zypper --non-interactive install python3 || return 1
        find_python >/dev/null || as_root zypper --non-interactive install python311
    elif command -v pacman >/dev/null 2>&1; then
        as_root pacman -S --needed --noconfirm python
    elif [ "$(uname -s)" = Darwin ] && command -v brew >/dev/null 2>&1; then
        brew install python
    else
        echo "Install Python 3.9 or newer (https://www.python.org/downloads/) and run ./install.sh again."
        return 1
    fi
}

PY=$(find_python)
if [ -z "$PY" ]; then
    echo "Phonebook Manager needs Python 3.9 or newer, which was not found."
    if [ "$CHECK_ONLY" = 1 ]; then
        echo "[FAIL] Python 3.9+ is not installed - run ./install.sh to install it."
        exit 1
    fi
    if confirm "Install Python with your package manager now?"; then
        install_python || exit 1
        PY=$(find_python) || {
            echo "Python 3.9 or newer is still not available. Please install it and run ./install.sh again."
            exit 1
        }
    else
        echo "Install Python 3.9 or newer (Debian/Ubuntu: sudo apt install python3 python3-venv),"
        echo "then run ./install.sh again."
        exit 1
    fi
fi

exec "$PY" tools/install_deps.py "$@"
