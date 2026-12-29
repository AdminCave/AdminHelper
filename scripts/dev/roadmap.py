#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""roadmap.py — the roadmap as a script: tasks/private/ROADMAP.md, read, linted, written.

    python3 scripts/dev/roadmap.py [--file <path>] [--today YYYY-MM-DD] <verb>

    lint                        what does not fit the format
    add --class K --title T --source S [--proof P] [--dedup-key K] [--ledger L]
                                a `neu` row at the end of "Neu"; prints its ID
    status <id> <status> [--note N | --clear-note] [--ledger L] [--pr P]
                                set the status; the row moves to its section;
                                --note replaces the note, without it the note stays;
                                --ledger and --pr fill their columns, also on the same status
    approve <id> [--revoke]     geplant -> freigegeben, or back; the note stays
    show [<id>] [--wip]         one row, the WIP counters, or the overview
    next [--status S] [--exclude-components C …] [--stufe klein|kern|arch]
                                the next row to build; exit 1 when there is none
    zuege [--stufe klein|kern|arch]  the trains: open rows grouped by their ledger, waiting ones
                                first (highest class, then the fullest); exit 1 when none
    sync                        rows in `pr` whose PRs are merged (gh) -> abgeschlossen
    stats [--days N]            tasks/day, wait per state, stale, dedup

The file stays Markdown that Kevin edits by hand. The script understands the
header line and the ten-column table rows (ID | Klasse | Titel | Status |
Quelle / Beweis | Ledger | Hängt ab von | PR | Ablauf | Kevin-min); everything
else — prose, blank lines, a row it cannot read — passes through byte for
byte. "Als Nächstes" is the script's: every write rewrites it from the rows
(what is in progress, the next waiting train of each stage, the open REL rows,
the blocked rows that wait on Kevin); nobody keeps it by hand.

The file is --file, else $AH_ROADMAP, else tasks/private/ROADMAP.md. Tests
always name a fixture: the real file is Kevin's. --today pins the date that
expiry (ALT) is computed against, so a test does not depend on the calendar.

lint reports, one line per finding with the row's ID and line: duplicate IDs,
unknown statuses (the aliases `geparkt` and `erledigt` by name), rows in the
section their status does not belong in, rows without exactly ten columns, a
Dedup-Key two open rows share, and a WIP header the rows do not add up to.

Every write runs under flock on <file>.lock, saves <file>.bak first, checks
that the row count moved by exactly what the verb meant (else the .bak goes
back), rewrites the header (`Stand: <today> · WIP: …`), and commits the file
alone in its own repository — locally, never pushed, only where the file's
directory is the root of that repository, and never in this public one. A file changed in the last 5 s by anyone but roadmap.py (the mtime
differs from the one the lock file remembers) is refused: an editor may hold
it. The ID is the highest R-nnnn of all rows plus one — or of all IDs this
lock file has seen issued, so an ID a hand edit took out does not come back. A closed row
(abgeschlossen, abgelehnt) carries the day it closed; more than 7 days later
the next write drops it from the file (the private git keeps it), unless an
open row names it under "Hängt ab von": that one moves to the top of "Archiv".

