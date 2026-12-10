"""Right-hand panel: everything about the selected number plus quick actions."""
from __future__ import annotations

import html
from typing import Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..models import Entry, Event, Status, format_timestamp
from . import theme
from .widgets import PillBar, muted_label

ACTION_BUTTONS = ("edit", "forward", "separate", "reserve", "assign", "release", "move", "delete")


def _esc(value: object) -> str:
    return html.escape(str(value))


class DetailPanel(QWidget):
    """Shows the selected entry. Links emit ``linkActivated`` with
    ``"reveal"``, ``"history"`` or ``"entry:<id>"``."""

    linkActivated = Signal(str)

    def __init__(self, actions: Dict[str, QAction], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setMinimumWidth(300)
        self._stack = QStackedWidget()

        placeholder = QWidget()
        placeholder_layout = QVBoxLayout(placeholder)
        hint = muted_label("Select a number to see its details.\n\nDouble-click a row (or press Enter) to edit it.")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        placeholder_layout.addStretch(1)
        placeholder_layout.addWidget(hint)
        placeholder_layout.addStretch(2)

        content = QWidget()
        self.number = QLabel()
        font = self.number.font()
        font.setPointSizeF(max(font.pointSizeF(), 9) * 1.6)
        font.setBold(True)
        self.number.setFont(font)
        self.number.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.subtitle = muted_label()
        self.pills = PillBar()
        self.body = QLabel()
        self.body.setWordWrap(True)
        self.body.setTextFormat(Qt.TextFormat.RichText)
        self.body.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.body.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.body.setOpenExternalLinks(False)
        self.body.linkActivated.connect(self._on_link)
        self.body.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

        inner = QWidget()
        inner_layout = QVBoxLayout(inner)
        inner_layout.setContentsMargins(4, 4, 8, 4)
        inner_layout.addWidget(self.number)
        inner_layout.addWidget(self.subtitle)
        inner_layout.addSpacing(4)
        inner_layout.addWidget(self.pills)
        inner_layout.addWidget(self.body)
        inner_layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(inner)

        buttons = QGridLayout()
        buttons.setSpacing(4)
        for position, key in enumerate(ACTION_BUTTONS):
            button = QToolButton()
            button.setDefaultAction(actions[key])
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            buttons.addWidget(button, position // 2, position % 2)

        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.addWidget(scroll, 1)
        content_layout.addLayout(buttons)

        self._stack.addWidget(placeholder)
        self._stack.addWidget(content)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 4, 4)
        layout.addWidget(self._stack)

    def _on_link(self, link: str) -> None:
        self.linkActivated.emit(link)

    # ------------------------------------------------------------------ #
    def set_entry(self, entry: Optional[Entry], *, history: Sequence[Event] = (),
                  forward_target: Optional[Entry] = None, forwarded_from: Sequence[Entry] = ()) -> None:
        if entry is None:
            self._stack.setCurrentIndex(0)
            return
        self._stack.setCurrentIndex(1)
        self.number.setText(entry.number)
        self.subtitle.setText(entry.number_type.label)
        self.pills.set_pills(theme.status_pills(entry))
        self.body.setText(self._html(entry, history, forward_target, forwarded_from))

    def _html(self, e: Entry, history: Sequence[Event], forward_target: Optional[Entry],
              forwarded_from: Sequence[Entry]) -> str:
        muted = theme.muted_color().name()
        blocks: List[str] = []

        def section(title: str, rows: Sequence[Tuple[str, str]] = (), text: str = "") -> None:
            parts = [f'<p style="margin-top:14px; margin-bottom:3px; color:{muted}; font-size:small;">'
                     f"<b>{_esc(title.upper())}</b></p>"]
            if text:
                parts.append(f'<p style="margin:0;">{text}</p>')
            if rows:
                parts.append('<table cellspacing="0" cellpadding="1">')
                for label, value in rows:
                    parts.append(f'<tr><td style="color:{muted}; padding-right:10px;">{_esc(label)}</td>'
                                 f"<td>{value}</td></tr>")
                parts.append("</table>")
            blocks.append("".join(parts))

        # -- who / status -----------------------------------------------------
        person_rows: List[Tuple[str, str]] = []
        if e.user_name:
            person_rows.append(("Name", f"<b>{_esc(e.user_name)}</b>"))
        if e.position:
            person_rows.append(("Position", _esc(e.position)))
        if e.department:
            person_rows.append(("Department", _esc(e.department)))
        if e.user_email:
            person_rows.append(("Email", f'<a href="mailto:{_esc(e.user_email)}">{_esc(e.user_email)}</a>'))
        if e.user_phone:
            person_rows.append(("Mobile / alt.", _esc(e.user_phone)))
        if e.employee_id:
            person_rows.append(("Employee ID", _esc(e.employee_id)))

        if e.status is Status.ACTIVE:
            section("Assigned user", person_rows)
        elif e.status is Status.SEPARATED:
            section("Former user (separated)", person_rows)
            rows = [("Effective", _esc(e.separated_on))]
            if e.separation_ticket:
                rows.append(("Ticket", _esc(e.separation_ticket)))
            if e.separation_note:
                rows.append(("Reason", _esc(e.separation_note).replace("\n", "<br/>")))
            section("Separation", rows)
        elif e.status is Status.RESERVED:
            rows = [("For", _esc(e.reserved_for or "—"))]
            if e.reserved_until:
                rows.append(("Until", _esc(e.reserved_until)))
            section("Reservation", rows + [r for r in person_rows if r[0] != "Name"])
            if e.user_name:
                section("Intended user", [r for r in person_rows if r[0] in ("Name", "Email", "Mobile / alt.")])
        else:
            section("Availability", person_rows, text="Spare number – not assigned or reserved.")

        # -- location ---------------------------------------------------------
        if e.location_path:
            section("Location", text=f"{_esc(e.location_path)}<br/>"
                                     f'<a href="reveal">Show in location tree</a>')
        else:
            section("Location", text=f'<span style="color:{muted};">Unplaced – no campus/building/room.</span>'
                                     f' <a href="reveal">Show</a>')

        # -- routing ----------------------------------------------------------
        if e.is_forwarded:
            target = _esc(e.forward_target)
            if forward_target is not None and forward_target.id != e.id:
                who = forward_target.user_name or forward_target.reserved_for or forward_target.position
                target = f'<a href="entry:{forward_target.id}">{target}</a>' + (f" ({_esc(who)})" if who else "")
            routing = [("Forwarded to", target),
                       ("Type", _esc(e.forward_type.label)),
                       ("When", _esc(e.forward_condition.label))]
        else:
            routing = [("Forwarding", f'<span style="color:{muted};">Not forwarded</span>')]
        if forwarded_from:
            links = ", ".join(f'<a href="entry:{src.id}">{_esc(src.number)}</a>'
                              + (f" ({_esc(src.user_name)})" if src.user_name else "") for src in forwarded_from)
            routing.append(("Calls from", links))
        section("Routing", routing)

        # -- tickets & history ----------------------------------------------
        ticket_rows = [("Current", _esc(e.ticket_number) if e.ticket_number else "—")]
        others = [t for t in e.past_tickets if t != e.ticket_number]
        if others:
            ticket_rows.append(("History", _esc(", ".join(others))))
        section("Tickets", ticket_rows)

        if e.past_users:
            section("Previous users", text=_esc(", ".join(e.past_users)))
        if e.notes:
            section("Notes", text=_esc(e.notes).replace("\n", "<br/>"))

        if history:
            lines = []
            for event in history:
                ticket = f' <span style="color:{muted};">[{_esc(event.ticket_number)}]</span>' \
                    if event.ticket_number else ""
                lines.append(f'<span style="color:{muted};">{_esc(event.local_time("%Y-%m-%d"))}</span> '
                             f"<b>{_esc(event.action_label)}</b> – {_esc(event.summary)}{ticket}")
            section("Recent activity", text="<br/>".join(lines) + '<br/><a href="history">Full history…</a>')
        blocks.append(f'<p style="margin-top:14px; color:{muted}; font-size:small;">'
                      f"Created {_esc(format_timestamp(e.created_at))} · "
                      f"updated {_esc(format_timestamp(e.updated_at))}</p>")
        return "".join(blocks)
