"""Tests for the dependency checker and installer (tools/install_deps.py).

Nothing here installs anything: the helpers that read tool output and build
commands are tested directly, and the installer's decisions are tested with its
commands replaced by fakes.
"""
import ast
import importlib.util
import io
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("install_deps", ROOT / "tools" / "install_deps.py")
deps = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(deps)


class FakeInstaller(deps.Installer):
    """An Installer that answers commands with ``respond(args) -> (exit code, output)``."""

    def __init__(self, *argv, respond=None, manager="apt"):
        super().__init__(deps.parse_args(list(argv)))
        self.package_manager = manager
        self.respond = respond or (lambda args: (0, ""))
        self.commands = []
        self.venv_python = "/fake/venv/bin/python"

    def run(self, args, env=None, cwd=None, timeout=None, show=True, stream=False):
        args = [str(a) for a in args]
        self.commands.append(args)
        return self.respond(args)

    def ran(self, *words):
        """Commands that contain all ``words`` in this order."""
        found = []
        for args in self.commands:
            text = " ".join(args)
            if " ".join(words) in text:
                found.append(args)
        return found


def apt_policy(available):
    """A fake ``apt-cache policy`` that knows the packages in ``available``."""
    def respond(args):
        if args[:2] == ["apt-cache", "policy"]:
            package = args[2]
            if package in available:
                return 0, "%s:\n  Installed: (none)\n  Candidate: 1.0-1\n" % package
            return 0, ""     # apt-cache prints nothing for unknown packages
        return 0, ""
    return respond


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("text, expected", [
    ("2.39", (2, 39)),
    ("6.12.1", (6, 12, 1)),
    ("1.0.0+cpu", (1, 0, 0)),
    ("3.13.0rc1", (3, 13)),
    ("", ()),
    (None, ()),
])
def test_version_tuple(text, expected):
    assert deps.version_tuple(text) == expected


def test_versions_compare_as_numbers():
    assert deps.version_tuple("6.9.2") < deps.version_tuple("6.12")
    assert deps.version_tuple("2.34") >= deps.NEWEST_QT_GLIBC["x86_64"]
    assert deps.dotted((3, 9)) == "3.9"


def test_parse_ldd_missing():
    output = (
        "\tlinux-vdso.so.1 (0x00007ffd0b5f9000)\n"
        "\tlibQt6XcbQpa.so.6 => /venv/PySide6/Qt/lib/libQt6XcbQpa.so.6 (0x00007f2c1a000000)\n"
        "\tlibxcb-cursor.so.0 => not found\n"
        "\tlibxcb-icccm.so.4 => not found\n"
        "\tlibxkbcommon-x11.so.0 => not found\n"
        "\tlibxcb-cursor.so.0 => not found\n"
        "\tlibc.so.6 => /lib/x86_64-linux-gnu/libc.so.6 (0x00007f2c19c00000)\n"
    )
    assert deps.parse_ldd_missing(output) == ["libxcb-cursor.so.0", "libxcb-icccm.so.4", "libxkbcommon-x11.so.0"]
    assert deps.parse_ldd_missing("\tnot a dynamic executable\n") == []


@pytest.mark.parametrize("soname, expected", [
    ("libxcb-cursor.so.0", ["libxcb-cursor0"]),
    ("libglib-2.0.so.0", ["libglib2.0-0t64", "libglib2.0-0"]),   # renamed in Debian 13 / Ubuntu 24.04
    ("libfoo.so.3", ["libfoo3t64", "libfoo3", "libfoo-3"]),        # unknown library: best guesses
    ("libbar2.so.1", ["libbar2-1t64", "libbar2-1"]),
    ("ld-linux-x86-64.so.2", []),
])
def test_apt_candidates(soname, expected):
    assert deps.apt_candidates(soname) == expected


def test_apt_candidates_returns_a_copy():
    deps.apt_candidates("libGL.so.1").append("changed")
    assert deps.APT_PACKAGES["libGL.so.1"] == ["libgl1"]


def test_every_known_library_can_be_installed_with_every_package_manager():
    for soname in deps.APT_PACKAGES:
        assert deps.apt_candidates(soname), soname
        assert deps.pacman_package(soname), soname
        assert deps.rpm_capability(soname) == soname + "()(64bit)"
    assert set(deps.PACMAN_PACKAGES) <= set(deps.APT_PACKAGES)


def test_pacman_package():
    assert deps.pacman_package("libxcb-cursor.so.0") == "xcb-util-cursor"
    assert deps.pacman_package("libxcb-randr.so.0") == "libxcb"      # part of libxcb itself
    assert deps.pacman_package("libunknown.so.1") is None