next picks by class (SEC > REG > REL > BUG > FEAT > REF > IDEE), then by the
order of the rows (Kevin's), and skips a row whose "Hängt ab von" names an
R-ID that is not abgeschlossen, or that touches an excluded component (the
`Komponente:` lines of its ledger — in the tree and on every local and remote
branch, since a planned ledger lives on its branch until the merge; next never
fetches, its caller does — and the component of a full Dedup-Key). sync
closes only rows in `pr` and reports any other row whose PRs are merged: it
never skips a status. It prints the push of the private repository and never
runs it.

A status follows only from the ones TRANSITIONS names (exit 2 otherwise).
Setting a row's own status again is always allowed: it files a row left in
the wrong section into its own, and turns an alias into the real word.

Exit codes: 0 ok · 1 lint findings · 2 usage (no such file, bad arguments) ·
4 an open row already carries the Dedup-Key
(recorded as an empty commit `roadmap: dedup <key> -> R-nnnn`, for stats) ·
5 the file was just changed by hand · 6 the row count came out wrong (restored) ·
74 gh could not list the merged PRs (sync). next: 1 when no row is ready.
"""

from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass

ROOT = pathlib.Path(__file__).resolve().parents[2]
DEFAULT_FILE = ROOT / "tasks" / "private" / "ROADMAP.md"

NCOLS = 10
ID, KLASSE, TITEL, STATUS, QUELLE, LEDGER, DEPENDS, PR, ABLAUF, KEVIN_MIN = range(NCOLS)
COLUMNS = (
    "ID",
    "Klasse",
    "Titel",
    "Status",
    "Quelle / Beweis",
    "Ledger",
    "Hängt ab von",
    "PR",
    "Ablauf",
    "Kevin-min",
)
TABLE_HEAD = "| " + " | ".join(COLUMNS) + " |"
TABLE_SEP = "|" + "---|" * NCOLS
CLASSES = ("SEC", "REG", "REL", "BUG", "FEAT", "REF", "IDEE")
CLASS_RANK = {k: i for i, k in enumerate(CLASSES)}
# The order `stats` prints the waits in: the chain first, the ways out after.
STATE_ORDER = (
    "neu",
    "geplant",
    "freigegeben",
    "aktiv",
    "bereit",
    "pr",
    "zurückgestellt",
    "blockiert",
)
# Ablauf of a new row (roadmap document 3.3.2); every other class never expires.
EXPIRY_DAYS = {"IDEE": 60, "REF": 90}
QUIET_SECONDS = 5
KEEP_CLOSED_DAYS = 7

SECTIONS = (
    "Als Nächstes",
    "In Arbeit",
    "Neu",
    "Geplant",
    "Zurückgestellt",
    "Blockiert",
    "Abgeschlossen",
    "Archiv",
)
# Where a row with this status belongs. A closed row may also sit in the
# archive: it moves there by age, not by status, when an open row depends on it.
SECTION_OF = {
    "neu": "Neu",
    "geplant": "Geplant",
    "freigegeben": "Geplant",
    "aktiv": "In Arbeit",
    "bereit": "In Arbeit",
    "pr": "In Arbeit",
    "zurückgestellt": "Zurückgestellt",
    "blockiert": "Blockiert",
    "abgeschlossen": "Abgeschlossen",
    "abgelehnt": "Abgeschlossen",
}
CLOSED = frozenset({"abgeschlossen", "abgelehnt"})
ALIASES = {"geparkt": "zurückgestellt", "erledigt": "abgeschlossen"}
# The header's counters, in the order it prints them. They are shown, not held:
# CLAUDE.md section 2 runs in parallel wherever it can, and `add` takes every new
# row, so no finding waits for a triage to get one (Kevin 2026-10-22).
WIP_CAPS = (("aktiv", 2), ("bereit", 2), ("pr", 3), ("neu", 20))
# Which status may follow which (the Ledger chain of the spec, plus the ways
# out: zurückgestellt, blockiert, abgelehnt). A closed row only turns
# abgelehnt — a throwaway row that must not count as done.
TRANSITIONS = {
    "neu": {"geplant", "zurückgestellt", "blockiert", "abgelehnt"},
    "geplant": {"freigegeben", "aktiv", "zurückgestellt", "blockiert", "abgelehnt"},
    "freigegeben": {"geplant", "aktiv", "zurückgestellt", "blockiert", "abgelehnt"},
    "aktiv": {"bereit", "geplant", "zurückgestellt", "blockiert", "abgelehnt"},
    "bereit": {"pr", "aktiv", "zurückgestellt", "blockiert", "abgelehnt"},
    "pr": {"abgeschlossen", "aktiv", "zurückgestellt", "blockiert", "abgelehnt"},
    "zurückgestellt": {"neu", "geplant", "abgelehnt"},
    "blockiert": {
        "geplant",
        "freigegeben",
        "aktiv",
        "zurückgestellt",
        "abgelehnt",
        "abgeschlossen",
    },
    "abgeschlossen": {"abgelehnt"},
    "abgelehnt": set(),
}

# A cell may carry a pipe only escaped (`\|`); an unescaped one starts a new
# cell, which is exactly how a row ends up with eleven columns.
CELL_SPLIT = re.compile(r"(?<!\\)\|")
SEPARATOR = re.compile(r"^\|(\s*:?-+:?\s*\|)+\s*$")
ROW_ID = re.compile(r"R-\d{4,}")
CLOSED_HEADING = re.compile(r"## Abgeschlossen \(letzte \d+ Tage\)")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
DEDUP = re.compile(r"Dedup-Key:\s*(\S+)")
WIP_FIELD = re.compile(r"\b(aktiv|bereit|pr|neu)\s+(\d+)\s*/\s*\d+")
ALT_FIELD = re.compile(r"\bALT:\s*(\d+)")
# The date half of a wake condition in "Hängt ab von"; the row half is ROW_ID.
WAKE_DATE = re.compile(r"\bab (\d{4}-\d{2}-\d{2})\b")
DEFERRED = "zurückgestellt"


class UsageError(Exception):
    """Exit 2: the call itself is wrong, or the file is not there."""


class Refused(Exception):
    """A write that must not happen; `code` is the exit code."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


class NothingToClose(Exception):
    """sync: no row in `pr` names only merged PRs (any more)."""


class Duplicate(Refused):
    """Exit 4: an open row already carries the Dedup-Key."""

    def __init__(self, key: str, owner: str) -> None:
        super().__init__(4, f"Dedup-Key {key} is already on open row {owner}")
        self.key, self.owner = key, owner


@dataclass
class Row:
    """One table row. `raw` is the line as read; a row nobody changed is
    written back from it, so reading never reformats Kevin's file."""

    cells: list[str]
    raw: str | None = None
    lineno: int = 0

    @property
    def id(self) -> str:
        return self.cells[ID] if self.cells else ""

    @property
    def well_formed(self) -> bool:
        return len(self.cells) == NCOLS

    @property
    def status(self) -> str:
        """The status word; what follows it in the column is a note."""
        words = self.cells[STATUS].split() if len(self.cells) > STATUS else []
        return words[0] if words else ""

    @property
    def state(self) -> str:
        """The status with an alias resolved."""
        return ALIASES.get(self.status, self.status)

    @property
    def is_open(self) -> bool:
        return self.state in SECTION_OF and self.state not in CLOSED

    @property
    def dedup_key(self) -> str | None:
        m = DEDUP.search(self.cells[QUELLE]) if self.well_formed else None
        return m.group(1) if m else None

    def text(self) -> str:
        if self.raw is not None:
            return self.raw
        return "| " + " | ".join(self.cells) + " |"


def cell(value: str) -> str:
    """A value for a new cell: one line, its pipes escaped, never empty."""
    value = " ".join(value.split())
    return CELL_SPLIT.sub(r"\\|", value) or "—"


def split_cells(line: str) -> list[str]:
    parts = CELL_SPLIT.split(line)
    # "| a | b |" -> ["", " a ", " b ", ""]: the outer pipes frame the row.
    if parts and not parts[0].strip():
        parts = parts[1:]
    if parts and not parts[-1].strip():
        parts = parts[:-1]
    return [p.strip() for p in parts]


def note_of(row: Row) -> str | None:
    """The note of the status column without its parentheses; None without one."""
    rest = row.cells[STATUS][len(row.status) :].strip()
    if DATE.match(rest):
        rest = rest[10:].strip()
    if rest.startswith("(") and rest.endswith(")"):
        rest = rest[1:-1].strip()
    return rest or None


def norm_ledger(value: str) -> str:
    """A --ledger value as the column and origin/main name it: ` ./tasks//x.md`
    would pass the merged-ledger check and land beside `tasks/x.md` (R-1314)."""
    value = value.strip()
    return os.path.normpath(value) if value else value


def parse_day(cell: str) -> dt.date | None:
    """The first YYYY-MM-DD in a cell; None when there is none or it is no date."""
    m = DATE.search(cell)
    try:
        return dt.date.fromisoformat(m.group(0)) if m else None
    except ValueError:
        return None


def section_name(heading: str) -> str:
    title = heading[3:].strip()
    for name in SECTIONS:
        if title == name or title.startswith(name + " "):
            return name
    return title


class Roadmap:
    """The file as a list of items: a Row where a table row stood, the line
    itself everywhere else."""

    def __init__(self, text: str) -> None:
        self.ends_with_newline = text.endswith("\n")
        self.issued = 0
        lines = text.split("\n")
        if self.ends_with_newline:
            lines = lines[:-1]
        self.items: list[str | Row] = []
        in_section = False
        for n, line in enumerate(lines, 1):
            if line.startswith("## "):
                in_section = True
            # Every `|` line under a heading is a row: one the parser cannot
            # read becomes a lint finding, never a line silently left out.
            elif in_section and line.startswith("|") and not SEPARATOR.match(line):
                cells = split_cells(line)
                if cells and cells[0] != "ID":  # "ID" heads the column row
                    self.items.append(Row(cells, line, n))
                    continue
            self.items.append(line)

    @classmethod
    def load(cls, path: pathlib.Path) -> Roadmap:
        try:
            return cls(path.read_bytes().decode("utf-8"))
        except FileNotFoundError:
            raise UsageError(f"no such file: {path}") from None

    def render(self) -> str:
        body = "\n".join(i.text() if isinstance(i, Row) else i for i in self.items)
        return body + ("\n" if self.ends_with_newline else "")

    def rows(self) -> list[tuple[str, Row]]:
        """(section, row) in file order. Rows exist only under a heading."""
        out: list[tuple[str, Row]] = []
        section = ""
        for item in self.items:
            if isinstance(item, Row):
                out.append((section, item))
            elif item.startswith("## "):
                section = section_name(item)
        return out

    def header_index(self) -> int | None:
        """The `Stand: … · WIP: …` line above the first section."""
        for i, item in enumerate(self.items):
            if isinstance(item, str):
                if item.startswith("## "):
                    return None
                if item.startswith("Stand:"):
                    return i
        return None

    def section_bounds(self, name: str) -> tuple[int, int]:
        """Item indices [heading, next heading) of the section `name`."""
        start = None
        for i, item in enumerate(self.items):
            if isinstance(item, str) and item.startswith("## "):
                if start is not None:
                    return start, i
                if section_name(item) == name:
                    start = i
        if start is None:
            raise UsageError(f"the roadmap has no '## {name}' section")
        return start, len(self.items)

    def insert_row(self, section: str, row: Row, top: bool = False) -> None:
        """At the end of the section's table (or its top); a section without
        a table gets one right under its heading."""
        start, end = self.section_bounds(section)
        rows = [i for i in range(start, end) if isinstance(self.items[i], Row)]
        seps = [
            i
            for i in range(start, end)
            if isinstance(self.items[i], str) and SEPARATOR.match(self.items[i])
        ]
        if rows:
            at = rows[0] if top else rows[-1] + 1
        elif seps:
            at = seps[0] + 1
        else:
            self.items[start + 1 : start + 1] = [TABLE_HEAD, TABLE_SEP]
            at = start + 3
        self.items.insert(at, row)

    def remove(self, row: Row) -> None:
        """By identity: two rows may look alike (the duplicate IDs lint reports)."""
        del self.items[next(i for i, item in enumerate(self.items) if item is row)]

    def find(self, rid: str) -> tuple[str, Row]:
        """The one well-formed row with this ID, and its section."""
        hits = [(s, r) for s, r in self.rows() if r.id == rid]
        if not hits:
            raise UsageError(f"no row {rid}")
        if len(hits) > 1:
            raise UsageError(f"{rid} is on {len(hits)} rows — fix the IDs by hand first (lint)")
        section, row = hits[0]
        if not row.well_formed:
            raise UsageError(f"{rid} has {len(row.cells)} columns — fix the row by hand first")
        return section, row

    def set_status(
        self,
        rid: str,
        new: str,
        note: str | None,
        today: dt.date,
        ledger: str | None = None,
        pr: str | None = None,
        until: list[str] | None = None,
    ) -> None:
        section, row = self.find(rid)
        old = row.state
        if old not in TRANSITIONS:
            raise UsageError(f"{rid} has the unknown status '{row.status}' — fix it by hand")
        if new != old and new not in TRANSITIONS[old]:
            allowed = ", ".join(sorted(TRANSITIONS[old])) or "nothing"
            raise UsageError(f"{rid}: {old} -> {new} is no transition (from {old}: {allowed})")
        if until:
            row.cells[DEPENDS] = self.wake_cell(rid, row, new, until, today)
            row.raw = None
        if new == DEFERRED and new != old and wake_of(row) == ([], []):
            raise UsageError(
                f"{rid}: zurückgestellt needs a wake condition that can be checked — "
                "--until R-nnnn (the row it waits for) or --until JJJJ-MM-TT"
            )
        if note is None and new != old:
            # The note often carries Kevin's word: a new status keeps it (R-0438).
            # Not out of zurückgestellt or abgelehnt: that note is the reason it
            # was put aside, and a "Kevin JJJJ-MM-TT" in it would pass approve.
            note = "" if old in (DEFERRED, "abgelehnt") else note_of(row)
        if new != old or note is not None:
            # A closed row keeps the day it closed when only its note changes.
            kept = parse_day(row.cells[STATUS]) if new == old else None
            day = f" {(kept or today).isoformat()}" if new in CLOSED else ""
            row.cells[STATUS] = cell(new + day + (f" ({note})" if note else ""))
            row.raw = None
        elif row.status != new:
            # An alias turns into the word; its day and note stay.
            row.cells[STATUS] = new + row.cells[STATUS][len(row.status) :]
            row.raw = None
        if ledger is not None:
            row.cells[LEDGER] = cell(ledger)
            row.raw = None
        if pr is not None:
            row.cells[PR] = cell(pr)
            row.raw = None
        home = SECTION_OF[new]
        # A closed row that only confirms its status may stay in the archive.
        filed = section == home or (new == old and new in CLOSED and section == "Archiv")
        if not filed:
            self.remove(row)
            self.insert_row(home, row, top=home == "Abgeschlossen")

    def wake_cell(self, rid: str, row: Row, new: str, until: list[str], today: dt.date) -> str:
        """ "Hängt ab von" with the wake condition of --until: the rows it names
        so far plus the new ones, and the new date in place of an old one."""
        if new != DEFERRED:
            raise UsageError(f"--until is the wake condition of zurückgestellt, not of {new}")
        ids, dates = wake_of(row)
        new_dates = []
        for value in until:
            if ROW_ID.fullmatch(value):
                if value == rid:
                    raise UsageError(f"{rid} cannot wait for itself")
                self.find(value)
                ids += [value] if value not in ids else []
                continue
            try:
                day = dt.date.fromisoformat(value) if DATE.fullmatch(value) else None
            except ValueError:
                day = None
            if day is None:
                raise UsageError(f"--until takes R-nnnn or JJJJ-MM-TT: {value!r}")
            if day <= today:
                raise UsageError(f"--until {value} is not after today ({today.isoformat()})")
            new_dates.append(day)
        if new_dates:
            dates = [max(new_dates)]
        return ", ".join([*ids, *(f"ab {d.isoformat()}" for d in dates)])

    def due(self, today: dt.date) -> list[tuple[Row, list[str]]]:
        """The zurückgestellt rows whose wake condition holds: every row they
        name is closed, every date reached. With what woke them."""
        rows = [r for _, r in self.rows() if r.well_formed]
        state = {r.id: r.state for r in rows}
        found = []
        for r in rows:
            if r.state != DEFERRED:
                continue
            ids, dates = wake_of(r)
            if (not ids and not dates) or any(state.get(i, "") not in CLOSED | {""} for i in ids):
                continue
            if any(d > today for d in dates):
                continue
            why = [f"{i} {state[i]}" if i in state else f"{i} nicht in der Datei" for i in ids]
            found.append((r, why + [f"{d.isoformat()} erreicht" for d in dates]))
        return found

    def prune(self, today: dt.date) -> int:
        """Closed rows more than KEEP_CLOSED_DAYS past their date leave the
        file; it returns how many. One an open row names under "Hängt ab von"
        stays, at the top of "Archiv" in the order they stood: `next` counts a
        dependency as met only while its row stands abgeschlossen here."""
        rows = self.rows()
        needed = {
            dep
            for _, r in rows
            if r.well_formed and r.is_open
            for dep in ROW_ID.findall(r.cells[DEPENDS])
        }
        gone, kept = [], []
        for section, row in rows:
            day = parse_day(row.cells[STATUS]) if row.well_formed else None
            if row.state in CLOSED and day and (today - day).days > KEEP_CLOSED_DAYS:
                if row.id not in needed:
                    gone.append(row)
                elif section != "Archiv":
                    kept.append(row)
        for row in gone:
            self.remove(row)
        for row in reversed(kept):
            self.remove(row)
            self.insert_row("Archiv", row, top=True)
        for i, item in enumerate(self.items):
            if isinstance(item, str) and CLOSED_HEADING.fullmatch(item):
                self.items[i] = f"## Abgeschlossen (letzte {KEEP_CLOSED_DAYS} Tage)"
        return len(gone)

    def highest(self) -> int:
        """The highest ID number in the rows, or issued before (write() sets it)."""
        nums = [int(r.id[2:]) for _, r in self.rows() if ROW_ID.fullmatch(r.id)]
        return max(nums + [self.issued], default=0)

    def next_id(self) -> str:
        return f"R-{self.highest() + 1:04d}"

    def set_next_up(self, today: dt.date) -> None:
        """ "Als Nächstes" from the rows, between its heading and the next one."""
        try:
            start, end = self.section_bounds("Als Nächstes")
        except UsageError:
            return
        self.items[start + 1 : end] = [*next_up_lines(self, today), ""]

    def set_header(self, today: dt.date) -> None:
        """`Stand: <today> · WIP: …` computed from the rows, above the first section."""
        line = f"Stand: {today.isoformat()} · {wip_text(self.counts(today))}"
        i = self.header_index()
        if i is not None:
            self.items[i] = line
            return
        first = self.items[0] if self.items else ""
        at = 1 if isinstance(first, str) and first.startswith("# ") else 0
        self.items.insert(at, line)

    def counts(self, today: dt.date) -> dict[str, int]:
        """What the header should say: open rows per WIP state, and ALT, the
        open rows whose Ablauf date has passed."""
        counts = {state: 0 for state, _ in WIP_CAPS}
        counts["ALT"] = 0
        for _, row in self.rows():
            if not row.well_formed or not row.is_open:
                continue
            if row.state in counts:
                counts[row.state] += 1
            expiry = parse_day(row.cells[ABLAUF])
            if expiry and expiry < today:
                counts["ALT"] += 1
        return counts


def wip_text(counts: dict[str, int]) -> str:
    wip = " · ".join(f"{state} {counts[state]}/{cap}" for state, cap in WIP_CAPS)
    return f"WIP: {wip} · ALT: {counts['ALT']}"


@dataclass
class Finding:
    lineno: int
    who: str
    reason: str

    def __str__(self) -> str:
        return f"{self.who} line {self.lineno}: {self.reason}"


def wake_of(row: Row) -> tuple[list[str], list[dt.date]]:
    """The wake condition in "Hängt ab von": the rows and the dates."""
    depends = row.cells[DEPENDS] if row.well_formed else ""
    dates = []
    for m in WAKE_DATE.finditer(depends):
        try:
            dates.append(dt.date.fromisoformat(m.group(1)))
        except ValueError:
            continue
    return list(dict.fromkeys(ROW_ID.findall(depends))), dates


def lint(roadmap: Roadmap, today: dt.date) -> list[Finding]:
    found: list[Finding] = []
    first_line: dict[str, int] = {}
    dedup_owner: dict[str, str] = {}
    for section, row in roadmap.rows():
        has_id = ROW_ID.fullmatch(row.id) is not None
        who = row.id if has_id else "row"
        # Before the column check: a row with a stray | still holds its ID.
        if has_id and row.id in first_line:
            found.append(
                Finding(row.lineno, who, f"duplicate ID (first at line {first_line[row.id]})")
            )
        elif has_id:
            first_line[row.id] = row.lineno
        if not row.well_formed:
            found.append(Finding(row.lineno, who, f"{len(row.cells)} columns, expected {NCOLS}"))
            continue
        status = row.status
        if status in ALIASES:
            found.append(
                Finding(
                    row.lineno, who, f"status '{status}' is an alias, write '{ALIASES[status]}'"
                )
            )
        elif status not in SECTION_OF:
            found.append(Finding(row.lineno, who, f"unknown status '{status}'"))
        else:
            home = SECTION_OF[status]
            allowed = {home, "Archiv"} if status in CLOSED else {home}
            if section not in allowed:
                where = section or "no section"
                found.append(
                    Finding(
                        row.lineno, who, f"status '{status}' belongs in '{home}', not '{where}'"
                    )
                )
        if row.state == DEFERRED and wake_of(row) == ([], []):
            found.append(
                Finding(
                    row.lineno,
                    who,
                    "zurückgestellt without a wake condition in 'Hängt ab von' "
                    "(status … zurückgestellt --until R-nnnn|JJJJ-MM-TT)",
                )
            )
        key = DEDUP.search(row.cells[QUELLE])
        if key and row.is_open:
            if key.group(1) in dedup_owner:
                owner = dedup_owner[key.group(1)]
                found.append(
                    Finding(row.lineno, who, f"Dedup-Key '{key.group(1)}' is already on {owner}")
                )
            else:
                dedup_owner[key.group(1)] = row.id
    found.extend(lint_header(roadmap, today))
    return sorted(found, key=lambda f: f.lineno)


def lint_header(roadmap: Roadmap, today: dt.date) -> list[Finding]:
    i = roadmap.header_index()
    line = roadmap.items[i] if i is not None else ""
    lineno = (i or 0) + 1
    if not isinstance(line, str) or "WIP:" not in line:
        return [Finding(lineno, "header", "no 'Stand: … · WIP: …' line above the first section")]
    said = {k: int(v) for k, v in WIP_FIELD.findall(line)}
    alt = ALT_FIELD.search(line)
    if alt:
        said["ALT"] = int(alt.group(1))
    found = []
    for key, value in roadmap.counts(today).items():
        if key not in said:
            found.append(Finding(lineno, "header", f"WIP has no '{key}' (the rows say {value})"))
        elif said[key] != value:
            found.append(
                Finding(lineno, "header", f"WIP says {key} {said[key]}, the rows say {value}")
            )
    return found


def roadmap_path(given: str | None) -> pathlib.Path:
    return pathlib.Path(given or os.environ.get("AH_ROADMAP") or DEFAULT_FILE)


def sibling(path: pathlib.Path, suffix: str) -> pathlib.Path:
    return path.with_name(path.name + suffix)


def replace_file(path: pathlib.Path, data: bytes) -> None:
    """Atomically: a reader sees the old file or the new one, never half."""
    tmp = sibling(path, ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def write_text(path: pathlib.Path, text: str) -> None:
    """The one place a new roadmap reaches the disk."""
    replace_file(path, text.encode("utf-8"))


def mark(path: pathlib.Path, data: bytes) -> str:
    """What roadmap.py's own last write looked like: mtime and content. The
    mtime alone is not enough — it moves in clock ticks of a few ms, and a hand
    edit inside the same tick would pass for our own."""
    return f"{path.stat().st_mtime_ns} {hashlib.sha256(data).hexdigest()}"


def remember(lock, path: pathlib.Path, issued: int) -> None:
    """The lock file keeps the mark of roadmap.py's own last write and, on its
    second line, the highest ID number issued so far."""
    lock.seek(0)
    lock.truncate()
    lock.write(f"{mark(path, path.read_bytes())}\n{issued}")
    lock.flush()


def write(
    path: pathlib.Path,
    change: Callable[[Roadmap], str],
    *,
    verb: str,
    delta: int,
    detail: str = "",
    today: dt.date,
    clock: Callable[[], float] = time.time,
) -> str:
    """Apply `change` (it returns the row's ID) under the lock; `delta` is
    how many rows the change adds."""
    with open(sibling(path, ".lock"), "a+", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            raise UsageError(f"no such file: {path}") from None
        lock.seek(0)
        held = lock.read().split("\n")
        own, issued = held[0].strip(), int(held[1]) if held[1:] and held[1].isdigit() else 0
        age = clock() - path.stat().st_mtime
        if own != mark(path, data) and age < QUIET_SECONDS:
            raise Refused(
                5,
                f"{path} was changed {age:.1f} s ago, not by roadmap.py — an editor may "
                f"still hold it; try again in {QUIET_SECONDS} s",
            )
        before_text = data.decode("utf-8")
        roadmap = Roadmap(before_text)
        before = len(roadmap.rows())
        roadmap.issued = issued
        try:
            rid = change(roadmap)
        except Duplicate as e:
            # Still under the lock: this record must not race another writer's commit.
            commit_empty(path, f"roadmap: dedup {e.key} -> {e.owner}")
            raise
        pruned = roadmap.prune(today)
        roadmap.set_next_up(today)
        roadmap.set_header(today)
        bak = sibling(path, ".bak")
        bak.write_bytes(before_text.encode("utf-8"))
        write_text(path, roadmap.render())
        after = len(Roadmap(path.read_bytes().decode("utf-8")).rows())
        if after != before + delta - pruned:
            replace_file(path, bak.read_bytes())
            remember(lock, path, issued)
            raise Refused(
                6,
                f"{before} rows {delta:+d} and {pruned} pruned should make "
                f"{before + delta - pruned}, the written file "
                f"has {after} — restored from {bak}",
            )
        remember(lock, path, roadmap.highest())
        commit(path, f"roadmap: {verb} {rid}{detail}")
    return rid


def git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], capture_output=True, text=True)


def git_out(repo: pathlib.Path, *args: str) -> str:
    r = git("-C", str(repo), *args)
    return r.stdout if r.returncode == 0 else ""


def repo_of(path: pathlib.Path) -> pathlib.Path | None:
    r = git("-C", str(path.parent), "rev-parse", "--show-toplevel")
    return pathlib.Path(r.stdout.strip()).resolve() if r.returncode == 0 else None


def private_repo(path: pathlib.Path) -> pathlib.Path | None:
    """The repository roadmap.py may commit in: the file's own, locally
    (pushing the private repo is Kevin's), and never this public one."""
    repo = repo_of(path)
    if repo is None:
        print(f"roadmap.py: {path.parent} is no git repository — not committed", file=sys.stderr)
    elif repo == ROOT.resolve():
        print(f"roadmap.py: {path} is in the public repository — not committed", file=sys.stderr)
        return None
    elif repo != path.parent.resolve():
        # A clone of the public repository whose tasks/private is a plain
        # directory: its HEAD is that clone's, not a private one's.
        print(
            f"roadmap.py: {path.parent} is not the root of its own repository — not committed",
            file=sys.stderr,
        )
        return None
    return repo


def commit_empty(path: pathlib.Path, message: str) -> None:
    """A commit on HEAD's own tree, by plumbing: `git commit --allow-empty`
    would sweep in whatever is staged, and a path limit would take along a
    hand edit of the file."""
    repo = private_repo(path)
    if repo is None:
        return
    head = git_out(repo, "rev-parse", "--verify", "HEAD").strip()
    new = git_out(repo, "commit-tree", f"{head}^{{tree}}", "-p", head, "-m", message).strip()
    if not (head and new and git("-C", str(repo), "update-ref", "HEAD", new, head).returncode == 0):
        print(f"roadmap.py: could not record '{message}' in {repo}", file=sys.stderr)


def commit(path: pathlib.Path, message: str) -> None:
    """Commit this one file, alone, in its own repository."""
    repo = private_repo(path)
    if repo is None:
        return
    rel = str(path.resolve().relative_to(repo))
    for args in (("add", "--", rel), ("commit", "-q", "-m", message, "--", rel)):
        r = git("-C", str(repo), *args)
        if r.returncode != 0:
            print(
                f"roadmap.py: git {args[0]} failed, written but not committed: {r.stderr.strip()}",
                file=sys.stderr,
            )
            return


def cmd_status(args: argparse.Namespace) -> int:
    # The same pattern all_merged reads: anything else would leave the row in
    # `pr` for good, without a word. An empty value clears the column.
    if args.pr and not re.search(r"#\d+", args.pr):
        raise UsageError(f"--pr names PRs as '#42' — sync reads nothing else: {args.pr!r}")
    if args.ledger is not None:
        args.ledger = norm_ledger(args.ledger)
    note = "" if args.clear_note else args.note

    def change(roadmap: Roadmap) -> str:
        if args.ledger and args.ledger != roadmap.find(args.id)[1].cells[LEDGER]:
            refuse_merged_ledger(args.ledger)
        was = roadmap.find(args.id)[1].state
        roadmap.set_status(args.id, args.value, note, args.today, args.ledger, args.pr, args.until)
        # Work Kevin did by hand closes from blockiert; a row with a ledger closes by its PR.
        ledger = roadmap.find(args.id)[1].cells[LEDGER]
        if (was, args.value) == ("blockiert", "abgeschlossen") and ledger.startswith("tasks/"):
            raise UsageError(f"{args.id} names {ledger}: it closes from pr, not from blockiert")
        # The release by another name: out of geplant or blockiert, status asks
        # what approve asks (R-1814).
        if was in ("geplant", "blockiert") and args.value in ("freigegeben", "aktiv"):
            refuse_unready(roadmap.find(args.id)[1])
        return args.id

    detail = f" {args.value}" + (f" --ledger {args.ledger}" if args.ledger is not None else "")
    detail += f" --pr {args.pr}" if args.pr is not None else ""
    detail += "".join(f" --until {u}" for u in args.until or ())
    path = roadmap_path(args.file)
    write(path, change, verb="status", delta=0, detail=detail, today=args.today)
    return 0


# Kevin's word for the row: a part of the note (parts are joined by "; ") that
# begins with his mark and says angenommen or diktiert. Any other date of his — a
# deferral, a question he answered — is no acceptance (R-1807). His standing order
# (roadmap skill, "Dauerauftrag") covers BUG and REF rows of a klein- train alone.
KEVIN_MARK = re.compile(
    r"(?:^\s*\(|; )Kevin \d{4}-\d{2}-\d{2}: (?:(?![Nn]icht )[^;])*?\b(?:angenommen|diktiert)\b(?!\?)"
)
STANDING_ORDER = re.compile(r"(?:^\s*\(|; )Dauerauftrag Kevin \d{4}-\d{2}-\d{2}\b")


def refuse_unready(row: Row) -> None:
    """Approve only what CLAUDE.md §4 lets the session approve: a row Kevin
    accepted or dictated, with its plan committed on feature/<slug> (R-0579,
    R-0580). Kevin's word counts as KEVIN_MARK in the note; the source does not,
    the session writes it as well (`add --source`)."""
    m = re.fullmatch(r"tasks/([a-z0-9][a-z0-9-]*)\.md", row.cells[LEDGER])
    if not m:
        raise UsageError(f"{row.id} names no ledger tasks/<slug>.md: plan it first (/feature-plan)")
    branch = f"feature/{m[1]}"
    refs = branches()
    if f"refs/heads/{branch}" not in refs and f"refs/remotes/origin/{branch}" not in refs:
        raise UsageError(
            f"{row.id}: no branch {branch}, local or on origin: the plan is not committed"
        )
    note = row.cells[STATUS][len(row.status) :]
    ordered = m[1].startswith("klein-") and row.cells[KLASSE] in ("BUG", "REF")
    if not KEVIN_MARK.search(note) and not (ordered and STANDING_ORDER.search(note)):
        raise UsageError(
            f"{row.id}: the note carries no 'Kevin JJJJ-MM-TT: angenommen' (or diktiert) — "
            "Kevin has not accepted or dictated it"
        )


def cmd_approve(args: argparse.Namespace) -> int:
    was, new = ("freigegeben", "geplant") if args.revoke else ("geplant", "freigegeben")

    def change(roadmap: Roadmap) -> str:
        _, row = roadmap.find(args.id)
        if row.state != was:
            raise UsageError(f"{args.id} is {row.status or 'without status'}, not {was}")
        if not args.revoke:
            refuse_unready(row)
        # Only the word changes: the note of a geplant row often carries
        # Kevin's word for the plan.
        note = row.cells[STATUS][len(row.status) :]
        roadmap.set_status(args.id, new, None, args.today)
        row.cells[STATUS] = new + note
        return args.id

    detail = " --revoke" if args.revoke else ""
    write(roadmap_path(args.file), change, verb="approve", delta=0, detail=detail, today=args.today)
    return 0


def cmd_add(args: argparse.Namespace) -> int:
    if not args.title.strip() or not args.source.strip():
        raise UsageError("a row needs a --title and a --source")
    if args.dedup_key is not None and (not args.dedup_key or len(args.dedup_key.split()) != 1):
        raise UsageError(f"a Dedup-Key is one token: {args.dedup_key!r}")
    if args.ledger is not None:
        args.ledger = norm_ledger(args.ledger)
    if args.ledger:
        refuse_merged_ledger(args.ledger)

    def change(roadmap: Roadmap) -> str:
        rows = [r for _, r in roadmap.rows() if r.well_formed]
        if args.dedup_key:
            owner = next((r.id for r in rows if r.is_open and r.dedup_key == args.dedup_key), None)
            if owner:
                raise Duplicate(args.dedup_key, owner)
        rid = roadmap.next_id()
        key = f"Dedup-Key: {args.dedup_key}" if args.dedup_key else ""
        source = " · ".join(v for v in (args.source, args.proof or "", key) if v)
        days = EXPIRY_DAYS.get(args.klass)
        ablauf = (args.today + dt.timedelta(days=days)).isoformat() if days else "nie"
        cells = [rid, args.klass, cell(args.title), "neu", cell(source)]
        cells += [cell(args.ledger or ""), "—", "—", ablauf, "—"]
        roadmap.insert_row("Neu", Row(cells))
        return rid

    # A refused duplicate leaves its trace for `stats` (the dedup quote): write()
    # records it as an empty commit, under the lock.
    print(write(roadmap_path(args.file), change, verb="add", delta=1, today=args.today))
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    roadmap = Roadmap.load(roadmap_path(args.file))
    if args.wip:
        print(wip_text(roadmap.counts(args.today)))
        return 0
    if args.id:
        section, row = roadmap.find(args.id)
        print(f"{row.id} · {section}")
        for name, value in zip(COLUMNS[1:], row.cells[1:], strict=True):
            print(f"  {name}: {value}")
        return 0
    rows = roadmap.rows()
    for line in next_up(roadmap):
        print(line)
    print()
    print(wip_text(roadmap.counts(args.today)))
    for name in SECTIONS[1:]:
        mine = [r for s, r in rows if s == name]
        print(f"\n{name} ({len(mine)})")
        if name in ("Abgeschlossen", "Archiv"):
            continue  # history: the count is the overview
        for r in mine:
            title = r.cells[TITEL] if r.well_formed else r.text()
            title = title if len(title) <= 90 else title[:89] + "…"
            klasse = r.cells[KLASSE] if r.well_formed else "?"
            print(f"  {r.id}  {klasse:<4}  {r.cells[STATUS] if r.well_formed else '?'}  {title}")
    return 0


def next_up(roadmap: Roadmap) -> list[str]:
    """The "Als Nächstes" section as the last write left it, heading included."""
    try:
        start, end = roadmap.section_bounds("Als Nächstes")
    except UsageError:
        return []
    lines = [i if isinstance(i, str) else i.text() for i in roadmap.items[start:end]]
    while lines and not lines[-1].strip():
        lines.pop()
    return lines


def repo_git(*args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str] | None:
    """git in ROOT's own repository, None without git. An inherited GIT_DIR,
    GIT_WORK_TREE or GIT_INDEX_FILE (a hook exports them) would point it at
    another repository, and the ceiling keeps a ROOT that is none from finding
    one above it. Pathspecs are literal: a ledger cell is a path, not magic."""
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")
    }
    env["GIT_CEILING_DIRECTORIES"] = str(ROOT.resolve().parent)
    cmd = ["git", "--literal-pathspecs", "-C", str(ROOT), *args]
    try:
        return subprocess.run(cmd, input=stdin, capture_output=True, text=True, env=env, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None


def refuse_merged_ledger(ledger: str) -> None:
    """A ledger on origin/main belongs to a merged train: planning a new one
    under its path overwrites its spec, ledger and changelog fragment (R-1291).
    Without git or without origin/main there is nothing to protect."""
    r = repo_git("cat-file", "-e", f"origin/main:{ledger}")
    if r is not None and r.returncode == 0:
        raise UsageError(f"{ledger} is on origin/main, a merged train: name a new slug")


def branches() -> list[str]:
    """Every local and remote branch of ROOT's repository, without a symbolic
    ref like origin/HEAD; none without git or without a repository."""
    r = repo_git("for-each-ref", "--format=%(refname)%09%(symref)", "refs/heads", "refs/remotes")
    if r is None or r.returncode != 0:
        return []
    return [
        ref
        for ref, _, symref in (line.partition("\t") for line in r.stdout.splitlines())
        if not symref
    ]


def components_of(row: Row) -> set[str]:
    """What a row touches: the `Komponente:` lines of its ledger and the
    component of a full Dedup-Key (<klasse>:<komponente>:<datei>:<symbol>). A
    short key like heavy.sh's `reg:<step>` names no component, nor does a
    ledger's placeholder in parentheses. The ledger is read from the tree and
    from every branch that carries it (R-0099): a planned ledger lives only on
    its branch until the merge, and which branch that is does not follow from
    the path. Stale copies on old branches exclude more than needed, never
    less."""
    found = set()
    parts = (row.dedup_key or "").split(":")
    if len(parts) >= 4:
        found.add(parts[1])
    ledger = row.cells[LEDGER]
    file = (ROOT / ledger).resolve()
    # Only a ledger of this repository: a stray absolute path reads nothing.
    if ledger not in ("", "—", "-") and file.is_relative_to(ROOT.resolve()):
        try:
            text = file.read_text(encoding="utf-8")
        except OSError:
            text = ""
        refs = branches()
        if refs:
            rel = file.relative_to(ROOT.resolve()).as_posix()
            # The caller's grep.lineNumber, grep.column or colour would put
            # something in front of every line, and ^Komponente: finds nothing.
            no_decoration = ("--no-line-number", "--no-column", "--no-color")
            r = repo_git("grep", *no_decoration, "-h", "-E", "^Komponente:", *refs, "--", rel)
            if r is not None and r.returncode == 0:
                text += "\n" + r.stdout
        found |= {
            c for c in re.findall(r"^Komponente:\s*([^\s·]+)", text, re.MULTILINE) if c[0] != "("
        }
    return found


def ledger_nowhere(row: Row) -> bool:
    """The row names its ledger as a path of this repository (`tasks/….md`),
    and neither the tree nor any branch carries it — no fetch yet, or a typo.
    Its components are then unknown. A slug, `—` or a path outside the
    repository is not this case: those read as nothing, as before."""
    ledger = row.cells[LEDGER]
    file = (ROOT / ledger).resolve()
    if not (ledger.startswith("tasks/") and ledger.endswith(".md")):
        return False
    if not file.is_relative_to(ROOT.resolve()) or file.is_file():
        return False
    rel = file.relative_to(ROOT.resolve()).as_posix()
    refs = branches()
    if not refs:
        return True
    r = repo_git(
        "cat-file", "--batch-check=%(objecttype)", stdin="".join(f"{ref}:{rel}\n" for ref in refs)
    )
    return not (r is not None and r.returncode == 0 and "blob" in r.stdout.split("\n"))


def cmd_next(args: argparse.Namespace) -> int:
    rows = [r for _, r in Roadmap.load(roadmap_path(args.file)).rows() if r.well_formed]
    done = {r.id for r in rows if r.state == "abgeschlossen"}
    excluded = set(args.exclude_components or ())
    ready = []
    for i, r in enumerate(rows):
        if r.state != args.status or not all(
            dep in done for dep in ROW_ID.findall(r.cells[DEPENDS])
        ):
            continue
        if components_of(r) & excluded:
            continue
        if args.stufe and train_stage(r.cells[LEDGER]) != args.stufe:
            continue
        # Fail-closed, but only where a list asks for disjoint rows: a ledger
        # nobody can read may touch any component.
        if excluded and ledger_nowhere(r):
            print(
                f"next: {r.id} skipped — ledger {r.cells[LEDGER]} not found in the tree "
                "or on any branch (git fetch?)",
                file=sys.stderr,
            )
            continue
        ready.append((CLASS_RANK.get(r.cells[KLASSE], len(CLASSES)), i, r))
    if not ready:
        print(f"next: no {args.status} row is ready", file=sys.stderr)
        return 1
    _, _, r = min(ready, key=lambda c: (c[0], c[1]))
    ledger = f" ({r.cells[LEDGER]})" if r.cells[LEDGER] not in ("", "—", "-") else ""
    print(f"{r.id} {r.cells[KLASSE]} {r.cells[TITEL]}{ledger}")
    return 0


# A train (Zug) is the set of rows whose Ledger column names the same ledger:
# triage assigns a row to one when Kevin accepts it, /feature-plan --zug plans
# them together. A `klein-` ledger belongs to the Sonnet session (small rows), an
# `arch-` ledger to its own architecture session, every other one to the Opus
# session (CLAUDE.md section 2) — so no session picks up another one's project.
TRAIN_WAITING = ("geplant", "freigegeben")
TRAIN_MOVING = ("aktiv", "bereit", "pr")
STAGES = ("klein", "kern", "arch")


def train_stage(ledger: str) -> str:
    name = pathlib.PurePosixPath(ledger).name
    return next((s for s in ("klein", "arch") if name.startswith(f"{s}-")), "kern")


def trains(roadmap: Roadmap, stufe: str | None = None) -> list[tuple[str, list[Row], int]]:
    """(ledger, rows, moving) per train, in the order `zuege` prints them: a
    moving train takes no new row; of the waiting ones the highest class goes
    first, then the fullest."""
    found: dict[str, list[Row]] = {}
    for _, r in roadmap.rows():
        if not r.well_formed or r.state not in TRAIN_WAITING + TRAIN_MOVING:
            continue
        ledger = r.cells[LEDGER]
        if ledger in ("", "—", "-") or (stufe and train_stage(ledger) != stufe):
            continue
        found.setdefault(ledger, []).append(r)
    keyed = []
    for ledger, rs in found.items():
        waiting = [r for r in rs if r.state in TRAIN_WAITING]
        moving = len(rs) - len(waiting)
        top = min(CLASS_RANK.get(r.cells[KLASSE], len(CLASSES)) for r in waiting or rs)
        keyed.append(((moving > 0, top, -len(waiting), ledger), (ledger, rs, moving)))
    return [t for _, t in sorted(keyed)]


def cmd_zuege(args: argparse.Namespace) -> int:
    found = trains(Roadmap.load(roadmap_path(args.file)), args.stufe)
    if not found:
        print("zuege: no train", file=sys.stderr)
        return 1
    for ledger, rs, moving in found:
        state = f"unterwegs ({moving} von {len(rs)})" if moving else "wartet"
        ids = " ".join(f"{r.id}:{r.cells[KLASSE]}" for r in rs)
        print(f"{ledger} · {train_stage(ledger)} · {state} · {len(rs)} Zeilen · {ids}")
    return 0


NEXT_UP_NOTE = "_Erzeugt von roadmap.py bei jedem Schreiben aus den Zeilen; nicht von Hand ändern._"
STAGE_LABEL = {"kern": "Kern", "klein": "Klein", "arch": "Architektur"}


def short(title: str, width: int = 60) -> str:
    return title if len(title) <= width else title[: width - 1] + "…"


def next_up_lines(roadmap: Roadmap, today: dt.date) -> list[str]:
    """The points of "Als Nächstes", one line each (the session-start hook
    prints every point as its line)."""
    rows = [r for _, r in roadmap.rows() if r.well_formed]
    moving = [r for r in rows if r.state in TRAIN_MOVING]
    in_progress = [
        f"{r.id} {r.state}" + (f" {r.cells[PR]}" if "#" in r.cells[PR] else "") for r in moving
    ]
    points = [f"In Arbeit: {' · '.join(in_progress) or '—'}"]
    waiting = [(ledger, rs) for ledger, rs, m in trains(roadmap) if not m]
    for stage in ("kern", "klein", "arch"):
        mine = [(ledger, rs) for ledger, rs in waiting if train_stage(ledger) == stage]
        if mine:
            ledger, rs = mine[0]
            top = min((r.cells[KLASSE] for r in rs), key=lambda k: CLASS_RANK.get(k, len(CLASSES)))
            more = f"; danach {len(mine) - 1} weitere" if len(mine) > 1 else ""
            points.append(
                f"Nächster Zug {STAGE_LABEL[stage]}: {ledger} ({len(rs)} Zeilen, ab {top}){more}"
            )
    rel = [r for r in rows if r.is_open and r.cells[KLASSE] == "REL"]
    if rel:
        points.append("Vor dem Release: " + " · ".join(f"{r.id} {r.state}" for r in rel))
    due = roadmap.due(today)
    if due:
        points.append(
            "Wieder fällig: " + " · ".join(f"{r.id} ({', '.join(why)})" for r, why in due)
        )
    blocked = [r for r in rows if r.state == "blockiert"]
    if blocked:
        points.append(
            "Wartet auf Kevin: " + " · ".join(f"{r.id} {short(r.cells[TITEL])}" for r in blocked)
        )
    return [NEXT_UP_NOTE, *(f"{n}. {p}" for n, p in enumerate(points, 1))]


def merged_prs() -> dict[int, dt.date]:
    """PR number -> the day it was merged, from gh in this repository."""
    cmd = ["gh", "pr", "list", "--state", "merged", "--limit", "1000", "--json", "number,mergedAt"]
    try:
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Refused(74, f"gh pr list could not run: {e}") from None
    if r.returncode != 0:
        raise Refused(74, f"gh pr list failed: {r.stderr.strip()}")
    try:
        return {
            int(pr["number"]): dt.date.fromisoformat(pr["mergedAt"][:10])
            for pr in json.loads(r.stdout)
        }
    except (ValueError, KeyError, TypeError) as e:
        raise Refused(74, f"gh pr list answered something else: {e}") from None


def all_merged(roadmap: Roadmap, merged: dict[int, dt.date]) -> list[tuple[Row, list[int]]]:
    """Open rows whose PR column names PRs that are all merged."""
    out = []
    for _, r in roadmap.rows():
        nums = [int(n) for n in re.findall(r"#(\d+)", r.cells[PR])] if r.well_formed else []
        if r.is_open and nums and all(n in merged for n in nums):
            out.append((r, nums))
    return out


def to_close(roadmap: Roadmap, merged: dict[int, dt.date]) -> list[tuple[str, list[int]]]:
    """The rows sync closes: those in `pr`. A merged PR says nothing about a row
    in any other status (a stage with several PRs is `aktiv` after the first),
    and a close cannot be taken back."""
    return [(r.id, nums) for r, nums in all_merged(roadmap, merged) if r.state == "pr"]


def cmd_sync(args: argparse.Namespace) -> int:
    path = roadmap_path(args.file)
    merged = merged_prs()
    for r, nums in all_merged(Roadmap.load(path), merged):
        if r.state != "pr":
            prs = ", ".join(f"PR #{n}" for n in nums)
            print(f"sync: {prs} merged, but {r.id} is {r.state} — not closed")

    def change(roadmap: Roadmap) -> str:
        # Again under the lock: another sync may have closed them meanwhile.
        closed = to_close(roadmap, merged)
        if not closed:
            raise NothingToClose
        for rid, nums in closed:
            note = ", ".join(f"PR #{n}" for n in nums)
            day = max(merged[n] for n in nums)
            roadmap.set_status(rid, "abgeschlossen", note, day)
        return " ".join(rid for rid, _ in closed)

    try:
        # Checked without the lock first: nothing to do must not wait for it,
        # nor be refused by the 5 s rule.
        if not to_close(Roadmap.load(path), merged):
            raise NothingToClose
        print(f"sync: closed {write(path, change, verb='sync', delta=0, today=args.today)}")
    except NothingToClose:
        print("sync: no open row with a merged PR to close (sync closes rows in pr only)")
    repo = repo_of(path)
    if repo and repo == path.parent.resolve() and repo != ROOT.resolve():
        print(f"sync: not pushed — push it yourself: git -C {repo} push")
    return 0


def window(since: dt.date, until: dt.date) -> tuple[str, str]:
    """git log bounds for whole UTC days. Without an offset git reads them in
    the local zone of whoever runs it, and the same question would count a
    commit near midnight on one machine and not on the next."""
    return (
        f"--since={since.isoformat()}T00:00:00+00:00",
        f"--until={until.isoformat()}T23:59:59+00:00",
    )


def tasks_closed(since: dt.date, until: dt.date) -> int:
    """Ledger tasks ticked [x] in this repository's history, net of un-ticks.
    A deleted ledger takes back no tick (--diff-filter=d): team v3 removed 155
    finished ledgers at once, which read as 768 un-ticks."""
    log = git_out(
        ROOT, "log", "-p", "--diff-filter=d", *window(since, until), "--format=", "--", "tasks/*.md",
    )  # fmt: skip
    added = len(re.findall(r"^\+###\s.*\[x\]", log, re.MULTILINE))
    removed = len(re.findall(r"^-###\s.*\[x\]", log, re.MULTILINE))
    return added - removed


def waits(path: pathlib.Path) -> dict[str, list[float]]:
    """Days each row spent in a state it has left, from the file's own history."""
    repo = repo_of(path)
    if repo is None:
        return {}
    rel = str(path.resolve().relative_to(repo))
    since: dict[str, tuple[str, dt.datetime]] = {}
    out: dict[str, list[float]] = defaultdict(list)
    # One diff per commit, not the whole file: parsing every version of the
    # file took two minutes on 12k commits (R-1721). A row changes state only
    # by changing its own line, so the added lines are all that is needed.
    # Unlike a parse of the whole file it also reads `|` lines above the first
    # heading and no merge diff; the private repo has neither (2026-11-25).
    log = git_out(repo, "log", "--reverse", "-p", "-U0", "--format=@@commit %cI", "--", rel)
    t = None
    for line in log.splitlines():
        if line.startswith("@@commit "):
            t = dt.datetime.fromisoformat(line.split()[1])
            continue
        if t is None or not line.startswith("+|") or SEPARATOR.match(line[1:]):
            continue
        r = Row(split_cells(line[1:]))
        if not r.well_formed or r.id == "ID":
            continue
        prev = since.get(r.id)
        if prev is None:
            since[r.id] = (r.state, t)
        elif prev[0] != r.state:
            out[prev[0]].append((t - prev[1]).total_seconds() / 86400)
            since[r.id] = (r.state, t)
    return out


def cmd_stats(args: argparse.Namespace) -> int:
    path = roadmap_path(args.file)
    roadmap = Roadmap.load(path)
    rows = [r for _, r in roadmap.rows() if r.well_formed]
    since = args.today - dt.timedelta(days=args.days - 1)
    n = tasks_closed(since, args.today)
    print(f"tasks/day: {n / args.days:.1f} ({n} closed in the last {args.days} days)")
    spent = waits(path)
    for state in [s for s in STATE_ORDER if s in spent]:
        days = spent[state]
        print(f"wait {state}: {sum(days) / len(days):.1f} d ({len(days)} rows)")
    if not spent:
        print("wait: — (no history of state changes)")
    alt, open_rows = roadmap.counts(args.today)["ALT"], sum(r.is_open for r in rows)
    print(f"stale: {alt}/{open_rows} open rows past their Ablauf ({percent(alt, open_rows)})")
    adds, dups = adds_and_dedups(path, since, args.today)
    if adds + dups:
        print(
            f"dedup: {dups}/{adds + dups} adds refused as duplicates ({percent(dups, adds + dups)})"
        )
    else:
        print(f"dedup: — (no add in the last {args.days} days)")
    return 0


def percent(part: int, whole: int) -> str:
    return f"{100 * part / whole:.0f}%" if whole else "—"


def adds_and_dedups(path: pathlib.Path, since: dt.date, until: dt.date) -> tuple[int, int]:
    """`roadmap: add` and `roadmap: dedup` commits of the file's repository."""
    repo = repo_of(path)
    if repo is None:
        return 0, 0
    subjects = git_out(
        repo, "log", *window(since, until), "--format=%s",
    ).splitlines()  # fmt: skip
    return (
        sum(s.startswith("roadmap: add ") for s in subjects),
        sum(s.startswith("roadmap: dedup ") for s in subjects),
    )


def cmd_lint(args: argparse.Namespace) -> int:
    path = roadmap_path(args.file)
    found = lint(Roadmap.load(path), args.today)
    for f in found:
        print(f)
    if found:
        print(f"lint: {path}: {len(found)} finding(s)", file=sys.stderr)
        return 1
    print(f"lint: {path} ok")
    return 0


def parse_date(value: str) -> dt.date:
    try:
        return dt.date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a date (YYYY-MM-DD): {value}") from None


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="roadmap.py", description="The roadmap as a script.")
    p.add_argument(
        "--file", help="the roadmap (default: $AH_ROADMAP, else tasks/private/ROADMAP.md)"
    )
    p.add_argument(
        "--today",
        type=parse_date,
        default=dt.date.today(),
        help="the date expiry is computed against (default: today; for tests)",
    )
    sub = p.add_subparsers(dest="verb", required=True)
    sub.add_parser("lint", help="report what does not fit the format").set_defaults(func=cmd_lint)
    a = sub.add_parser("add", help="append a `neu` row and print its ID")
    a.add_argument("--class", dest="klass", required=True, choices=CLASSES)
    a.add_argument("--title", required=True)
    a.add_argument("--source", required=True, help="where it comes from, e.g. 'weekly 2026-09-25'")
    a.add_argument("--proof", help="where the proof lives, e.g. Branch@SHA")
    a.add_argument("--dedup-key", help="<klasse>:<komponente>:<datei>:<symbol>, one token")
    a.add_argument("--ledger", help="the ledger, if there is one")
    a.set_defaults(func=cmd_add)
    st = sub.add_parser("status", help="set a row's status; the row moves to its section")
    st.add_argument("id")
    st.add_argument("value", choices=sorted(SECTION_OF), metavar="status")
    nt = st.add_mutually_exclusive_group()
    nt.add_argument(
        "--note",
        help="replaces the note, in parentheses, e.g. 'regression confirmed'; "
        "without it the note stays",
    )
    nt.add_argument("--clear-note", action="store_true", help="empties the note")
    st.add_argument(
        "--ledger", help="the Ledger column, e.g. tasks/<slug>.md; also on the same status"
    )
    st.add_argument(
        "--pr", help="the PR column that sync reads, e.g. '#42'; also on the same status"
    )
    st.add_argument(
        "--until",
        action="append",
        metavar="R-nnnn|JJJJ-MM-TT",
        help="zurückgestellt only: the wake condition in 'Hängt ab von' (repeatable); "
        "'Als Nächstes' names the row once every row is closed and the date reached",
    )
    st.set_defaults(func=cmd_status)
    ap = sub.add_parser(
        "approve",
        help="geplant -> freigegeben (the session's approval after the plan commit); the note stays",
    )
    ap.add_argument("id")
    ap.add_argument("--revoke", action="store_true", help="freigegeben -> geplant")
    ap.set_defaults(func=cmd_approve)
    sh = sub.add_parser("show", help="one row, the WIP counters, or the overview")
    sh.add_argument("id", nargs="?")
    sh.add_argument("--wip", action="store_true", help="only the WIP counters, from the rows")
    sh.set_defaults(func=cmd_show)
    nx = sub.add_parser("next", help="the next row to build")
    nx.add_argument("--status", default="freigegeben", choices=sorted(SECTION_OF))
    nx.add_argument("--exclude-components", nargs="+", metavar="C", help="skip rows touching these")
    nx.add_argument("--stufe", choices=STAGES, help="only rows of this session's trains")
    nx.set_defaults(func=cmd_next)
    zu = sub.add_parser("zuege", help="the trains: rows grouped by their ledger, waiting first")
    zu.add_argument("--stufe", choices=STAGES, help="only the trains of this session")
    zu.set_defaults(func=cmd_zuege)
    sub.add_parser("sync", help="close rows in pr whose PRs are merged").set_defaults(func=cmd_sync)
    sa = sub.add_parser("stats", help="tasks/day, wait per state, stale, dedup")
    sa.add_argument("--days", type=int, default=30, help="the window for tasks/day (default 30)")
    sa.set_defaults(func=cmd_stats)
    args = p.parse_args(argv)
    try:
        return args.func(args)
    except UsageError as e:
        print(f"roadmap.py: {e}", file=sys.stderr)
        return 2
    except Refused as e:
        print(f"roadmap.py: {e}", file=sys.stderr)
        return e.code


if __name__ == "__main__":
    sys.exit(main())
