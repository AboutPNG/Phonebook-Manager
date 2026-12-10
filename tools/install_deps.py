#!/usr/bin/env python3
"""Phonebook Manager - dependency checker and installer for Windows and Linux (macOS works too).

What it checks, and installs when something is missing:

  * 64-bit Python 3.9 or newer, with the sqlite3 and venv modules
  * a private virtual environment for the app (.venv inside the project folder)
  * the Python packages from requirements.txt (PySide6 = Qt for Python), via pip
  * Linux: the system libraries Qt needs to open windows (X11/xcb, OpenGL, fonts),
    installed with apt / dnf / zypper / pacman (asks for your sudo password)
  * Windows: the Microsoft Visual C++ runtime, if Qt cannot load without it
  * a test start of Qt and of the app

Usage:
  python tools/install_deps.py              check, then install what is missing
  python tools/install_deps.py --check      only report (exit code 0 = ready to run)

Options:
  -y, --yes        do not ask before installing (non-interactive)
  --dev            also install the test tools (pytest)
  --recreate       delete and recreate the virtual environment
  --shortcut       add Start menu + desktop shortcuts (Windows) or an applications-menu entry (Linux)
  --venv PATH      put the virtual environment somewhere else (e.g. a short path on Windows)
  --no-system      never install system packages, only list them

Normally started by install.bat (Windows) or install.sh (Linux), which first make sure
a suitable Python is available. Uses only the Python standard library, and avoids newer
syntax so that even an old Python can report that it is too old.
"""
import argparse
import json
import os
import platform
import re
import shlex
import shutil
import stat
import struct
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path

APP = "Phonebook Manager"
ROOT = Path(__file__).resolve().parent.parent
REQUIREMENTS = ROOT / "requirements.txt"
DEV_REQUIREMENTS = ROOT / "requirements-dev.txt"
DEFAULT_VENV = ROOT / ".venv"
VENV_POINTER = ROOT / ".phonebook-venv"   # remembers a --venv location for run.bat / run.sh
ASSETS = ROOT / "assets"

MIN_PYTHON = (3, 9)
NEWEST_KNOWN_PYTHON = (3, 15)        # newest Python with Qt for Python wheels when this was written
MIN_GLIBC = {"x86_64": (2, 28), "arm64": (2, 31)}         # oldest glibc with any Qt 6 wheels
NEWEST_QT_GLIBC = {"x86_64": (2, 34), "arm64": (2, 39)}   # needed by the newest Qt for Python
MIN_FREE_MB = 700
WINDOWS_VENV_PATH_LIMIT = 115        # deepest Qt file is ~140 characters below the venv folder

IS_WINDOWS = os.name == "nt"
IS_MAC = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")

OK, INFO, WARN, FAIL, FIXED = "OK", "INFO", "WARN", "FAIL", "FIXED"
_COLORS = {OK: "32", FIXED: "32;1", INFO: "36", WARN: "33;1", FAIL: "31;1"}

# --------------------------------------------------------------------------- #
# System libraries (Linux): shared-library name -> distribution package
# --------------------------------------------------------------------------- #

_GLIB = ["libglib2.0-0t64", "libglib2.0-0"]
APT_PACKAGES = {
    "libEGL.so.1": ["libegl1"],
    "libGL.so.1": ["libgl1"],
    "libOpenGL.so.0": ["libopengl0"],
    "libGLX.so.0": ["libglx0"],
    "libGLdispatch.so.0": ["libglvnd0"],
    "libgbm.so.1": ["libgbm1"],
    "libdrm.so.2": ["libdrm2"],
    "libxkbcommon.so.0": ["libxkbcommon0"],
    "libxkbcommon-x11.so.0": ["libxkbcommon-x11-0"],
    "libfontconfig.so.1": ["libfontconfig1"],
    "libfreetype.so.6": ["libfreetype6"],
    "libdbus-1.so.3": ["libdbus-1-3"],
    "libglib-2.0.so.0": _GLIB,
    "libgthread-2.0.so.0": _GLIB,
    "libgobject-2.0.so.0": _GLIB,
    "libgio-2.0.so.0": _GLIB,
    "libX11.so.6": ["libx11-6"],
    "libX11-xcb.so.1": ["libx11-xcb1"],
    "libXext.so.6": ["libxext6"],
    "libXrender.so.1": ["libxrender1"],
    "libXi.so.6": ["libxi6"],
    "libSM.so.6": ["libsm6"],
    "libICE.so.6": ["libice6"],
    "libxcb.so.1": ["libxcb1"],
    "libxcb-cursor.so.0": ["libxcb-cursor0"],
    "libxcb-icccm.so.4": ["libxcb-icccm4"],
    "libxcb-image.so.0": ["libxcb-image0"],
    "libxcb-keysyms.so.1": ["libxcb-keysyms1"],
    "libxcb-randr.so.0": ["libxcb-randr0"],
    "libxcb-render.so.0": ["libxcb-render0"],
    "libxcb-render-util.so.0": ["libxcb-render-util0"],
    "libxcb-shape.so.0": ["libxcb-shape0"],
    "libxcb-shm.so.0": ["libxcb-shm0"],
    "libxcb-sync.so.1": ["libxcb-sync1"],
    "libxcb-util.so.1": ["libxcb-util1"],
    "libxcb-xfixes.so.0": ["libxcb-xfixes0"],
    "libxcb-xinerama.so.0": ["libxcb-xinerama0"],
    "libxcb-xinput.so.0": ["libxcb-xinput0"],
    "libxcb-xkb.so.1": ["libxcb-xkb1"],
    "libxcb-glx.so.0": ["libxcb-glx0"],
    "libwayland-client.so.0": ["libwayland-client0"],
    "libwayland-cursor.so.0": ["libwayland-cursor0"],
    "libwayland-egl.so.1": ["libwayland-egl1"],
    "libgssapi_krb5.so.2": ["libgssapi-krb5-2"],
    "libz.so.1": ["zlib1g"],
    "libpng16.so.16": ["libpng16-16t64", "libpng16-16"],
    "libharfbuzz.so.0": ["libharfbuzz0b"],
    "libcups.so.2": ["libcups2t64", "libcups2"],
}