@pytest.mark.parametrize("manager, expected", [
    ("apt", ["env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "install", "-y", "--no-install-recommends"]),
    ("dnf", ["dnf", "install", "-y"]),
    ("yum", ["yum", "install", "-y"]),
    ("zypper", ["zypper", "--non-interactive", "install"]),
    ("pacman", ["pacman", "-S", "--needed", "--noconfirm"]),
])
def test_install_command(manager, expected):
    assert deps.install_command(manager, ["one", "two"]) == expected + ["one", "two"]


def test_install_command_rejects_unknown_manager():
    with pytest.raises(ValueError):
        deps.install_command("emerge", ["x"])


@pytest.mark.parametrize("output, phrase", [
    ("ERROR: Could not find a version that satisfies the requirement PySide6-Essentials>=6.5 (from versions: "
     "none)\nERROR: No matching distribution found for PySide6-Essentials>=6.5", "64-bit Python"),
    ("WARNING: Retrying after connection broken by 'ProxyError('Cannot connect to proxy.')'", "HTTPS_PROXY"),
    ("Could not fetch URL https://pypi.org/simple/pyside6-essentials/: There was a problem confirming the ssl "
     "certificate: [SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed", "CA certificate"),
    ("OSError: [WinError 206] The filename or extension is too long", "260-character"),
    ("ERROR: Could not install packages due to an OSError: [Errno 28] No space left on device", "disk is full"),
    ("PermissionError: [Errno 13] Permission denied: '/opt/app/.venv/lib'", "could not be written"),
])
def test_pip_failure_hints(output, phrase):
    hints = deps.pip_failure_hints(output)
    assert any(phrase in hint for hint in hints), hints


def test_pip_failure_hints_for_an_unknown_error():
    assert deps.pip_failure_hints("ERROR: something unexpected happened") == []


@pytest.mark.parametrize("args, expected", [
    (["/opt/pbm/.venv/bin/python", "-m", "phonebook"], "/opt/pbm/.venv/bin/python -m phonebook"),
    (["/home/a b/.venv/bin/python", "--demo"], '"/home/a b/.venv/bin/python" --demo'),
    (["/data/100%/python"], "/data/100%%/python"),
    # Inside quotes ", `, $ and \ get a backslash; then every backslash is doubled (string escaping).
    (['/x/My "y" $HOME \\ z'], '"/x/My \\\\"y\\\\" \\\\$HOME \\\\\\\\ z"'),
])
def test_desktop_exec_quoting(args, expected):
    assert deps.desktop_exec(args) == expected


def test_requirement_specs(tmp_path):
    path = tmp_path / "requirements.txt"
    path.write_text(
        "# comment line\n"
        "PySide6-Essentials>=6.5   # Qt\n"
        "-r other.txt\n"
        "--index-url https://example.com/simple\n"
        "pytest\n"
        "shiboken6 == 6.12.1\n"
        'foo~=1.2; python_version < "3.10"\n',
        encoding="utf-8",
    )
    assert deps.requirement_specs(path) == [("PySide6-Essentials", "6.5"), ("pytest", None),
                                            ("shiboken6", "6.12.1"), ("foo", "1.2")]
    assert deps.requirement_specs(tmp_path / "missing.txt") == []


def test_project_requirements_agree():
    app = deps.requirement_specs(deps.REQUIREMENTS)
    assert app == [("PySide6-Essentials", "6.5")]
    assert ("pytest", "7") in deps.requirement_specs(deps.DEV_REQUIREMENTS)
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert '"PySide6-Essentials>=6.5"' in pyproject


def test_parse_args_defaults_and_flags():
    options = deps.parse_args([])
    assert not (options.check or options.yes or options.dev or options.recreate or options.shortcut
                or options.no_system)
    assert options.venv is None
    options = deps.parse_args(["--check", "-y", "--dev", "--venv", "C:\\pbm-venv", "--no-pause"])
    assert options.check and options.yes and options.dev and options.venv == "C:\\pbm-venv"


def test_installer_scripts_parse_with_old_python_grammar():
    # The installer and the app's entry point must load on old Pythons to say they are too old.
    for path in (ROOT / "tools" / "install_deps.py", ROOT / "phonebook" / "__main__.py"):
        try:
            ast.parse(path.read_text(encoding="utf-8"), filename=str(path), feature_version=(3, 7))
        except ValueError:      # a future Python that no longer knows the 3.7 grammar
            pytest.skip("this Python cannot check against the Python 3.7 grammar")


def test_script_line_endings():
    for name in ("install.bat", "run.bat"):
        data = (ROOT / name).read_bytes()
        assert data.count(b"\n") == data.count(b"\r\n") > 10, name + " needs CRLF line endings"
    for name in ("install.sh", "run.sh"):
        data = (ROOT / name).read_bytes()
        assert b"\r" not in data and data.startswith(b"#!/bin/sh\n"), name
        if os.name == "posix":
            assert os.access(str(ROOT / name), os.X_OK), name + " is not executable"


# --------------------------------------------------------------------------- #
# Installer decisions (commands faked)
# --------------------------------------------------------------------------- #

def test_resolve_packages_with_apt_in_check_mode():
    installer = FakeInstaller("--check", respond=apt_policy({"libxcb-cursor0", "libglib2.0-0"}))
    packages, unresolved = installer.resolve_packages(
        ["libxcb-cursor.so.0", "libglib-2.0.so.0", "libgio-2.0.so.0", "libcups.so.2", "libmystery.so.1"])
    # libglib2.0-0t64 is unknown here, so the older name is used; glib is only listed once;
    # libcups2 is not in the (stale) lists but is a known mapping, so its classic name is suggested.
    assert packages == ["libxcb-cursor0", "libglib2.0-0", "libcups2"]
    assert unresolved == ["libmystery.so.1"]
    assert not installer.ran("apt-get", "update"), "check mode must not update the package lists"


def test_resolve_packages_refreshes_stale_apt_lists_once(monkeypatch):
    refreshed = []

    def respond(args):
        if args[-2:] == ["apt-get", "update"]:
            refreshed.append(True)
            return 0, ""
        known = {"libxcb-icccm4", "libxcb-image0"} if refreshed else set()
        return apt_policy(known)(args)

    installer = FakeInstaller("--yes", respond=respond)
    monkeypatch.setattr(installer, "root_prefix", lambda: [])
    packages, unresolved = installer.resolve_packages(["libxcb-icccm.so.4", "libxcb-image.so.0"])
    assert packages == ["libxcb-icccm4", "libxcb-image0"]
    assert unresolved == []
    assert len(installer.ran("apt-get", "update")) == 1


@pytest.mark.parametrize("manager", ["dnf", "yum", "zypper"])
def test_resolve_packages_with_rpm_based_managers(manager):
    installer = FakeInstaller("--check", manager=manager)
    packages, unresolved = installer.resolve_packages(["libxcb-cursor.so.0", "libEGL.so.1"])
    assert packages == ["libxcb-cursor.so.0()(64bit)", "libEGL.so.1()(64bit)"]
    assert unresolved == []
    assert installer.commands == []


def test_resolve_packages_with_pacman():
    installer = FakeInstaller("--check", manager="pacman")
    packages, unresolved = installer.resolve_packages(
        ["libEGL.so.1", "libGL.so.1", "libxcb-cursor.so.0", "libmystery.so.1"])
    assert packages == ["libglvnd", "xcb-util-cursor"]
    assert unresolved == ["libmystery.so.1"]


def test_check_mode_lists_missing_libraries_without_installing(monkeypatch):
    monkeypatch.setattr(deps.shutil, "which", lambda name: "/usr/bin/" + name)
    installer = FakeInstaller("--check", respond=apt_policy({"libxcb-cursor0", "libxkbcommon-x11-0"}))
    monkeypatch.setattr(installer, "missing_libraries", lambda wayland: {
        "libxcb-cursor.so.0": ["libqxcb.so"], "libxkbcommon-x11.so.0": ["libQt6XcbQpa.so.6"]})
    assert installer.ensure_linux_libraries() is False
    status, title, detail = installer.items[-1]
    assert status == deps.FAIL
    assert "libxcb-cursor.so.0, libxkbcommon-x11.so.0" in title
    assert ("sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "
            "libxcb-cursor0 libxkbcommon-x11-0") in detail
    assert not installer.ran("apt-get", "install")


def test_missing_libraries_are_installed_with_yes(monkeypatch):
    monkeypatch.setattr(deps.shutil, "which", lambda name: "/usr/bin/" + name)
    installer = FakeInstaller("--yes", respond=apt_policy({"libxcb-cursor0"}))
    monkeypatch.setattr(installer, "root_prefix", lambda: ["sudo"])
    answers = [{"libxcb-cursor.so.0": ["libqxcb.so"]}, {}]
    monkeypatch.setattr(installer, "missing_libraries", lambda wayland: answers.pop(0))
    assert installer.ensure_linux_libraries() is True
    assert installer.items[-1][0] == deps.FIXED
    assert installer.ran("sudo", "apt-get", "update")
    assert installer.ran("sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "
                         "libxcb-cursor0")


def test_libraries_still_missing_after_installing_are_reported(monkeypatch):
    monkeypatch.setattr(deps.shutil, "which", lambda name: "/usr/bin/" + name)
    installer = FakeInstaller("--yes", respond=apt_policy({"libxcb-cursor0"}))
    monkeypatch.setattr(installer, "root_prefix", lambda: [])
    monkeypatch.setattr(installer, "missing_libraries", lambda wayland: {"libxcb-cursor.so.0": ["libqxcb.so"]})
    assert installer.ensure_linux_libraries() is False
    assert installer.items[-1][1].startswith("Still missing after installing libxcb-cursor0")


def test_no_system_only_lists_the_command(monkeypatch):
    monkeypatch.setattr(deps.shutil, "which", lambda name: "/usr/bin/" + name)
    installer = FakeInstaller("--no-system", "--yes", respond=apt_policy({"libxcb-cursor0"}), manager="apt")
    monkeypatch.setattr(installer, "root_prefix", lambda: [])
    monkeypatch.setattr(installer, "missing_libraries", lambda wayland: {"libxcb-cursor.so.0": ["libqxcb.so"]})
    assert installer.ensure_linux_libraries() is False
    assert not installer.ran("apt-get", "install")
    assert "apt-get install" in installer.items[-1][2]


def test_missing_requirements(tmp_path):
    requirements = tmp_path / "requirements.txt"
    requirements.write_text("PySide6-Essentials>=6.5\npytest>=7\n", encoding="utf-8")

    def installed(versions):
        def respond(args):
            assert args[1] == "-c" and json.loads(args[3]) == ["PySide6-Essentials", "pytest"]
            return 0, json.dumps(versions) + "\n"
        return respond

    old = FakeInstaller(respond=installed({"PySide6-Essentials": "6.4.3", "pytest": None}))
    assert old.missing_requirements([requirements]) == [("PySide6-Essentials", "6.5", "6.4.3"),
                                                        ("pytest", "7", None)]
    new = FakeInstaller(respond=installed({"PySide6-Essentials": "6.10.0", "pytest": "8.3.4"}))
    assert new.missing_requirements([requirements]) == []      # 6.10 is newer than 6.5


def test_check_mode_names_missing_packages():
    installer = FakeInstaller("--check", respond=lambda args: (0, json.dumps({"PySide6-Essentials": None})))
    assert installer.ensure_packages() is False
    assert installer.items[-1] == (deps.FAIL, "Missing Python packages: PySide6-Essentials",
                                   "Run install.bat (Windows) or ./install.sh (Linux) to install them.")
    assert not installer.ran("pip", "install")


def test_smoke_test_output_is_parsed():
    result = {"ok": True, "qt": "6.12.1", "pyside": "6.12.1", "fonts": 52}
    installer = FakeInstaller(respond=lambda args: (0, "Qt warning: something\n@@PBM@@%s\n" % json.dumps(result)))
    assert installer.smoke_test(offscreen=True) == result
    crashed = FakeInstaller(respond=lambda args: (-6, "qt.qpa.plugin: Could not load the Qt platform plugin\n"))
    outcome = crashed.smoke_test(offscreen=True)
    assert outcome["ok"] is False and outcome["crashed"] is True
    assert "Could not load the Qt platform plugin" in outcome["error"]


def test_smoke_test_script_starts_qt():
    """The embedded test script really starts Qt (here with this Python, without a screen)."""
    installer = deps.Installer(deps.parse_args(["--check"]))
    installer.venv_python = sys.executable
    result = installer.smoke_test(offscreen=True)
    assert result["ok"] is True, result
    assert result["platform"] == "offscreen"
    assert deps.version_tuple(result["qt"]) >= (6, 5)


def test_ask(monkeypatch):
    assert FakeInstaller("--check").ask("Install?") is False
    assert FakeInstaller("--yes").ask("Install?") is True
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))       # not a terminal
    assert FakeInstaller().ask("Install?") is False


def test_summary_exit_codes():
    good = FakeInstaller("--check")
    good.ok("fine")
    good.warn("worth a look")
    assert good.summary() == 0
    bad = FakeInstaller("--check")
    bad.fail("broken")
    assert bad.summary() == 1


def test_venv_location_is_remembered(tmp_path, monkeypatch):
    pointer = tmp_path / ".phonebook-venv"
    default = (tmp_path / ".venv").resolve()
    monkeypatch.setattr(deps, "VENV_POINTER", pointer)
    monkeypatch.setattr(deps, "DEFAULT_VENV", default)
    custom = tmp_path / "short venv"

    installer = FakeInstaller("--venv", str(custom))
    assert installer.venv_dir == custom.resolve()
    FakeInstaller("--check", "--venv", str(custom)).remember_venv()
    assert not pointer.exists(), "--check must not write anything"
    installer.remember_venv()
    assert pointer.read_text(encoding="utf-8") == str(custom.resolve())    # no newline: run.bat reads it

    assert FakeInstaller().venv_dir == custom.resolve()                   # later runs use it
    back = FakeInstaller("--venv", str(default))
    back.remember_venv()
    assert not pointer.exists()
    assert FakeInstaller().venv_dir == default
