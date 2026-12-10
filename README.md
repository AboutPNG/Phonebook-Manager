# Phonebook Manager

A desktop application for managing an organization's phone numbers (extensions, direct lines and DIDs).
Each number is filed under **Campus › Building › Room/Office** and has a lifecycle: active, separated,
reserved or available. Each number also keeps its call-forwarding settings, ticket numbers and a full change history.

Built with Python, Qt for Python (PySide6) and SQLite. It runs on **Windows** and **Linux**, and on macOS too.
Everything is stored in one local database file.

![Main window: the location tree, the numbers in Science Hall › Room 212 and the details of a separated, forwarded number](docs/screenshots/main-window.png)

- **Location tree**: browse Campus › Building › Room/Office, see and add the numbers of the selected location,
  and drag numbers onto another location to move them.
- **Add Entry with auto-placement**: type a campus, building and room. Locations that don't exist yet are created and
  the entry is filed under them.
- **Live search**: results update as you type. It searches numbers, people, positions, departments, campuses,
  buildings, rooms, ticket numbers (also past ones), status, forwarding and reservation details.
- **Number lifecycle**: *Separate* a former employee without losing the number, location, position, department or
  ticket history. You can also *Reserve* a number for an upcoming hire, department or location, *Assign* it to someone,
  or *Mark available*.
- **Forwarding**: any number, in any status, can forward to another number, a department queue or hunt group,
  voicemail or an external number. You choose when it forwards: always, when busy, when unanswered, or both.
- **History**: every change is logged with the date, the Windows/Linux user who made it and the ticket number.
- **CSV import/export**, database backup, and a separate **demo phonebook** with sample data.
- **Dependency checker and installer** for Windows (`install.bat`) and Linux (`install.sh`).

---

## Contents