PACMAN_PACKAGES = {
    "libEGL.so.1": "libglvnd", "libGL.so.1": "libglvnd", "libOpenGL.so.0": "libglvnd",
    "libGLX.so.0": "libglvnd", "libGLdispatch.so.0": "libglvnd", "libgbm.so.1": "mesa", "libdrm.so.2": "libdrm",
    "libxkbcommon.so.0": "libxkbcommon", "libxkbcommon-x11.so.0": "libxkbcommon-x11",
    "libfontconfig.so.1": "fontconfig", "libfreetype.so.6": "freetype2", "libdbus-1.so.3": "dbus",
    "libglib-2.0.so.0": "glib2", "libgthread-2.0.so.0": "glib2", "libgobject-2.0.so.0": "glib2",
    "libgio-2.0.so.0": "glib2", "libX11.so.6": "libx11", "libX11-xcb.so.1": "libx11", "libXext.so.6": "libxext",
    "libXrender.so.1": "libxrender", "libXi.so.6": "libxi", "libSM.so.6": "libsm", "libICE.so.6": "libice",
    "libxcb.so.1": "libxcb", "libxcb-cursor.so.0": "xcb-util-cursor", "libxcb-icccm.so.4": "xcb-util-wm",
    "libxcb-image.so.0": "xcb-util-image", "libxcb-keysyms.so.1": "xcb-util-keysyms",
    "libxcb-render-util.so.0": "xcb-util-renderutil", "libxcb-util.so.1": "xcb-util",
    "libwayland-client.so.0": "wayland", "libwayland-cursor.so.0": "wayland", "libwayland-egl.so.1": "wayland",
    "libgssapi_krb5.so.2": "krb5", "libz.so.1": "zlib", "libpng16.so.16": "libpng",
    "libharfbuzz.so.0": "harfbuzz", "libcups.so.2": "libcups",
}

FONT_PACKAGES = {"apt": ["fonts-dejavu-core"], "dnf": ["dejavu-sans-fonts"], "yum": ["dejavu-sans-fonts"],
                 "zypper": ["dejavu-fonts"], "pacman": ["ttf-dejavu"]}

PACKAGE_MANAGERS = (("apt", "apt-get"), ("dnf", "dnf"), ("yum", "yum"), ("zypper", "zypper"), ("pacman", "pacman"))


def version_tuple(text):
    """'2.39' -> (2, 39); '6.12.1' -> (6, 12, 1); stops at the first non-number part."""
    parts = []
    for piece in re.split(r"[.+-]", str(text or "")):
        if not piece.isdigit():
            break
        parts.append(int(piece))
    return tuple(parts)


def dotted(numbers):
    return ".".join(str(n) for n in numbers)


def interpreter_arch():
    """CPU architecture of this Python build: 'x86_64', 'arm64' or something else."""
    plat = sysconfig.get_platform().lower()   # e.g. linux-x86_64, win-amd64, win-arm64, macosx-11.0-arm64
    if plat.endswith(("x86_64", "amd64")):
        return "x86_64"
    if plat.endswith(("aarch64", "arm64")):
        return "arm64"
    if plat.endswith("universal2"):
        return "arm64" if platform.machine().lower() == "arm64" else "x86_64"
    return plat.rsplit("-", 1)[-1] or platform.machine().lower()


def glibc_version():
    try:
        text = os.confstr("CS_GNU_LIBC_VERSION")   # e.g. "glibc 2.39"
    except (AttributeError, ValueError, OSError):
        text = None
    if text and text.startswith("glibc "):
        return text.split()[1]
    lib, version = platform.libc_ver()
    return version if lib == "glibc" and version else None


def os_release():
    data = {}
    for path in ("/etc/os-release", "/usr/lib/os-release"):
        try:
            with open(path, encoding="utf-8") as handle:
                for line in handle:
                    if "=" in line:
                        key, value = line.rstrip("\n").split("=", 1)
                        data[key] = value.strip().strip('"')
            break
        except OSError:
            continue
    return data


def detect_package_manager():
    for name, tool in PACKAGE_MANAGERS:
        if shutil.which(tool):
            return name
    return None


def parse_ldd_missing(output):
    """Shared-library names that ``ldd`` reports as 'not found'."""
    missing = []
    for line in output.splitlines():
        match = re.match(r"\s*(\S+)\s+=>\s+not found", line)
        if match and match.group(1) not in missing:
            missing.append(match.group(1))
    return missing


def apt_candidates(soname):
    """Debian/Ubuntu package names that may provide ``soname`` (best guess first)."""
    if soname in APT_PACKAGES:
        return list(APT_PACKAGES[soname])
    match = re.match(r"^(lib[\w+.-]*?)\.so\.(\d+)", soname)
    if not match:
        return []
    base, major = match.group(1).lower(), match.group(2)
    joined = base + major if not base[-1].isdigit() else base + "-" + major
    candidates = []
    for name in (joined + "t64", joined, base + "-" + major):
        if name not in candidates:
            candidates.append(name)
    return candidates


def pacman_package(soname):
    if soname in PACMAN_PACKAGES:
        return PACMAN_PACKAGES[soname]
    if soname.startswith("libxcb-") or soname.startswith("libxcb."):
        return "libxcb"
    return None


def rpm_capability(soname):
    """dnf / zypper can install 'whatever provides libfoo.so.1' for 64-bit programs."""
    return "%s()(64bit)" % soname


def install_command(manager, packages):
    if manager == "apt":
        return ["env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "install", "-y", "--no-install-recommends"] \
            + list(packages)
    if manager in ("dnf", "yum"):
        return [manager, "install", "-y"] + list(packages)
    if manager == "zypper":
        return ["zypper", "--non-interactive", "install"] + list(packages)
    if manager == "pacman":
        return ["pacman", "-S", "--needed", "--noconfirm"] + list(packages)
    raise ValueError(manager)


def pip_failure_hints(output):
    """Explain common pip failures in plain words."""
    text = output.lower()
    hints = []
    if "no matching distribution" in text or "could not find a version that satisfies" in text:
        hints.append("pip found no Qt for Python (PySide6) build for this system. PySide6 is published for "
                     "64-bit Python %s to %s on Windows (x64/ARM64), Linux (x86-64 with glibc %s+, ARM64 with "
                     "glibc %s+) and macOS 11+. Install a Python in that range (64-bit) and run the installer "
                     "again." % (dotted(MIN_PYTHON), dotted(NEWEST_KNOWN_PYTHON), dotted(MIN_GLIBC["x86_64"]),
                                 dotted(MIN_GLIBC["arm64"])))
    network_words = ("connectionerror", "connection aborted", "proxyerror", "max retries exceeded",
                     "temporary failure in name resolution", "name or service not known", "getaddrinfo failed",
                     "network is unreachable", "timed out", "could not fetch url")
    if any(word in text for word in network_words):
        hints.append("pip could not reach the internet (pypi.org). Check the network connection. Behind a proxy, "
                     "set HTTPS_PROXY (e.g. http://proxy.example.com:8080) or run: "
                     "python -m pip config set global.proxy http://proxy.example.com:8080")
    if "certificate verify failed" in text or "ssl:" in text:
        hints.append("The connection to pypi.org failed the certificate check (often a company proxy that "
                     "inspects HTTPS). Ask IT for the proxy's CA certificate and run: "
                     "python -m pip config set global.cert C:\\path\\to\\company-ca.pem")
    if "winerror 206" in text or "filename or extension is too long" in text or \
            ("no such file or directory" in text and IS_WINDOWS):
        hints.append("Windows' 260-character path limit was hit. Move the Phonebook Manager folder to a short "
                     "path such as C:\\PhonebookManager, or run the installer with --venv C:\\pbm-venv, or enable "
                     "long paths (as administrator): reg add HKLM\\SYSTEM\\CurrentControlSet\\Control\\FileSystem "
                     "/v LongPathsEnabled /t REG_DWORD /d 1 /f")
    if "no space left on device" in text or "not enough space" in text:
        hints.append("The disk is full. Free up at least %d MB and try again." % MIN_FREE_MB)
    if "permission denied" in text or "access is denied" in text:
        hints.append("A file could not be written. Close running copies of Phonebook Manager and try again; "
                     "if the folder is read-only, move it into your home folder.")
    return hints


def desktop_exec(args):
    """Quote a command for the Exec key of a .desktop file (freedesktop Desktop Entry spec)."""
    parts = []
    for arg in args:
        arg = arg.replace("%", "%%")
        if re.match(r"^[A-Za-z0-9_@%+=:,./-]+$", arg):
            parts.append(arg)
        else:
            parts.append('"' + re.sub(r'(["`$\\])', r"\\\1", arg) + '"')
    return " ".join(parts).replace("\\", "\\\\")


def requirement_specs(path):
    """(name, minimum version or None) for the simple 'name>=x.y' lines of a requirements file."""
    specs = []
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return specs
    for line in lines:
        line = line.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        match = re.match(r"^([A-Za-z0-9_.\-]+)\s*(?:(>=|==|~=)\s*([0-9][^\s;,]*))?", line)
        if match:
            specs.append((match.group(1), match.group(3)))
    return specs


SMOKE_TEST = r'''
import json, os, sys
result = {"ok": False}
try:
    import PySide6
    from PySide6 import QtCore, QtGui, QtSvg, QtWidgets
    result["pyside"] = PySide6.__version__
    result["qt"] = QtCore.qVersion()
    result["dir"] = os.path.dirname(os.path.abspath(PySide6.__file__))
    app = QtWidgets.QApplication(["phonebook-manager-check"])
    result["platform"] = app.platformName()
    result["fonts"] = len(QtGui.QFontDatabase.families())
    if os.environ.get("PBM_SHOW_WINDOW"):
        label = QtWidgets.QLabel("Phonebook Manager - testing the display")
        label.show()
        QtCore.QTimer.singleShot(300, app.quit)
        app.exec()
    import sqlite3
    result["sqlite"] = sqlite3.sqlite_version
    result["ok"] = True
except BaseException as exc:
    import traceback
    result["error"] = "%s: %s" % (type(exc).__name__, exc)
    result["trace"] = traceback.format_exc()
sys.stdout.write("\n@@PBM@@" + json.dumps(result) + "\n")
sys.stdout.flush()
os._exit(0)
'''

PACKAGE_VERSIONS = r'''
import json, sys
from importlib import metadata
found = {}
for name in json.loads(sys.argv[1]):
    try:
        found[name] = metadata.version(name)
    except Exception:
        found[name] = None
print(json.dumps(found))
'''

MAKE_ICONS = r'''
import sys
from PySide6.QtGui import QGuiApplication
app = QGuiApplication(["phonebook-manager-icons"])
from phonebook.ui.icons import write_icon_files
print(write_icon_files(sys.argv[1]))
'''

WINDOWS_SHORTCUT_PS1 = r'''
$ErrorActionPreference = 'Stop'
$shell = New-Object -ComObject WScript.Shell
foreach ($folder in @([Environment]::GetFolderPath('Programs'), [Environment]::GetFolderPath('Desktop'))) {
    if (-not $folder) { continue }
    $path = Join-Path $folder ($env:PBM_NAME + '.lnk')
    $link = $shell.CreateShortcut($path)
    $link.TargetPath = $env:PBM_TARGET
    $link.Arguments = $env:PBM_ARGS
    $link.WorkingDirectory = $env:PBM_WORKDIR
    $link.IconLocation = $env:PBM_ICON + ',0'
    $link.Description = $env:PBM_DESCRIPTION
    $link.Save()
    Write-Output $path
}
'''


# --------------------------------------------------------------------------- #
# The installer
# --------------------------------------------------------------------------- #


class Installer:
    def __init__(self, options):
        self.options = options
        self.items = []
        self.color = bool(getattr(sys.stdout, "isatty", lambda: False)()) and "NO_COLOR" not in os.environ \
            and os.environ.get("TERM") != "dumb"
        if self.color and IS_WINDOWS:
            os.system("")  # turns on ANSI colors in Windows 10+ consoles
        self.venv_dir = self._venv_dir()
        self.venv_python = None
        self.pyside_dir = None
        self.package_manager = detect_package_manager() if IS_LINUX else None
        self.apt_updated = False
        self.created_venv = False

    # -- output ------------------------------------------------------------------
    def paint(self, text, code):
        return "\033[%sm%s\033[0m" % (code, text) if self.color else text

    def section(self, title):
        print("")
        print(self.paint("== %s ==" % title, "1"))

    def add(self, status, title, detail=""):
        self.items.append((status, title, detail))
        print("%s %s" % (self.paint("[%s]" % status.center(5), _COLORS[status]), title))
        for line in detail.splitlines():
            print("        " + line)

    def ok(self, title, detail=""):
        self.add(OK, title, detail)

    def info(self, title, detail=""):
        self.add(INFO, title, detail)

    def warn(self, title, detail=""):
        self.add(WARN, title, detail)

    def fail(self, title, detail=""):
        self.add(FAIL, title, detail)

    def fixed(self, title, detail=""):
        self.add(FIXED, title, detail)

    @property
    def failures(self):
        return [item for item in self.items if item[0] == FAIL]

    def ask(self, question, default=True):
        if self.options.check:
            return False
        if self.options.yes:
            print("%s -> yes (--yes)" % question)
            return True
        if not (sys.stdin and sys.stdin.isatty()):
            print("%s -> skipped: no terminal to ask in (run again with --yes to allow it)" % question)
            return False
        suffix = " [Y/n] " if default else " [y/N] "
        while True:
            try:
                answer = input(question + suffix).strip().lower()
            except EOFError:
                return False
            if not answer:
                return default
            if answer in ("y", "yes"):
                return True
            if answer in ("n", "no"):
                return False

    # -- commands ------------------------------------------------------------------
    @staticmethod
    def quote(args):
        if IS_WINDOWS:
            return subprocess.list2cmdline([str(a) for a in args])
        return " ".join(shlex.quote(str(a)) for a in args)

    def run(self, args, env=None, cwd=None, timeout=None, show=True, stream=False):
        """Run a command; returns (exit code, output). ``stream`` echoes the output while it runs."""
        args = [str(a) for a in args]
        if show:
            print(self.paint("  $ " + self.quote(args), "2"))
        merged = dict(os.environ)
        merged["PYTHONIOENCODING"] = "utf-8"
        merged.update(env or {})
        try:
            proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, env=merged, cwd=str(cwd) if cwd else None)
        except OSError as exc:
            return 127, str(exc)
        chunks = []
        try:
            if stream:
                for raw in iter(proc.stdout.readline, b""):
                    line = raw.decode("utf-8", "replace")
                    chunks.append(line)
                    # Progress counters redraw with carriage returns: show only the final state.
                    visible = line.rstrip("\r\n").split("\r")[-1]
                    sys.stdout.write("    " + visible + "\n")
                    sys.stdout.flush()
                proc.wait(timeout=timeout)
            else:
                out, _ = proc.communicate(timeout=timeout)
                chunks.append(out.decode("utf-8", "replace"))
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            return 124, "".join(chunks) + "\n(stopped after %s seconds)" % timeout
        return proc.returncode, "".join(chunks)

    @staticmethod
    def tail(text, lines=12):
        return "\n".join(text.strip().splitlines()[-lines:])

    # -- paths ---------------------------------------------------------------------
    def _venv_dir(self):
        if self.options.venv:
            return Path(self.options.venv).expanduser().resolve()
        if VENV_POINTER.exists():
            try:
                saved = VENV_POINTER.read_text(encoding="utf-8").strip()
                if saved:
                    return Path(saved)
            except OSError:
                pass
        return DEFAULT_VENV

    def venv_python_path(self, windowed=False):
        if IS_WINDOWS:
            return self.venv_dir / "Scripts" / ("pythonw.exe" if windowed else "python.exe")
        return self.venv_dir / "bin" / "python"

    # ================================================================== #
    # 1. System and Python
    # ================================================================== #
    def check_system(self):
        self.section("System")
        bits = struct.calcsize("P") * 8
        arch = interpreter_arch()
        if IS_LINUX:
            name = os_release().get("PRETTY_NAME") or "Linux"
        elif IS_WINDOWS:
            name = "Windows %s (version %s)" % (platform.release(), platform.version())
        elif IS_MAC:
            name = "macOS %s" % platform.mac_ver()[0]
        else:
            self.fail("Operating system: %s" % platform.system(),
                      "Qt for Python (PySide6) runs on Windows, Linux and macOS only.")
            return False
        if bits != 64:
            self.fail("%s, but this Python is %d-bit" % (name, bits),
                      "Qt 6 needs a 64-bit Python. Install the 64-bit Python from python.org "
                      "(\"Windows installer (64-bit)\") and run the installer again.")
            return False
        if arch not in ("x86_64", "arm64"):
            self.fail("%s on %s" % (name, arch),
                      "Qt for Python is only published for x86-64 and ARM64 processors. On this machine, use "
                      "your distribution's PySide6 package instead (e.g. python3-pyside6).")
            return False
        self.ok("%s, %s" % (name, arch))
        if IS_LINUX:
            version = glibc_version()
            if not version:
                self.fail("This Linux does not use the GNU C library (glibc)",
                          "Qt for Python needs glibc; musl-based systems such as Alpine Linux are not supported. "
                          "Use Debian, Ubuntu, Fedora, RHEL/Rocky/Alma 8+, openSUSE, Arch or similar.")
                return False
            have = version_tuple(version)
            if have < MIN_GLIBC[arch]:
                self.fail("glibc %s is too old" % version,
                          "Qt for Python needs glibc %s or newer (e.g. Debian 10+, Ubuntu 20.04+, "
                          "RHEL/Rocky 8+)." % dotted(MIN_GLIBC[arch]))
                return False
            if have < NEWEST_QT_GLIBC[arch]:
                self.info("glibc %s" % version,
                          "The newest Qt for Python needs glibc %s; pip installs the newest release that "
                          "supports this system instead." % dotted(NEWEST_QT_GLIBC[arch]))
            else:
                self.ok("glibc %s" % version)
            if hasattr(os, "geteuid") and os.geteuid() == 0 and os.environ.get("SUDO_USER"):
                self.warn("The installer was started with sudo",
                          "The app's files would then belong to root. Run ./install.sh as your normal user - "
                          "it asks for your password only to install system packages.")
                if not self.ask("Continue as root anyway?", default=False):
                    return False
        return True

    def check_python(self):
        v = sys.version_info
        label = "Python %d.%d.%d (%s)" % (v[0], v[1], v[2], sys.executable)
        if v[:2] < MIN_PYTHON:
            self.fail(label, "Phonebook Manager needs Python %s or newer. install.bat / install.sh can "
                             "install it for you." % dotted(MIN_PYTHON))
            return False
        if v[:2] > NEWEST_KNOWN_PYTHON:
            self.warn(label, "This Python is newer than the Qt for Python releases this installer knows about. "
                             "If installing PySide6 fails, install Python %s and use that." %
                      dotted(NEWEST_KNOWN_PYTHON))
        elif v[:2] == (3, 9):
            self.ok(label, "Python 3.9 gets Qt for Python 6.10; newer Qt releases need Python 3.10+.")
        else:
            self.ok(label)
        try:
            import sqlite3
            self.ok("SQLite %s (the database engine built into Python)" % sqlite3.sqlite_version)
        except ImportError as exc:
            self.fail("Python's sqlite3 module is missing (%s)" % exc,
                      "This Python was built without SQLite. Use the Python from python.org (Windows/macOS) or "
                      "your distribution's python3 package (Linux).")
            return False
        try:
            import venv  # noqa: F401
        except ImportError:
            self.fail("Python's venv module is missing",
                      "Install it with your package manager (Debian/Ubuntu: python3-venv) and try again.")
            return False
        return True

    def check_disk(self):
        if (self.venv_dir / "pyvenv.cfg").exists():
            return
        probe = self.venv_dir
        while not probe.exists() and probe.parent != probe:
            probe = probe.parent
        try:
            free_mb = shutil.disk_usage(str(probe)).free // (1024 * 1024)
        except OSError:
            return
        if free_mb < MIN_FREE_MB:
            self.warn("Only %d MB of free disk space at %s" % (free_mb, probe),
                      "Qt for Python needs about 300 MB plus download space. Free up space or use --venv to "
                      "install on another drive.")
        else:
            self.ok("%.1f GB of free disk space" % (free_mb / 1024.0))

    def check_windows_paths(self):
        if not IS_WINDOWS:
            return
        length = len(str(self.venv_dir))
        if length <= WINDOWS_VENV_PATH_LIMIT:
            return
        if self.windows_long_paths_enabled():
            self.ok("Long file paths are enabled in Windows")
            return
        self.warn("The install folder path is long (%d characters)" % length,
                  "Some Qt files would exceed Windows' 260-character path limit. Either move the Phonebook "
                  "Manager folder to a short path (e.g. C:\\PhonebookManager), run the installer with "
                  "--venv C:\\pbm-venv, or enable long paths once (as administrator):\n"
                  "  reg add HKLM\\SYSTEM\\CurrentControlSet\\Control\\FileSystem /v LongPathsEnabled "
                  "/t REG_DWORD /d 1 /f")

    @staticmethod
    def windows_long_paths_enabled():
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\FileSystem") as key:
                return bool(winreg.QueryValueEx(key, "LongPathsEnabled")[0])
        except (ImportError, OSError):
            return False

    # ================================================================== #
    # 2. Virtual environment
    # ================================================================== #
    def probe_python(self, python):
        if not Path(python).exists():
            return None
        code, out = self.run([python, "-c", "import sys, sqlite3; print('%d.%d.%d' % sys.version_info[:3])"],
                             show=False, timeout=120)
        lines = out.strip().splitlines()
        return lines[-1] if code == 0 and lines else None

    def ensure_venv(self):
        self.section("Virtual environment")
        python = self.venv_python_path()
        if self.venv_dir.exists() and self.options.recreate and not self.options.check:
            print("Removing %s (--recreate) ..." % self.venv_dir)
            remove_tree(self.venv_dir)
        if self.venv_dir.exists():
            version = self.probe_python(python)
            if version:
                self.ok("Virtual environment %s (Python %s)" % (self.venv_dir, version))
                self.venv_python = python
                return True
            if self.options.check:
                self.fail("The virtual environment %s does not work" % self.venv_dir,
                          "Usually the folder was moved or the Python it was made with was removed. "
                          "Run the installer to recreate it.")
                return False
            if not self.ask("The virtual environment %s does not work (moved folder or removed Python?). "
                            "Recreate it?" % self.venv_dir):
                self.fail("The virtual environment %s does not work" % self.venv_dir,
                          "Run the installer again with --recreate.")
                return False
            remove_tree(self.venv_dir)
        if self.options.check:
            self.fail("Not installed yet (no virtual environment at %s)" % self.venv_dir,
                      "Run install.bat (Windows) or ./install.sh (Linux) to install.")
            if IS_LINUX and not self.has_ensurepip():
                self.warn("Python's ensurepip is missing (needed to create the virtual environment)",
                          "Debian/Ubuntu: sudo apt-get install python%d.%d-venv" % sys.version_info[:2])
            return False

        if IS_LINUX and not self.has_ensurepip():
            self.install_debian_venv_package()
        print("Creating the virtual environment in %s ..." % self.venv_dir)
        code, out = self.run([sys.executable, "-m", "venv", self.venv_dir])
        if code != 0 and "ensurepip" in out and IS_LINUX:
            remove_tree(self.venv_dir)
            if self.install_debian_venv_package():
                code, out = self.run([sys.executable, "-m", "venv", self.venv_dir])
        if code != 0:
            self.fail("Could not create the virtual environment", self.tail(out))
            return False
        version = self.probe_python(python)
        if not version:
            self.fail("The new virtual environment does not start", "Try again with --recreate.")
            return False
        self.fixed("Created the virtual environment %s (Python %s)" % (self.venv_dir, version))
        self.venv_python = python
        self.created_venv = True
        return True

    @staticmethod
    def has_ensurepip():
        try:
            import importlib.util
            return importlib.util.find_spec("ensurepip") is not None
        except (ImportError, ValueError):
            return False

    def install_debian_venv_package(self):
        """Debian/Ubuntu ship venv's pip support in a separate package (python3.X-venv)."""
        if self.package_manager != "apt" or not sys.executable.startswith("/usr/bin/"):
            self.fail("This Python cannot create virtual environments (ensurepip is missing)",
                      "Install the matching venv package from your distribution, or use another Python.")
            return False
        candidates = ["python%d.%d-venv" % sys.version_info[:2], "python3-venv"]
        package = self.first_known_apt_package(candidates) or candidates[0]
        if self.install_system_packages([package], "Python's virtual environment support"):
            self.fixed("Installed %s" % package)
            return True
        self.fail("%s is needed to create the virtual environment" % package,
                  "Install it with: sudo apt-get install %s" % package)
        return False

    # ================================================================== #
    # 3. Python packages
    # ================================================================== #
    def package_versions(self, names):
        code, out = self.run([self.venv_python, "-c", PACKAGE_VERSIONS, json.dumps(names)], show=False,
                             timeout=120)
        try:
            return json.loads(out.strip().splitlines()[-1]) if code == 0 else {}
        except (ValueError, IndexError):
            return {}

    def missing_requirements(self, files):
        specs = []
        for path in files:
            specs.extend(requirement_specs(path))
        found = self.package_versions([name for name, _ in specs])
        missing = []
        for name, minimum in specs:
            version = found.get(name)
            if version is None or (minimum and version_tuple(version) < version_tuple(minimum)):
                missing.append((name, minimum, version))
        return missing

    def ensure_packages(self):
        self.section("Python packages")
        files = [REQUIREMENTS] + ([DEV_REQUIREMENTS] if self.options.dev else [])
        missing = self.missing_requirements(files)
        if not missing:
            found = self.package_versions(["PySide6-Essentials", "shiboken6"])
            self.ok("Qt for Python (PySide6) %s" % (found.get("PySide6-Essentials") or "installed"))
            if self.options.dev:
                self.ok("Test tools (pytest) installed")
            return True
        names = ", ".join(("%s (have %s, need %s+)" % (n, v, m)) if v else n for n, m, v in missing)
        if self.options.check:
            self.fail("Missing Python packages: %s" % names,
                      "Run install.bat (Windows) or ./install.sh (Linux) to install them.")
            return False
        code, out = self.run([self.venv_python, "-m", "pip", "--version"], show=False)
        pip_version = version_tuple((out.split() + ["", "0"])[1]) if code == 0 else ()
        if code != 0:
            print("pip is missing in the virtual environment - adding it ...")
            self.run([self.venv_python, "-m", "ensurepip", "--upgrade"], stream=True)
        if self.created_venv or pip_version < (23,):
            print("Updating pip (older versions cannot install current Qt packages) ...")
            code, out = self.run([self.venv_python, "-m", "pip", "install", "--disable-pip-version-check",
                                  "--upgrade", "pip"], stream=True)
            if code != 0:
                self.warn("Could not update pip - continuing with the current version", self.tail(out, 4))
        print("Installing Qt for Python and the other packages (about 100 MB to download) ...")
        args = [self.venv_python, "-m", "pip", "install", "--disable-pip-version-check"]
        for path in files:
            args += ["-r", path]
        code, out = self.run(args, stream=True)
        if code != 0:
            hints = pip_failure_hints(out)
            self.fail("Installing the Python packages failed", "\n".join(hints) if hints else self.tail(out))
            return False
        found = self.package_versions(["PySide6-Essentials"])
        self.fixed("Installed Qt for Python (PySide6) %s" % (found.get("PySide6-Essentials") or ""))
        return True

    # ================================================================== #
    # 4. Qt test start (+ Linux libraries, fonts, Windows runtime)
    # ================================================================== #
    def smoke_test(self, offscreen):
        env = {"PBM_SHOW_WINDOW": "" if offscreen else "1"}
        if offscreen:
            env["QT_QPA_PLATFORM"] = "offscreen"
        code, out = self.run([self.venv_python, "-c", SMOKE_TEST], env=env, show=False, timeout=180)
        for line in out.splitlines():
            if line.startswith("@@PBM@@"):
                try:
                    return json.loads(line[len("@@PBM@@"):])
                except ValueError:
                    break
        return {"ok": False, "error": self.tail(out, 8) or "Qt stopped with exit code %s" % code, "crashed": True}

    def qt_binaries(self, wayland):
        base = self.pyside_dir
        binaries = []
        for pattern in ("QtCore*.so", "QtGui*.so", "QtWidgets*.so", "QtSvg*.so"):
            binaries.extend(sorted(base.glob(pattern)))
        lib = base / "Qt" / "lib"
        names = ["libQt6Core.so.6", "libQt6Gui.so.6", "libQt6Widgets.so.6", "libQt6Svg.so.6", "libQt6DBus.so.6",
                 "libQt6XcbQpa.so.6", "libQt6OpenGL.so.6"]
        if wayland:
            names.append("libQt6WaylandClient.so.6")
        binaries.extend(lib / name for name in names)
        plugins = base / "Qt" / "plugins"
        binaries.append(plugins / "platforms" / "libqxcb.so")
        binaries.extend(sorted((plugins / "xcbglintegrations").glob("*.so")))
        if wayland:
            binaries.extend(sorted((plugins / "platforms").glob("libqwayland*.so")))
        return [path for path in binaries if path.exists()]

    def missing_libraries(self, wayland):
        missing = {}
        for path in self.qt_binaries(wayland):
            code, out = self.run(["ldd", path], show=False, timeout=60)
            for soname in parse_ldd_missing(out):
                missing.setdefault(soname, []).append(path.name)
        return missing

    def known_apt_package(self, package):
        code, out = self.run(["apt-cache", "policy", package], show=False, timeout=60)
        match = re.search(r"Candidate:\s*(\S+)", out)
        return code == 0 and match is not None and match.group(1) != "(none)"

    def first_known_apt_package(self, candidates):
        for package in candidates:
            if self.known_apt_package(package):
                return package
        return None

    def resolve_packages(self, sonames):
        """Packages that provide the given libraries, plus the libraries that could not be matched."""
        manager = self.package_manager
        packages, unresolved = [], []
        for soname in sonames:
            package = None
            if manager == "apt":
                candidates = apt_candidates(soname)
                package = self.first_known_apt_package(candidates)
                if package is None and candidates and not self.options.check and not self.apt_updated:
                    self.refresh_apt()
                    package = self.first_known_apt_package(candidates)
                if package is None and candidates and soname in APT_PACKAGES:
                    package = candidates[-1]
            elif manager in ("dnf", "yum", "zypper"):
                package = rpm_capability(soname)
            elif manager == "pacman":
                package = pacman_package(soname)
            if package is None:
                unresolved.append(soname)
            elif package not in packages:
                packages.append(package)
        return packages, unresolved

    def root_prefix(self):
        if not hasattr(os, "geteuid") or os.geteuid() == 0:
            return []
        for tool in ("sudo", "doas"):
            if shutil.which(tool):
                return [tool]
        return None

    def refresh_apt(self):
        prefix = self.root_prefix()
        if prefix is None or self.options.check or self.options.no_system:
            return
        print("Updating the package lists ...")
        self.run(prefix + ["apt-get", "update"], stream=True)
        self.apt_updated = True

    def install_system_packages(self, packages, purpose):
        manager = self.package_manager
        command = install_command(manager, packages)
        prefix = self.root_prefix()
        shown = self.quote((prefix if prefix else ["sudo"]) + command)
        if self.options.check or self.options.no_system:
            return False
        if prefix is None:
            self.warn("Not running as root and neither sudo nor doas is available",
                      "Run this as root, then start the installer again:\n  %s" % self.quote(command))
            return False
        if not self.ask("Install %s for %s using %s?%s" % (", ".join(packages), purpose, manager,
                                                         " (asks for your password)" if prefix else "")):
            print("Skipped. You can install them yourself with:\n  %s" % shown)
            return False
        if manager == "apt" and not self.apt_updated:
            self.refresh_apt()
        code, out = self.run(prefix + command, stream=True)
        if code != 0 and manager == "pacman":
            print("If pacman could not download the packages, update the system first: sudo pacman -Syu")
        return code == 0

    def ensure_linux_libraries(self):
        if not shutil.which("ldd"):
            self.warn("ldd is not available - skipping the check for missing system libraries")
            return True
        wayland = bool(os.environ.get("WAYLAND_DISPLAY")) or os.environ.get("XDG_SESSION_TYPE") == "wayland"
        missing = self.missing_libraries(wayland)
        if not missing:
            self.ok("All system libraries for Qt's window system (X11%s, OpenGL) are present" %
                    (" + Wayland" if wayland else ""))
            return True
        sonames = sorted(missing)
        if self.package_manager is None:
            self.fail("Missing system libraries: %s" % ", ".join(sonames),
                      "Install the packages that provide them with your package manager.")
            return False
        packages, unresolved = self.resolve_packages(sonames)
        command = self.quote(["sudo"] + install_command(self.package_manager, packages)) if packages else ""
        if self.options.check or self.options.no_system:
            detail = "Install them with:\n  %s" % command if packages else ""
            if unresolved:
                detail += "\nNo package found for: %s" % ", ".join(unresolved)
            self.fail("Missing system libraries for Qt: %s" % ", ".join(sonames), detail.strip())
            return False
        if packages and self.install_system_packages(packages, "Qt's window system"):
            still = self.missing_libraries(wayland)
            if not still:
                self.fixed("Installed system libraries for Qt: %s" % ", ".join(packages))
                return True
            self.fail("Still missing after installing %s: %s" % (", ".join(packages), ", ".join(sorted(still))),
                      "Install the packages that provide these libraries with your package manager.")
            return False
        self.fail("Missing system libraries for Qt: %s" % ", ".join(sonames),
                  ("Install them with:\n  %s" % command if command else "") +
                  ("\nNo package found for: %s" % ", ".join(unresolved) if unresolved else ""))
        return False

    def ensure_fonts(self, font_count):
        if font_count:
            self.ok("%d font families available" % font_count)
            return True
        packages = FONT_PACKAGES.get(self.package_manager or "", [])
        if packages and self.install_system_packages(packages, "readable text (fonts)"):
            self.fixed("Installed fonts: %s" % ", ".join(packages))
            return True
        self.fail("No fonts are installed - text would not be readable",
                  ("Install a font package, e.g.: sudo %s" % self.quote(install_command(self.package_manager,
                                                                                       packages)))
                  if packages else "Install any TrueType font package (e.g. DejaVu fonts).")
        return False

    def windows_runtime_fix(self, error):
        if "dll load failed" not in error.lower():
            return False
        package = "Microsoft.VCRedist.2015+.arm64" if interpreter_arch() == "arm64" else \
            "Microsoft.VCRedist.2015+.x64"
        if not shutil.which("winget"):
            self.fail("Qt could not load a Windows component (Visual C++ runtime)",
                      "Install the Microsoft Visual C++ Redistributable from "
                      "https://aka.ms/vs/17/release/vc_redist.x64.exe and run the installer again.")
            return False
        if not self.ask("Qt needs the Microsoft Visual C++ runtime. Install it with winget?"):
            return False
        code, out = self.run(["winget", "install", "-e", "--id", package, "--accept-package-agreements",
                              "--accept-source-agreements"], stream=True)
        return code == 0

    def test_qt(self):
        self.section("Test start")
        if IS_LINUX:
            # Find PySide6 first (without starting Qt) so missing libraries can be listed in one go.
            code, out = self.run([self.venv_python, "-c",
                                  "import os, importlib.util as u; s = u.find_spec('PySide6'); "
                                  "print(os.path.dirname(s.origin) if s and s.origin else '')"],
                                 show=False, timeout=120)
            location = out.strip().splitlines()[-1] if code == 0 and out.strip() else ""
            if location:
                self.pyside_dir = Path(location)
                self.ensure_linux_libraries()
        result = self.smoke_test(offscreen=True)
        if not result.get("ok") and IS_WINDOWS and self.windows_runtime_fix(result.get("error", "")):
            result = self.smoke_test(offscreen=True)
        if not result.get("ok"):
            self.fail("Qt does not start", result.get("error", "") + self.pyside_hint(result))
            return False
        self.ok("Qt %s works (PySide6 %s, SQLite %s)" % (result.get("qt"), result.get("pyside"),
                                                          result.get("sqlite")))
        if IS_LINUX and not self.ensure_fonts(result.get("fonts", 0)):
            return False
        self.test_display()
        return True

    @staticmethod
    def pyside_hint(result):
        error = result.get("error", "")
        if IS_LINUX and (".so" in error or "xcb" in error or result.get("crashed")):
            return "\nA system library is probably missing; see the list above."
        return ""

    def test_display(self):
        if IS_LINUX and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            self.info("No desktop session here (DISPLAY/WAYLAND_DISPLAY not set) - skipped the on-screen test",
                      "Phonebook Manager is a desktop app: start it from a graphical session.")
            return True
        if os.environ.get("QT_QPA_PLATFORM"):
            self.info("QT_QPA_PLATFORM is set to %r - Qt uses that window system" % os.environ["QT_QPA_PLATFORM"])
        result = self.smoke_test(offscreen=False)
        if result.get("ok"):
            self.ok("A test window opened on the screen (Qt platform: %s)" % result.get("platform"))
            return True
        error = result.get("error", "")
        hint = ""
        if "xcb" in error:
            hint = ("\nQt could not use X11. Run ./install.sh again to install the missing libraries, or start "
                    "with QT_DEBUG_PLUGINS=1 for details.")
        self.fail("The test window could not open", error + hint)
        return False

    def test_app(self):
        code, out = self.run([self.venv_python, "-m", "phonebook", "--version"], cwd=ROOT, show=False,
                             timeout=120, env={"QT_QPA_PLATFORM": os.environ.get("QT_QPA_PLATFORM", "offscreen")})
        if code == 0 and APP in out:
            self.ok("%s starts (%s)" % (APP, out.strip().splitlines()[-1]))
            return True
        self.fail("%s does not start" % APP, self.tail(out))
        return False

    # ================================================================== #
    # 5. Shortcuts
    # ================================================================== #
    def icon_files(self):
        png, ico = ASSETS / "phonebook-manager.png", ASSETS / "phonebook-manager.ico"
        if png.exists() and ico.exists():
            return png, ico
        target = Path(tempfile.mkdtemp(prefix="phonebook-icons-")) if not os.access(str(ROOT), os.W_OK) \
            else ASSETS
        self.run([self.venv_python, "-c", MAKE_ICONS, target], cwd=ROOT, show=False, timeout=120,
                 env={"QT_QPA_PLATFORM": "offscreen"})
        return target / "phonebook-manager.png", target / "phonebook-manager.ico"

    def create_shortcuts(self):
        self.section("Shortcuts")
        png, ico = self.icon_files()
        if IS_WINDOWS:
            self.windows_shortcuts(ico)
        elif IS_LINUX:
            self.linux_menu_entry(png)
        else:
            self.info("Shortcuts are only created on Windows and Linux - start the app with ./run.sh")

    def windows_shortcuts(self, ico):
        script = Path(tempfile.gettempdir()) / "phonebook-manager-shortcut.ps1"
        script.write_text(WINDOWS_SHORTCUT_PS1, encoding="ascii")
        env = {
            "PBM_NAME": APP, "PBM_TARGET": str(self.venv_python_path(windowed=True)),
            "PBM_ARGS": "-m phonebook", "PBM_WORKDIR": str(ROOT), "PBM_ICON": str(ico),
            "PBM_DESCRIPTION": "Phonebook: numbers by campus, building and room",
        }
        code, out = self.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                              "-File", script], env=env, show=False, timeout=120)
        try:
            script.unlink()
        except OSError:
            pass
        if code == 0:
            self.fixed("Created shortcuts", "\n".join(line for line in out.splitlines() if line.strip()))
        else:
            self.warn("Could not create the shortcuts", self.tail(out, 6))

    def linux_menu_entry(self, png):
        data_home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
        icon_dir = data_home / "icons" / "hicolor" / "256x256" / "apps"
        apps_dir = data_home / "applications"
        try:
            icon_dir.mkdir(parents=True, exist_ok=True)
            apps_dir.mkdir(parents=True, exist_ok=True)
            icon = icon_dir / "phonebook-manager.png"
            if png.exists():
                shutil.copyfile(str(png), str(icon))
            command = desktop_exec([str(self.venv_python_path()), "-m", "phonebook"])
            entry = "\n".join([
                "[Desktop Entry]",
                "Type=Application",
                "Version=1.0",
                "Name=%s" % APP,
                "GenericName=Phonebook",
                "Comment=Phone numbers by campus, building and room: live search, separations, reservations, "
                "forwarding",
                "Exec=%s" % command,
                "Path=%s" % ROOT,
                "Icon=%s" % icon,
                "Terminal=false",
                "Categories=Office;ContactManagement;",
                "Keywords=phone;extension;telephone;directory;DID;",
                "StartupNotify=true",
                "StartupWMClass=phonebook-manager",
                "Actions=demo;",
                "",
                "[Desktop Action demo]",
                "Name=Open the demo phonebook",
                "Exec=%s --demo" % command,
                "",
            ])
            desktop = apps_dir / "phonebook-manager.desktop"
            desktop.write_text(entry, encoding="utf-8")
            desktop.chmod(desktop.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        except OSError as exc:
            self.warn("Could not create the applications-menu entry", str(exc))
            return
        if shutil.which("update-desktop-database"):
            self.run(["update-desktop-database", apps_dir], show=False, timeout=60)
        self.fixed("Added %s to the applications menu" % APP, str(desktop))

    # ================================================================== #
    # Main flow
    # ================================================================== #
    def remember_venv(self):
        if self.options.check:
            return
        try:
            if self.venv_dir != DEFAULT_VENV:
                VENV_POINTER.write_text(str(self.venv_dir), encoding="utf-8")  # no newline: read by run.bat
            elif VENV_POINTER.exists():
                VENV_POINTER.unlink()
        except OSError:
            pass

    def execute(self):
        mode = "checking only (--check), nothing is changed" if self.options.check else "check and install"
        print(self.paint("%s - dependency checker and installer" % APP, "1"))
        print("Project folder: %s\nMode: %s" % (ROOT, mode))
        if not (self.check_system() and self.check_python()):
            return self.summary()
        self.check_disk()
        self.check_windows_paths()
        if self.ensure_venv():
            self.remember_venv()
            if self.ensure_packages() and self.test_qt():
                self.test_app()
                if self.options.shortcut and not self.options.check:
                    self.create_shortcuts()
        return self.summary()

    def summary(self):
        self.section("Summary")
        problems = self.failures
        warnings = [item for item in self.items if item[0] == WARN]
        if problems:
            print(self.paint("%d problem(s) need attention:" % len(problems), _COLORS[FAIL]))
            for _, title, _ in problems:
                print("  - " + title)
            if self.options.check:
                print("\nRun %s to fix what can be fixed automatically." %
                      ("install.bat" if IS_WINDOWS else "./install.sh"))
            return 1
        if self.options.check:
            print(self.paint("Everything %s needs is installed." % APP, _COLORS[OK]))
        else:
            print(self.paint("%s is ready." % APP, _COLORS[OK]))
        if warnings:
            print("(%d warning(s) above - worth a look, but the app can run.)" % len(warnings))
        runner = "run.bat" if IS_WINDOWS else "./run.sh"
        print("\nStart it with:               %s%s" % (runner, "   (or double-click run.bat)" if IS_WINDOWS else ""))
        print("Explore the sample data:     %s --demo" % runner)
        if not self.options.shortcut and not self.options.check and (IS_WINDOWS or IS_LINUX):
            installer = "install.bat" if IS_WINDOWS else "./install.sh"
            print("Add a menu/desktop shortcut: %s --shortcut" % installer)
        return 0


def remove_tree(path):
    """Delete a folder, including read-only files (common on Windows)."""
    def make_writable(func, target, _info):
        try:
            os.chmod(target, stat.S_IWRITE)
            func(target)
        except OSError:
            pass

    if sys.version_info >= (3, 12):
        shutil.rmtree(str(path), onexc=make_writable)
    else:
        shutil.rmtree(str(path), onerror=make_writable)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        prog="install_deps.py",
        description="Check and install everything %s needs (Windows and Linux)." % APP,
    )
    parser.add_argument("--check", action="store_true", help="only report; change nothing (exit code 1 if "
                                                             "something is missing)")
    parser.add_argument("-y", "--yes", action="store_true", help="do not ask before installing")
    parser.add_argument("--dev", action="store_true", help="also install the test tools (pytest)")
    parser.add_argument("--recreate", action="store_true", help="delete and recreate the virtual environment")
    parser.add_argument("--shortcut", action="store_true",
                        help="create Start menu/desktop shortcuts (Windows) or an applications-menu entry (Linux)")
    parser.add_argument("--venv", metavar="PATH", help="where to create the virtual environment "
                                                       "(default: .venv in the project folder)")
    parser.add_argument("--no-system", action="store_true", help="never install system packages (Linux)")
    parser.add_argument("--no-pause", action="store_true", help=argparse.SUPPRESS)  # used by install.bat
    return parser.parse_args(argv)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    options = parse_args(argv)
    try:
        return Installer(options).execute()
    except KeyboardInterrupt:
        print("\nStopped.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