- [Quick start](#quick-start)
- [The dependency checker and installer](#the-dependency-checker-and-installer)
- [Try it with the sample data](#try-it-with-the-sample-data)
- [Using Phonebook Manager](#using-phonebook-manager)
- [Where the data is stored](#where-the-data-is-stored)
- [Project structure](#project-structure)
- [Running the tests](#running-the-tests)
- [Troubleshooting](#troubleshooting)

---

## Quick start

### Windows 10 / 11

1. Unzip the folder to a short path, for example `C:\PhonebookManager`.
2. Double-click **`install.bat`**. It checks everything and installs what is missing:
   - a 64-bit **Python 3.9 or newer**. If there is none, it offers to install Python 3.13 with `winget` (for your
     user only, no administrator rights needed). If winget isn't available, or you'd rather not use it, it tells you
     how to install Python from python.org.
   - a private virtual environment (`.venv` in the folder) with **Qt for Python** (about 100 MB download)
   - the Microsoft Visual C++ runtime, but only if Qt cannot start without it
   - a test start of Qt and of the app
3. Double-click **`run.bat`** to start Phonebook Manager. To explore the sample data first, run `run.bat --demo` from a
   command prompt in the folder.

Optional: `install.bat --shortcut` adds Start menu and desktop shortcuts.

### Linux

```bash
cd phonebook-manager
./install.sh
```

`install.sh` makes sure Python 3.9+ is installed and offers to install it with apt, dnf, zypper or pacman. It then
creates the virtual environment, installs Qt for Python and **finds the system libraries Qt needs to open windows**
(X11/xcb, OpenGL, fonts). It offers to install any that are missing with your package manager, which asks for your
sudo password. Then start the app:

```bash
./run.sh            # your phonebook
./run.sh --demo     # the demo phonebook with sample data
```

Optional: `./install.sh --shortcut` adds Phonebook Manager (and a "demo phonebook" action) to your applications menu.

Tested on Ubuntu 24.04. It should also work on Debian 11+, Ubuntu 20.04+, Fedora, RHEL/Rocky/Alma 8+, openSUSE and
Arch: any 64-bit x86 or ARM system with glibc 2.28 or newer.

### macOS

`./install.sh` and `./run.sh` work as on Linux, using Python from python.org or Homebrew (`brew install python`).

### Manual setup (any system)

If you prefer to do it yourself, on Linux/macOS:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m phonebook --demo
```

On Windows (Command Prompt):

```bat
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m phonebook --demo
```

On Linux, Qt also needs a few system libraries. `./install.sh --check` lists any that are missing.

### Command-line options

```
run.bat / ./run.sh [--db PATH] [--demo] [--reset-demo] [--version]

  --db PATH      open (or create) this database file
  --demo         open the demo phonebook with sample data (kept in its own database)
  --reset-demo   recreate the demo phonebook with fresh sample data
```

Without `--db`, the app opens `$PHONEBOOK_DB` if that environment variable is set. Otherwise it opens the database you
used last, or else the default database in your user profile (see [Where the data is stored](#where-the-data-is-stored)).

---

## The dependency checker and installer

`install.bat` (Windows) and `install.sh` (Linux/macOS) only make sure a suitable Python exists. They then run
**`tools/install_deps.py`**, which does the checking and installing. It uses only the Python standard library.

| Checks | If something is missing or wrong |
|---|---|
| Operating system, 64-bit x86-64/ARM64, glibc version (Linux) | explains what is supported |
| 64-bit Python ≥ 3.9 with `sqlite3` and `venv` | `install.bat`: winget; `install.sh`: apt/dnf/zypper/pacman/Homebrew; Debian/Ubuntu: installs `python3.X-venv` if needed |
| Free disk space (≈ 700 MB) | warning |
| Windows: path length of the install folder | warning with three fixes (short folder, `--venv`, long paths) |
| Virtual environment `.venv` | created; recreated if broken (e.g. after moving the folder) |
| Python packages from `requirements.txt` (PySide6) | installed with pip (pip is updated first if it is old); common pip errors (no network/proxy, certificates, disk full, path too long, no wheel for this system) are explained in plain words |
| Linux: Qt's system libraries | found with `ldd`, mapped to package names and installed with apt/dnf/yum/zypper/pacman after asking |
| Linux: fonts | installs DejaVu fonts if there are none |
| Windows: Visual C++ runtime | installed with winget if Qt cannot load without it |
| Qt start without a screen, then a test window on the screen | reports the error with a hint |
| The app itself (`python -m phonebook --version`) | reports the error |

Options (the same for `install.bat`, `install.sh` and `tools/install_deps.py`):

| Option | Meaning |
|---|---|
| `--check` | only report. Nothing is changed. Exit code 0 = ready to run, 1 = something needs attention |
| `-y`, `--yes` | install without asking (unattended installs) |
| `--shortcut` | Start menu + desktop shortcuts (Windows) or an applications-menu entry (Linux) |
| `--dev` | also install the test tools (pytest) |
| `--recreate` | delete and recreate the virtual environment |
| `--venv PATH` | put the virtual environment somewhere else, e.g. `--venv C:\pbm-venv`. It is remembered for `run.bat`/`run.sh` |
| `--no-system` | never install system packages, only print the command to do it (Linux) |

Running it again is safe: it only fixes what is missing. On Linux, run it as your normal user, not with sudo. It
asks for the password only when it installs system packages.

Example: `./install.sh --check` on a Linux machine where one library is missing, then the fix:

```
== Test start ==
[ FAIL] Missing system libraries for Qt: libxcb-cursor.so.0
        Install them with:
          sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends libxcb-cursor0
...
$ ./install.sh
...
== Test start ==
Install libxcb-cursor0 for Qt's window system using apt? (asks for your password) [Y/n]
...
[FIXED] Installed system libraries for Qt: libxcb-cursor0
[  OK ] Qt 6.12.1 works (PySide6 6.12.1, SQLite 3.53.1)
[  OK ] 52 font families available
[  OK ] A test window opened on the screen (Qt platform: xcb)
[  OK ] Phonebook Manager starts (Phonebook Manager 1.0.0)

== Summary ==
Phonebook Manager is ready.

Start it with:               ./run.sh
Explore the sample data:     ./run.sh --demo
Add a menu/desktop shortcut: ./install.sh --shortcut
```

`run.bat` and `run.sh` run the installer automatically the first time if the app isn't installed yet.

---

## Try it with the sample data

Start the demo phonebook with `run.bat --demo` or `./run.sh --demo`. You can also use *File › Open Demo Phonebook*.
It is a separate database, so nothing you do there touches your own phonebook. *Reset Demo Data* in the yellow banner
starts it over.

The sample organization has 46 numbers on three campuses (North Campus, South Campus and Downtown Center). It also has
two numbers that are not placed at a location yet. All names, numbers and tickets are made up.

**Location browsing**

- Open *North Campus › Science Hall › Room 212*. **2212** belongs to Daniel Okafor, who has left. The number keeps his
  name, position, department, room and tickets, and forwards to the department office (555) 201-2200.
- *Science Hall › Lab 232* and *Operations Center › Training Room* are empty locations, ready for new numbers.
- *Unplaced numbers* holds two DIDs that have no location yet.

**Live search**: type into the search box (Ctrl+F) and watch the list update:

| Type | Finds |
|---|---|
| `okafor` | 2212 (Daniel Okafor) |
| `2200` or `201-22` | digits match inside formatted numbers: (555) 201-2200, and 2212, which forwards there |
| `"science hall"` | the 7 numbers in Science Hall |
| `REQ-11502` | 3120 and 3121, both reserved under that ticket |
| `HR-OFF-1984` | 2002: an old separation ticket from the number's history |
| `was:williams` | 2002: Noah Williams left, and the number now belongs to Marcus Chen |
| `hunt group` | main lines and the numbers that forward to a hunt group |
| `former` or `status:separated` | the 4 former employees |
| `dept:finance status:active` | the 3 active numbers of Finance |
| `is:forwarded campus:downtown` | forwarded numbers at Downtown Center |
| `spring term` | 4412, reserved for a marketing intern |
| `-active` | everything that is *not* active |

**Forwarding**

- **(555) 202-3000** IT Service Desk forwards to a department queue (hunt group 3900).
- **(555) 201-2300** Library Circulation Desk forwards to voicemail when unanswered.
- **(555) 203-4420** (the CFO) forwards to an external mobile when unanswered.
- **4402** (separated) forwards to the Finance Director at 4400. Select **4400**: its details list *Calls from 4402*.

**Reservation**

- **2215** is reserved for an upcoming Research Assistant until 2027-01-31.
- **3120** and **3121** are reserved for an IT expansion.
- **(555) 203-4500** is an unplaced DID reserved for a future Admissions call center, and already forwards to the
  counselors.
- Try it yourself: select **3199** (available) and choose **Reserve**.

**Employee separation**

- **3302** Victor Petrov retired. **3012** Ethan Wright's contract ended, and his calls go to the IT queue.
- **2002** shows a full cycle: Noah Williams was separated and the number was reassigned to Marcus Chen. Press Ctrl+H
  to see the history.
- Try it yourself: select **2210** Grace Kim and choose **Separate**. Set the date, ticket and reason, and forward her
  calls if you like. Then choose **Assign** to give the number to a new hire, or click **Reinstate Grace** in that
  dialog to bring her back.

---

## Using Phonebook Manager

### Browse by location

The tree on the left shows **All locations › Campus › Building › Room/Office** with the number of entries under each
node. Selecting a node lists every number at that location and below it. The status chips above the list (All, Active,
Separated, Reserved, Available, Forwarded) show counts and filter the list. Hover over a node for a summary.

- **Add number here** (or right-click a location › *Add Number in …*) opens Add Entry with that location filled in.
- Right-click to create a campus, building or room/office, rename a location (F2), or delete an empty one.
- **Drag numbers** from the list onto a location in the tree to move them. You can enter a move ticket.

### Add numbers: auto-placement

**Add Entry** (Ctrl+N) opens the form filled in with the selected location. Type any campus, building and room/office.
Existing names are suggested as you type. When a name is new, the form says so, for example *New room/office “Room 216”
will be created automatically*. After saving, the new entry is selected in its place in the tree. **Save & Add
Another** keeps the location for the next number.

![Add Entry: Room 216 does not exist yet and will be created under North Campus › Science Hall](docs/screenshots/add-entry.png)

Names are matched regardless of capitalization, so `science hall` files the entry under the existing *Science Hall*.
A location can be partial (campus only, or campus and building) or empty. Entries without a location appear under
*Unplaced numbers*.

The rules are deliberately few:

- The number is required. Numbers are compared by their digits, so `2210` and `x2210` count as the same number,
  while a full DID such as `(555) 201-2210` is a different one.
- An active number needs a user, and a separated number needs the former user's name. Reserved and available numbers
  need neither.
- A room needs a building, and a building needs a campus.
- A forwarded number needs a destination (except voicemail), and a number can't forward to itself.

### Live search

The search box filters the list **while you type**; there is no Search button. It looks at the phone number, user,
email, mobile, employee ID, position, department, campus, building, room, current and past tickets, status, forwarding
destination, reservation and separation details, and notes.

![Live search: “hunt group” finds main lines and every number forwarded to a hunt group](docs/screenshots/live-search.png)

| Syntax | Meaning |
|---|---|
| `grace chem` | every word must match the start of a word somewhere in the entry |
| `2012200`, `201-22` | 3+ digits also match anywhere inside phone numbers, however they are formatted |
| `"tower b"` | quotes keep a phrase together |
| `dept:`, `room:`, `building:`, `campus:`, `user:`, `title:`, `ticket:`, `email:`, `emp:`, `notes:`, `reserved:`, `fwd:`, `type:` | search one field only, e.g. `ticket:REQ-114` or `room:212` |
| `status:reserved`, `is:separated`, `is:forwarded`, `is:available` | filter by status / forwarding |
| `was:name` | current **or previous** holders of a number |
| `-word` | exclude matches, e.g. `dept:finance -status:active` |

The search covers the location selected in the tree. Select *All locations*, or click *Search all locations* when
nothing matches, to search everywhere. In the search box, **↓** or **Enter** moves into the list and **Esc** clears the
search. The **?** button next to the box shows these tips.

### Status rules and lifecycle actions

| Status | Meaning |
|---|---|
| **Active** | assigned to a current user at a location |
| **Separated** | the user has left. The number, location, position, department and ticket history are kept, and the separation date, ticket and reason are recorded |
| **Reserved** | held for future use: an upcoming hire, a department and/or a location, optionally until a date |
| **Available** | a spare number, not assigned or reserved |
| **Forwarded** | not a status but a flag: a number in any status can forward its calls |

Select a number and use the toolbar, the buttons under its details or the right-click menu:

- **Separate** (active numbers): marks the user as a former employee. Nothing is deleted: the number, room, building,
  campus, position, department and tickets stay. The dialog records the effective date, separation ticket and reason.
  It can also remove the person's email and mobile (name and employee ID stay) and forward the calls, for example to
  the manager or a department queue.

  ![The Separate dialog](docs/screenshots/separate-dialog.png)
- **Reserve**: what it is reserved for, an optional "until" date, department, ticket and the location where the number
  will be used. The previous user can be cleared, and stays in the history.

  ![The Reserve dialog](docs/screenshots/reserve-dialog.png)
- **Assign / Reassign**: gives the number to a person: a new hire, the person it was reserved for, or the separated
  employee (**Reinstate**). It offers to stop forwarding.
- **Mark available**: puts the number back in the pool of spare numbers.
- **Forwarding** (Ctrl+Shift+F): destination, type (internal number, department queue/hunt group, voicemail,
  external number, other) and when (always, when busy, when unanswered, when busy or unanswered). Untick to stop
  forwarding. The details panel links internal destinations and lists the numbers that forward *to* the selected one.

  ![The Forwarding dialog](docs/screenshots/forward-dialog.png)
- **Move** (Ctrl+M): new campus/building/room, with a move ticket.
- **History** (Ctrl+H): every change of the number, with date, Windows/Linux user, ticket and note.

The **Reserved** chip lists all reserved numbers, in the whole organization or in the selected location:

![All reserved numbers](docs/screenshots/reserved-numbers.png)

### Editing

Double-click a number, press **Enter** or **Ctrl+E** to edit all of its fields in one form. That includes the
status (Active / Separated / Reserved / Available), the status details, forwarding and notes. The form shows the
number's history on a second tab. If something is wrong, such as a duplicate number or a missing name for an active
number, the form explains it above the buttons and puts the cursor in the field to fix.

### Departments

*Location › Departments…* lists all departments with their number of entries. You can rename one, merge two (e.g. a
misspelling into the right name), delete an unused one, or show its numbers.

### Import and export (CSV)

- *File › Export All to CSV…* and *Export Current View to CSV…* save all entries, or only what the list shows, as
  CSV (UTF-8, opens in Excel). The columns are
  Number, Number Type, Status, User, Email, Mobile / Alt Phone, Employee ID, Position, Department, Campus, Building,
  Room / Office, Ticket #, Reserved For, Reserved Until, Separated On, Separation Ticket, Separation Note, Forwarding,
  Forward Type, Forward To, Forward When and Notes.
- *File › Import CSV…* reads such a file, or any CSV with a *Number* column. Common other headings also work, such as
  *Phone*, *Extension*, *Name*, *Title*, *Dept*, *Room* or *Ticket*. Before anything changes, it shows how many
  numbers will be added and how many updated. Rows with problems are listed with their line numbers and skipped.
  Existing entries are matched by number, and only the columns in the file are changed on them. Missing locations
  and departments are created. If anything fails while saving, nothing is imported.

### Keyboard shortcuts

| Key | Action | Key | Action |
|---|---|---|---|
| Ctrl+N | Add Entry | Ctrl+F | Search |
| Enter / Ctrl+E | Edit | Esc (in search) | Clear search, then status filter |
| Ctrl+Shift+F | Forwarding | Ctrl+L | Show the number in the tree |
| Ctrl+M | Move | Ctrl+C | Copy the number |
| Ctrl+H | History | F2 | Rename location |
| Delete | Delete entry (asks first) | F5 | Refresh |
| Ctrl+O | Open database | F1 | Quick guide |

---

## Where the data is stored

| | Default database |
|---|---|
| Windows | `%APPDATA%\PhonebookManager\phonebook.db` |
| Linux | `~/.local/share/phonebook-manager/phonebook.db` (or `$XDG_DATA_HOME/phonebook-manager`) |
| macOS | `~/Library/Application Support/PhonebookManager/phonebook.db` |

The demo phonebook is `demo-phonebook.db` in the same folder. *File › Show Database in Folder* opens the folder. Use
*File › New Database…* or *Open Database…* to work with other files. The app reopens the last one next time.

- **Backups**: *File › Back Up Database…* writes a consistent copy, even while the app is open. Or copy the `.db` file
  while the app is closed.
- The database is a single SQLite file and changes are saved immediately. It is meant for one administrator at a
  time. If several people open the same file on a network share, each window shows the others' changes after
  **Refresh (F5)**, and the last save of an entry wins.
- The format is versioned. Newer versions of the app upgrade older databases automatically, and older versions refuse
  to open files from newer ones.

---

## Project structure

```
phonebook-manager/
├── install.bat / install.sh     dependency checker + installer (finds or installs Python, then runs tools/install_deps.py)
├── run.bat / run.sh             start the app (runs the installer first if needed)
├── tools/install_deps.py        the checker/installer itself (standard library only)
├── requirements.txt             PySide6-Essentials (Qt for Python)
├── requirements-dev.txt         + pytest
├── pyproject.toml               package metadata (pip install . gives a `phonebook-manager` command)
├── assets/                      app icon (.png, .ico)
├── docs/screenshots/
├── phonebook/
│   ├── models.py                Entry, statuses, forwarding, locations (no Qt, no SQL)
│   ├── database.py              SQLite connection, schema and migrations, backup
│   ├── repository.py            SQL queries
│   ├── service.py               all business rules: validation, lifecycle actions, history, locations
│   ├── search.py                live-search query parser and matcher
│   ├── csv_io.py                CSV export and two-step import
│   ├── seed.py                  sample data
│   ├── paths.py                 per-OS data folders
│   ├── app.py, __main__.py      startup (python -m phonebook)
│   └── ui/                      Qt interface
│       ├── main_window.py       window, menus, toolbar, search, chips, workflows
│       ├── location_tree.py     Campus › Building › Room tree (with drag and drop)
│       ├── entry_table.py       list of numbers
│       ├── detail_panel.py      details of the selected number
│       ├── entry_dialog.py      add/edit form, history
│       ├── action_dialogs.py    Separate, Reserve, Assign, Forwarding, Move, locations, departments
│       ├── widgets.py, theme.py, icons.py
└── tests/                       pytest suite (core, search, CSV, GUI, installer)
```

The Qt interface only calls `PhonebookService`. The core layers (models, database, service, search, CSV) don't use Qt
and are tested on their own.

---

## Running the tests

```bash
./install.sh --dev                       # Windows: install.bat --dev
.venv/bin/python -m pytest               # Windows: .venv\Scripts\python -m pytest
```

The GUI tests run without a screen (Qt's offscreen mode).

---

## Troubleshooting

**Linux: "Could not load the Qt platform plugin xcb"**: a system library is missing. Run `./install.sh`, which finds
and installs it. To see which libraries are missing without changing anything, run `./install.sh --check`.

**Linux, Wayland**: Qt picks Wayland or X11 automatically. To force X11, start the app with
`QT_QPA_PLATFORM=xcb ./run.sh`.

**Windows: the install fails with "path too long" / WinError 206**: Windows limits paths to 260 characters. Move the
folder to a short path such as `C:\PhonebookManager`, or run `install.bat --venv C:\pbm-venv`. You can also enable long
paths once (as administrator):
`reg add HKLM\SYSTEM\CurrentControlSet\Control\FileSystem /v LongPathsEnabled /t REG_DWORD /d 1 /f`.

**Behind a proxy**: set `HTTPS_PROXY=http://proxy.example.com:8080` before running the installer. If the proxy
inspects HTTPS, also give pip your company's CA certificate:
`.venv\Scripts\python -m pip config set global.cert C:\path\to\company-ca.pem`.

**"pip found no Qt for Python build for this system"**: Qt for Python needs 64-bit Python 3.9 or newer on x86-64 or
ARM64, and on Linux glibc 2.28 or newer. Python 3.9 gets Qt 6.10, while 3.10+ gets the newest Qt. 32-bit Python,
Alpine/musl Linux and very old distributions are not supported.

**Nothing happens when starting from `run.bat`**: run `install.bat --check`, or start the app with
`.venv\Scripts\python -m phonebook` in a command prompt to see any error messages.

**Start over**: `install.bat --recreate` or `./install.sh --recreate` rebuilds the virtual environment. Your data is
not affected, because it is stored in your user profile, not in the program folder.
