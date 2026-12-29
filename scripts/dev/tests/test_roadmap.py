# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Hermetic tests for scripts/dev/roadmap.py.

Every roadmap here is a fixture written into tmp_path — never
tasks/private/ROADMAP.md, which is Kevin's file. The fixtures are synthetic:
the style of the real file (header, "Als Nächstes", the eight sections, notes
behind the status word), none of its content.
"""

from __future__ import annotations

import datetime as dt
import fcntl
import os
import pathlib
import subprocess
import sys
import time

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import roadmap  # the path has to exist before the import

TODAY = dt.date(2026, 9, 25)
HEAD = "| ID | Klasse | Titel | Status | Quelle / Beweis | Ledger | Hängt ab von | PR | Ablauf | Kevin-min |"
SEP = "|---|---|---|---|---|---|---|---|---|---|"


def row(
    rid: str,
    status: str,
    klasse: str = "FEAT",
    title: str = "Etwas",
    source: str = "kevin 2026-09-01",
    ablauf: str = "—",
    depends: str = "—",
) -> str:
    return (
        f"| {rid} | {klasse} | {title} | {status} | {source} | — | {depends} | — | {ablauf} | — |"
    )


def doc(
    sections: dict[str, list[str]], wip: str = "aktiv 1/1 · bereit 0/2 · pr 0/3 · neu 2/20 · ALT: 0"
) -> str:
    out = [
        "# Fixture — Roadmap",
        f"Stand: 2026-09-20 · WIP: {wip}",
        "Klassen: SEC(P0) > REG(P1) > REL(P2) > BUG(P3) > FEAT(P4) > REF(P5) > IDEE(P6)",
        "",
        "## Als Nächstes",
        # What a write generates from the clean sections (Roadmap.set_next_up).
        roadmap.NEXT_UP_NOTE,
        "1. In Arbeit: R-0004 aktiv",
    ]
    for heading, rows in sections.items():
        out += ["", f"## {heading}"]
        if rows:
            out += [HEAD, SEP, *rows]
    return "\n".join(out) + "\n"


def clean_sections() -> dict[str, list[str]]:
    return {
        "In Arbeit": [row("R-0004", "aktiv (T2/5)", title="Etwas Großes")],
        "Neu (untriagiert)": [
            row(
                "R-0006",
                "neu",
                "REF",
                "Doppelter Helfer",
                "weekly 2026-09-19 · Dedup-Key: ref:web:src/a.ts:helper",
                ablauf="2026-12-18",
            ),
            row("R-0005", "neu", "BUG", "Ein Fehler", "hunt 2026-09-18", ablauf="nie"),
        ],
        "Geplant (Stufen in Reihenfolge)": [row("R-0003", "geplant"), row("R-0007", "freigegeben")],
        # R-0009 holds R-0001 in the archive (Roadmap.prune); its date keeps it
        # from waking (Roadmap.due).
        "Zurückgestellt": [
            row("R-0009", "zurückgestellt", "IDEE", depends="R-0001, ab 2026-12-01")
        ],
        "Blockiert": [],
        "Abgeschlossen (letzte 7 Tage)": [
            row("R-0002", "abgeschlossen 2026-09-20 (PR #3, Merge abc1234)", "BUG"),
            row("R-0008", "abgelehnt 2026-09-19 (kein Bedarf)", "IDEE"),
        ],
        "Archiv": [row("R-0001", "abgeschlossen 2026-07-01")],
    }


CLEAN = doc(clean_sections())


def write(tmp_path: pathlib.Path, text: str) -> pathlib.Path:
    p = tmp_path / "ROADMAP.md"
    p.write_bytes(text.encode("utf-8"))
    return p


def line_of(text: str, needle: str, nth: int = 1) -> int:
    """The line number of the nth line containing needle — what lint has to name."""
    hits = [n for n, line in enumerate(text.split("\n"), 1) if needle in line]
    return hits[nth - 1]


def findings(text: str) -> list[str]:
    return [str(f) for f in roadmap.lint(roadmap.Roadmap(text), TODAY)]


# ── the parser ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text",
    [
        CLEAN,
        CLEAN.rstrip("\n"),  # no newline at the end
        CLEAN.replace("\n", "\r\n"),
        CLEAN + "\n\n   \nEin Absatz Prosa am Ende, mit | einem Strich.\n",
        CLEAN.replace("| Etwas Großes |", "| Regex `(e\\|_ne)?!` im Titel |"),
        CLEAN.replace("| Etwas Großes |", "| Etwas | mit Strich |"),  # eleven columns
        CLEAN.replace(SEP, "| --- | :--- | ---: |---|---|---|---|---|---|---|"),
        "",
    ],
    ids=[
        "clean",
        "no-final-newline",
        "crlf",
        "prose",
        "escaped-pipe",
        "eleven-columns",
        "separator",
        "empty",
    ],
)
def test_a_roundtrip_without_a_change_is_byte_identical(text: str) -> None:
    assert roadmap.Roadmap(text).render() == text


def test_rows_are_the_table_rows_and_nothing_else() -> None:
    rows = roadmap.Roadmap(CLEAN).rows()
    assert [(s, r.id) for s, r in rows] == [
        ("In Arbeit", "R-0004"),
        ("Neu", "R-0006"),
        ("Neu", "R-0005"),
        ("Geplant", "R-0003"),
        ("Geplant", "R-0007"),
        ("Zurückgestellt", "R-0009"),
        ("Abgeschlossen", "R-0002"),
        ("Abgeschlossen", "R-0008"),
        ("Archiv", "R-0001"),
    ]


def test_the_status_is_the_first_word_and_the_rest_a_note() -> None:
    rows = {r.id: r for _, r in roadmap.Roadmap(CLEAN).rows()}
    assert rows["R-0004"].status == "aktiv"
    assert rows["R-0002"].status == "abgeschlossen"


def test_an_escaped_pipe_stays_in_its_cell() -> None:
    text = CLEAN.replace("| Etwas Großes |", "| Regex `(e\\|_ne)?!` im Titel |")
    r = roadmap.Roadmap(text).rows()[0][1]
    assert r.well_formed and r.cells[roadmap.TITEL] == "Regex `(e\\|_ne)?!` im Titel"


# ── lint ──────────────────────────────────────────────────────────────────────


def test_a_clean_roadmap_lints_clean() -> None:
    assert findings(CLEAN) == []


def test_a_duplicate_id() -> None:
    s = clean_sections()
    s["Neu (untriagiert)"].append(row("R-0005", "neu", "BUG", "Nochmal vergeben"))
    text = doc(s, wip="aktiv 1/1 · bereit 0/2 · pr 0/3 · neu 3/20 · ALT: 0")
    first, again = line_of(text, "| Ein Fehler |"), line_of(text, "Nochmal vergeben")
    assert findings(text) == [f"R-0005 line {again}: duplicate ID (first at line {first})"]


def test_an_unknown_status() -> None:
    text = CLEAN.replace(
        "| R-0003 | FEAT | Etwas | geplant |", "| R-0003 | FEAT | Etwas | angedacht |"
    )
    assert findings(text) == [
        f"R-0003 line {line_of(text, 'angedacht')}: unknown status 'angedacht'"
    ]


@pytest.mark.parametrize(
    ("alias", "means"), [("geparkt", "zurückgestellt"), ("erledigt", "abgeschlossen")]
)
def test_an_alias_is_named(alias: str, means: str) -> None:
    old = (
        "| R-0009 | IDEE | Etwas | zurückgestellt |"
        if alias == "geparkt"
        else "| R-0002 | BUG | Etwas | abgeschlossen"
    )
    new = (
        f"| R-0009 | IDEE | Etwas | {alias} |"
        if alias == "geparkt"
        else f"| R-0002 | BUG | Etwas | {alias}"
    )
    text = CLEAN.replace(old, new)
    assert text != CLEAN
    [f] = findings(text)
    assert f"status '{alias}' is an alias, write '{means}'" in f


def test_a_row_in_the_wrong_section() -> None:
    s = clean_sections()
    s["Archiv"].append(row("R-0010", "neu", "REF", "Vergessen im Archiv"))
    text = doc(s, wip="aktiv 1/1 · bereit 0/2 · pr 0/3 · neu 3/20 · ALT: 0")
    n = line_of(text, "Vergessen im Archiv")
    assert findings(text) == [f"R-0010 line {n}: status 'neu' belongs in 'Neu', not 'Archiv'"]


def test_a_closed_row_may_be_in_the_archive_but_not_in_progress() -> None:
    s = clean_sections()
    s["In Arbeit"].append(row("R-0010", "abgeschlossen 2026-09-01"))
    text = doc(s)
    n = line_of(text, "| R-0010 |")
    assert findings(text) == [
        f"R-0010 line {n}: status 'abgeschlossen' belongs in 'Abgeschlossen', not 'In Arbeit'"
    ]


def test_a_row_with_the_wrong_number_of_columns() -> None:
    text = CLEAN.replace("| Etwas Großes |", "| Etwas | mit Strich |")
    # Its own finding, and the header then counts one aktiv row less: the row
    # is unreadable, and that is said rather than guessed around.
    assert findings(text) == [
        "header line 2: WIP says aktiv 1, the rows say 0",
        f"R-0004 line {line_of(text, 'mit Strich')}: 11 columns, expected 10",
    ]


def test_a_row_with_a_stray_pipe_still_holds_its_id() -> None:
    s = clean_sections()
    s["In Arbeit"][0] = row("R-0004", "aktiv", title="Etwas | mit Strich")
    s["Neu (untriagiert)"].append(row("R-0004", "neu", "BUG", "Später vergeben"))
    text = doc(s, wip="aktiv 0/1 · bereit 0/2 · pr 0/3 · neu 3/20 · ALT: 0")
    first, again = line_of(text, "mit Strich"), line_of(text, "Später vergeben")
    assert findings(text) == [
        f"R-0004 line {first}: 11 columns, expected 10",
        f"R-0004 line {again}: duplicate ID (first at line {first})",
    ]


def test_a_pipe_line_that_is_no_row_is_reported_not_skipped() -> None:
    text = CLEAN.replace("## Blockiert\n", "## Blockiert\n| siehe Kommentar im PR\n")
    assert findings(text) == [
        f"row line {line_of(text, 'siehe Kommentar')}: 1 columns, expected 10"
    ]


def test_a_dedup_key_two_open_rows_share() -> None:
    s = clean_sections()
    s["Neu (untriagiert)"].append(
        row(
            "R-0010",
            "neu",
            "REF",
            "Derselbe Helfer",
            "weekly 2026-09-20 · Dedup-Key: ref:web:src/a.ts:helper",
        )
    )
    text = doc(s, wip="aktiv 1/1 · bereit 0/2 · pr 0/3 · neu 3/20 · ALT: 0")
    n = line_of(text, "Derselbe Helfer")
    assert findings(text) == [
        f"R-0010 line {n}: Dedup-Key 'ref:web:src/a.ts:helper' is already on R-0006"
    ]


def test_a_dedup_key_on_a_closed_row_does_not_count() -> None:
    s = clean_sections()
    s["Abgeschlossen (letzte 7 Tage)"].append(
        row(
            "R-0010",
            "abgeschlossen 2026-09-10",
            "REF",
            "Früher schon",
            "weekly 2026-09-01 · Dedup-Key: ref:web:src/a.ts:helper",
        )
    )
    assert findings(doc(s)) == []


def test_a_wip_header_the_rows_do_not_add_up_to() -> None:
    text = CLEAN.replace("neu 2/20", "neu 7/20").replace("ALT: 0", "ALT: 3")
    assert findings(text) == [
        "header line 2: WIP says neu 7, the rows say 2",
        "header line 2: WIP says ALT 3, the rows say 0",
    ]


def test_alt_counts_open_rows_past_their_expiry() -> None:
    s = clean_sections()
    s["Neu (untriagiert)"][1] = row("R-0005", "neu", "BUG", "Ein Fehler", ablauf="2026-09-24")
    s["Abgeschlossen (letzte 7 Tage)"][0] = row(
        "R-0002", "abgeschlossen 2026-09-15", ablauf="2026-01-01"
    )
    assert findings(doc(s)) == ["header line 2: WIP says ALT 0, the rows say 1"]


def test_an_ablauf_that_is_no_date_expires_nothing() -> None:
    s = clean_sections()
    s["Neu (untriagiert)"][1] = row("R-0005", "neu", "BUG", "Ein Fehler", ablauf="2026-13-45")
    assert findings(doc(s)) == []


def test_no_wip_header() -> None:
    text = CLEAN.replace(
        "Stand: 2026-09-20 · WIP: aktiv 1/1 · bereit 0/2 · pr 0/3 · neu 2/20 · ALT: 0",
        "Stand: gestern",
    )
    # Named at the Stand line it expected the counters on.
    assert findings(text) == ["header line 2: no 'Stand: … · WIP: …' line above the first section"]


def test_a_roadmap_in_the_style_of_today_reports_exactly_its_faults() -> None:
    """The two faults the stocktaking of 2026-09-23 found (spec): an ID given
    twice by hand, and `neu` rows left in the archive. Nothing else."""
    s = clean_sections()
    s["Neu (untriagiert)"].insert(
        0, row("R-0047", "neu", "REF", "Von heavy.sh", "weekly 2026-09-19")
    )
    s["Abgeschlossen (letzte 7 Tage)"].insert(
        0, row("R-0047", "abgeschlossen 2026-09-20", "BUG", "Von Hand gezählt")
    )
    s["Archiv"] += [
        row("R-0030", "neu", "IDEE", "Alt und vergessen"),
        row("R-0031", "neu", "REF", "Auch vergessen"),
    ]
    text = doc(s, wip="aktiv 1/1 · bereit 0/2 · pr 0/3 · neu 5/20 · ALT: 0")
    assert findings(text) == [
        f"R-0047 line {line_of(text, 'Von Hand gezählt')}: duplicate ID (first at line {line_of(text, 'Von heavy.sh')})",
        f"R-0030 line {line_of(text, 'Alt und vergessen')}: status 'neu' belongs in 'Neu', not 'Archiv'",
        f"R-0031 line {line_of(text, 'Auch vergessen')}: status 'neu' belongs in 'Neu', not 'Archiv'",
    ]


# ── the command line ──────────────────────────────────────────────────────────


def test_lint_exits_0_on_a_clean_file(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    p = write(tmp_path, CLEAN)
    assert roadmap.main(["--file", str(p), "--today", "2026-09-25", "lint"]) == 0
    assert capsys.readouterr().out.strip() == f"lint: {p} ok"


def test_lint_exits_1_and_prints_one_line_per_finding(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    p = write(tmp_path, CLEAN.replace("neu 2/20", "neu 7/20").replace("ALT: 0", "ALT: 3"))
    assert roadmap.main(["--file", str(p), "--today", "2026-09-25", "lint"]) == 1
    assert capsys.readouterr().out.splitlines() == [
        "header line 2: WIP says neu 7, the rows say 2",
        "header line 2: WIP says ALT 3, the rows say 0",
    ]


def test_ah_roadmap_names_the_file(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    p = write(tmp_path, CLEAN)
    monkeypatch.setenv("AH_ROADMAP", str(p))
    assert roadmap.main(["--today", "2026-09-25", "lint"]) == 0
    assert str(p) in capsys.readouterr().out


def test_file_wins_over_ah_roadmap(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AH_ROADMAP", str(tmp_path / "elsewhere.md"))
    assert roadmap.roadmap_path(str(tmp_path / "given.md")) == tmp_path / "given.md"


def test_without_either_it_is_the_private_roadmap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AH_ROADMAP", raising=False)
    assert roadmap.roadmap_path(None) == roadmap.ROOT / "tasks" / "private" / "ROADMAP.md"


def test_a_missing_file_is_exit_2(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert roadmap.main(["--file", str(tmp_path / "nope.md"), "lint"]) == 2
    assert "no such file" in capsys.readouterr().err


def test_a_bad_date_is_exit_2(tmp_path: pathlib.Path) -> None:
    with pytest.raises(SystemExit) as e:
        roadmap.main(["--file", str(write(tmp_path, CLEAN)), "--today", "gestern", "lint"])
    assert e.value.code == 2


# ── add: writing under the lock ──────────────────────────────────────────────

SCRIPT = pathlib.Path(roadmap.__file__)
ADD = ["--class", "REG", "--title", "Schritt rot", "--source", "weekly 2026-09-25 · 1a2b3c4d"]


def aged(p: pathlib.Path, seconds: int = 60) -> pathlib.Path:
    """Back-date the file: a fixture just written looks like a hand edit."""
    t = time.time() - seconds
    os.utime(p, (t, t))
    return p


def add(p: pathlib.Path, *args: str) -> int:
    return roadmap.main(["--file", str(p), "--today", "2026-09-25", "add", *args])


def spawn_add(p: pathlib.Path, title: str) -> subprocess.Popen[str]:
    cmd = [sys.executable, str(SCRIPT), "--file", str(p), "--today", "2026-09-25", "add"]
    cmd += ["--class", "BUG", "--title", title, "--source", "hunt 2026-09-25"]
    return subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


NEW_HEADER = "Stand: 2026-09-25 · WIP: aktiv 1/2 · bereit 0/2 · pr 0/3 · neu 3/20 · ALT: 0"
OLD_HEADER = "Stand: 2026-09-20 · WIP: aktiv 1/1 · bereit 0/2 · pr 0/3 · neu 2/20 · ALT: 0"


def test_add_appends_a_neu_row_and_touches_nothing_else(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    branch_repo(tmp_path, monkeypatch)
    p = aged(write(tmp_path, CLEAN))
    rc = add(p, "--class", "REF", "--title", "Toter Helfer", "--source", "find:dead 2026-09-25",
             "--proof", "find/2026-09-25@1a2b3c4", "--dedup-key", "ref:web:src/b.ts:old",
             "--ledger", "tasks/toter-helfer.md")  # fmt: skip
    assert rc == 0
    assert capsys.readouterr().out.strip() == "R-0010"
    new = (
        "| R-0010 | REF | Toter Helfer | neu | find:dead 2026-09-25 · find/2026-09-25@1a2b3c4 · "
        "Dedup-Key: ref:web:src/b.ts:old | tasks/toter-helfer.md | — | — | 2026-12-24 | — |"
    )
    text = p.read_text(encoding="utf-8")
    # Byte for byte the old file, plus the row at the end of "Neu" and the new header.
    assert text.replace(new + "\n", "").replace(NEW_HEADER, OLD_HEADER) == CLEAN
    rows = [r.id for s, r in roadmap.Roadmap(text).rows() if s == "Neu"]
    assert rows == ["R-0006", "R-0005", "R-0010"]
    assert findings(text) == []
    assert (tmp_path / "ROADMAP.md.bak").read_text(encoding="utf-8") == CLEAN


def test_the_id_is_the_highest_of_all_rows_plus_one(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    s = clean_sections()
    s["Archiv"].append(row("R-0040", "abgeschlossen 2026-06-01"))
    p = aged(write(tmp_path, doc(s)))
    assert add(p, *ADD) == 0
    assert capsys.readouterr().out.strip() == "R-0041"


@pytest.mark.parametrize(
    ("klasse", "ablauf"), [("REG", "nie"), ("IDEE", "2026-11-24"), ("REF", "2026-12-24")]
)
def test_the_ablauf_follows_the_class(tmp_path: pathlib.Path, klasse: str, ablauf: str) -> None:
    p = aged(write(tmp_path, CLEAN))
    assert add(p, "--class", klasse, "--title", "x", "--source", "kevin 2026-09-25") == 0
    [new] = [
        r for _, r in roadmap.Roadmap(p.read_text(encoding="utf-8")).rows() if r.id == "R-0010"
    ]
    assert new.cells[roadmap.ABLAUF] == ablauf


def test_a_pipe_in_the_title_is_escaped(tmp_path: pathlib.Path) -> None:
    p = aged(write(tmp_path, CLEAN))
    assert add(p, "--class", "BUG", "--title", "a | b", "--source", "kevin 2026-09-25") == 0
    text = p.read_text(encoding="utf-8")
    [new] = [r for _, r in roadmap.Roadmap(text).rows() if r.id == "R-0010"]
    assert new.well_formed and new.cells[roadmap.TITEL] == "a \\| b"
    assert findings(text) == []


def test_a_neu_section_without_a_table_gets_one(tmp_path: pathlib.Path) -> None:
    s = clean_sections()
    s["Neu (untriagiert)"] = []
    p = aged(write(tmp_path, doc(s, wip="aktiv 1/1 · bereit 0/2 · pr 0/3 · neu 0/20 · ALT: 0")))
    assert add(p, *ADD) == 0
    text = p.read_text(encoding="utf-8")
    assert f"## Neu (untriagiert)\n{HEAD}\n{SEP}\n| R-0010 |" in text
    assert findings(text) == []


def test_add_takes_a_21st_neu_row(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    s = clean_sections()
    s["Neu (untriagiert)"] = [row(f"R-01{n:02d}", "neu", "BUG") for n in range(20)]
    p = aged(write(tmp_path, doc(s, wip="aktiv 1/1 · bereit 0/2 · pr 0/3 · neu 20/20 · ALT: 0")))
    assert add(p, *ADD) == 0
    assert capsys.readouterr().out.strip() == "R-0120"
    text = p.read_text(encoding="utf-8")
    neu = [r.id for _, r in roadmap.Roadmap(text).rows() if r.state == "neu"]
    assert len(neu) == 21 and neu[-1] == "R-0120"
    # The 20 stays in the header as a mark to read, like aktiv's 2.
    assert "Stand: 2026-09-25 · WIP: aktiv 1/2 · bereit 0/2 · pr 0/3 · neu 21/20 · ALT: 0" in text
    assert findings(text) == []


def test_an_open_dedup_key_is_refused_and_named(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    p = aged(write(tmp_path, CLEAN))
    assert add(p, *ADD, "--dedup-key", "ref:web:src/a.ts:helper") == 4
    assert "already on open row R-0006" in capsys.readouterr().err
    assert p.read_text(encoding="utf-8") == CLEAN


def test_the_dedup_key_of_a_closed_row_is_free(tmp_path: pathlib.Path) -> None:
    s = clean_sections()
    s["Abgeschlossen (letzte 7 Tage)"].append(
        row(
            "R-0010",
            "abgeschlossen 2026-09-10",
            "REF",
            "Früher",
            "weekly 2026-09-01 · Dedup-Key: reg:step-x",
        )
    )
    p = aged(write(tmp_path, doc(s)))
    assert add(p, *ADD, "--dedup-key", "reg:step-x") == 0


@pytest.mark.parametrize("flag", ["--title", "--source"])
def test_an_empty_title_or_source_is_refused(tmp_path: pathlib.Path, flag: str) -> None:
    p = aged(write(tmp_path, CLEAN))
    args = ["--class", "BUG", "--title", "t", "--source", "s"]
    args[args.index(flag) + 1] = "  "
    assert add(p, *args) == 2
    assert p.read_text(encoding="utf-8") == CLEAN


def test_a_dedup_key_is_one_token(tmp_path: pathlib.Path) -> None:
    p = aged(write(tmp_path, CLEAN))
    assert add(p, *ADD, "--dedup-key", "reg: zwei worte") == 2
    assert p.read_text(encoding="utf-8") == CLEAN


def test_a_file_just_changed_by_hand_is_refused(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    p = write(tmp_path, CLEAN)  # mtime: now, and roadmap.py never wrote it
    assert add(p, *ADD) == 5
    assert "not by roadmap.py" in capsys.readouterr().err
    assert p.read_text(encoding="utf-8") == CLEAN


def test_its_own_last_write_is_no_reason_to_wait(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    p = aged(write(tmp_path, CLEAN))
    assert add(p, *ADD) == 0
    assert add(p, *ADD) == 0
    assert capsys.readouterr().out.split() == ["R-0010", "R-0011"]


def test_a_hand_edit_after_its_own_write_is_refused(tmp_path: pathlib.Path) -> None:
    p = aged(write(tmp_path, CLEAN))
    assert add(p, *ADD) == 0
    p.write_text(p.read_text(encoding="utf-8") + "Notiz von Hand\n", encoding="utf-8")
    assert add(p, *ADD) == 5


def test_a_hand_edit_in_the_same_clock_tick_is_still_a_hand_edit(tmp_path: pathlib.Path) -> None:
    """The mtime moves in ticks of a few ms: an edit right after roadmap.py's
    own write can carry the very same mtime_ns. Forced here, not waited for."""
    p = aged(write(tmp_path, CLEAN))
    assert add(p, *ADD) == 0
    own = p.stat().st_mtime_ns
    p.write_text(p.read_text(encoding="utf-8") + "Notiz von Hand\n", encoding="utf-8")
    os.utime(p, ns=(own, own))
    assert add(p, *ADD) == 5


def test_a_write_that_loses_a_row_is_undone(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    real = roadmap.write_text

    def loses_the_last_row(path: pathlib.Path, text: str) -> None:
        lines = text.split("\n")
        last = max(i for i, line in enumerate(lines) if line.startswith("| R-"))
        real(path, "\n".join(lines[:last] + lines[last + 1 :]))

    monkeypatch.setattr(roadmap, "write_text", loses_the_last_row)
    p = aged(write(tmp_path, CLEAN))
    assert add(p, *ADD) == 6
    assert "restored from" in capsys.readouterr().err
    assert p.read_text(encoding="utf-8") == CLEAN


def blocked_on(pid: int, lock: pathlib.Path) -> bool:
    # /proc/locks marks a waiter with "->": the line names its pid and the
    # lock file as major:minor:inode.
    ino = ":%d " % lock.stat().st_ino
    with open("/proc/locks") as fh:
        return any(
            " -> " in line and line.split("->")[1].split()[3] == str(pid) and ino in line
            for line in fh
        )


def test_a_writer_waits_for_the_lock(tmp_path: pathlib.Path) -> None:
    p = aged(write(tmp_path, CLEAN))
    lock = tmp_path / "ROADMAP.md.lock"
    with open(lock, "a+") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        proc = spawn_add(p, "Wartet")
        # Wait for the writer to ask for the lock, not for a fixed second: a
        # slow start must not pass as waiting, a writer that skips the lock must
        # finish here and fail.
        deadline = time.monotonic() + 30
        while not blocked_on(proc.pid, lock):
            assert proc.poll() is None, ("finished without waiting", proc.communicate())
            assert time.monotonic() < deadline, "the writer never asked for the lock"
            time.sleep(0.01)
        assert proc.poll() is None, proc.communicate()
        assert p.read_text(encoding="utf-8") == CLEAN
    out, err = proc.communicate(timeout=30)
    assert proc.returncode == 0, err
    assert out.strip() == "R-0010"


def test_two_adds_at_once_get_two_ids(tmp_path: pathlib.Path) -> None:
    p = aged(write(tmp_path, CLEAN))
    procs = [spawn_add(p, f"Parallel {n}") for n in range(2)]
    results = [proc.communicate(timeout=30) for proc in procs]
    assert [proc.returncode for proc in procs] == [0, 0], results
    assert sorted(out.strip() for out, _ in results) == ["R-0010", "R-0011"]
    text = p.read_text(encoding="utf-8")
    assert "Parallel 0" in text and "Parallel 1" in text
    assert findings(text) == []


def git(repo: pathlib.Path, *args: str) -> str:
    # Without the caller's GIT_DIR, GIT_WORK_TREE and GIT_INDEX_FILE: from a hook
    # that exports them, the fixtures would set refs and HEAD in its repository.
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")
    }
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True, env=env
    ).stdout


def fixture_repo(tmp_path: pathlib.Path) -> pathlib.Path:
    repo = tmp_path / "private"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "fixture@example.invalid")
    git(repo, "config", "user.name", "Fixture")
    git(repo, "config", "commit.gpgsign", "false")
    write(repo, CLEAN)
    (repo / "other.md").write_text("etwas anderes\n", encoding="utf-8")
    git(repo, "add", "ROADMAP.md", "other.md")
    git(repo, "commit", "-qm", "seed")
    return repo


def test_add_commits_the_file_alone(tmp_path: pathlib.Path) -> None:
    repo = fixture_repo(tmp_path)
    (repo / "other.md").write_text("halb fertig, gestagt\n", encoding="utf-8")
    git(repo, "add", "other.md")
    p = aged(repo / "ROADMAP.md")
    assert add(p, *ADD) == 0
    assert git(repo, "log", "-1", "--format=%s").strip() == "roadmap: add R-0010"
    assert git(repo, "show", "--name-only", "--format=", "HEAD").split() == ["ROADMAP.md"]
    # The staged edit of another file is still staged, not swept into the commit.
    assert git(repo, "diff", "--cached", "--name-only").split() == ["other.md"]
    assert git(repo, "status", "--porcelain", "--", "ROADMAP.md") == ""


def test_outside_a_repository_it_writes_but_does_not_commit(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    p = aged(write(tmp_path, CLEAN))
    assert add(p, *ADD) == 0
    assert "no git repository — not committed" in capsys.readouterr().err
    assert "| R-0010 |" in p.read_text(encoding="utf-8")


def test_it_never_commits_in_the_public_repository(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = fixture_repo(tmp_path)
    monkeypatch.setattr(roadmap, "ROOT", repo)
    assert add(aged(repo / "ROADMAP.md"), *ADD) == 0
    assert "public repository — not committed" in capsys.readouterr().err
    assert git(repo, "log", "-1", "--format=%s").strip() == "seed"


# ── status and approve: the section follows the status ───────────────────────


def status(p: pathlib.Path, *args: str) -> int:
    return roadmap.main(["--file", str(p), "--today", "2026-09-25", "status", *args])


def approve(p: pathlib.Path, *args: str) -> int:
    return roadmap.main(["--file", str(p), "--today", "2026-09-25", "approve", *args])


def code_repo(tmp_path: pathlib.Path, *branches: str) -> pathlib.Path:
    """A stand-in for the public repository, with the plan branches named."""
    repo = tmp_path / "code"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "-c", "user.email=f@example.invalid", "-c", "user.name=F", "commit", "-q",
        "--allow-empty", "-m", "base")  # fmt: skip
    for b in branches:
        git(repo, "branch", b)
    return repo


# R-0003 as the session may approve it: its ledger, Kevin's word in the note.
READY = CLEAN.replace(
    "| R-0003 | FEAT | Etwas | geplant | kevin 2026-09-01 | — |",
    "| R-0003 | FEAT | Etwas | geplant (Kevin 2026-09-24: angenommen) | kevin 2026-09-01 | tasks/x-1.md |",
)


@pytest.fixture
def plan_branch(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> pathlib.Path:
    repo = code_repo(tmp_path, "feature/x-1")
    monkeypatch.setattr(roadmap, "ROOT", repo)
    return repo


def placed(p: pathlib.Path, rid: str) -> tuple[str, roadmap.Row]:
    [hit] = [
        (s, r) for s, r in roadmap.Roadmap(p.read_text(encoding="utf-8")).rows() if r.id == rid
    ]
    return hit


def with_probe(state: str) -> str:
    """CLEAN plus R-0020 in `state`, filed in the section it belongs to."""
    s = clean_sections()
    home = roadmap.SECTION_OF[state]
    [key] = [k for k in s if roadmap.section_name("## " + k) == home]
    value = f"{state} 2026-09-20" if state in roadmap.CLOSED else state
    s[key].append(row("R-0020", value, "BUG", "Die Probe"))
    return doc(s)


def ready_probe(text: str, state: str, note: str = " (Kevin 2026-09-24: angenommen)") -> str:
    """R-0020 of with_probe with the ledger and the note `approve` asks for."""
    [line] = [x for x in text.split("\n") if x.startswith("| R-0020 |")]
    cells = roadmap.CELL_SPLIT.split(line)
    cells[roadmap.STATUS + 1] = f" {state}{note} "
    cells[roadmap.LEDGER + 1] = " tasks/x-1.md "
    return text.replace(line, "|".join(cells))


STATES = sorted(roadmap.TRANSITIONS)
ALLOWED = [(a, b) for a in STATES for b in sorted(roadmap.TRANSITIONS[a])]
FORBIDDEN = [(a, b) for a in STATES for b in STATES if b != a and b not in roadmap.TRANSITIONS[a]]


@pytest.mark.parametrize(("old", "new"), ALLOWED, ids=[f"{a}->{b}" for a, b in ALLOWED])
def test_an_allowed_transition_moves_the_row_home(
    tmp_path: pathlib.Path, plan_branch: pathlib.Path, old: str, new: str
) -> None:
    text = with_probe(old)
    if new in ("freigegeben", "aktiv"):  # released and started only when ready
        text = ready_probe(text, old)
    p = aged(write(tmp_path, text))
    wake = ["--until", "2026-10-01"] if new == "zurückgestellt" else []
    assert status(p, "R-0020", new, *wake) == 0
    section, r = placed(p, "R-0020")
    assert (section, r.status) == (roadmap.SECTION_OF[new], new)
    assert findings(p.read_text(encoding="utf-8")) == []


@pytest.mark.parametrize(("old", "new"), FORBIDDEN, ids=[f"{a}->{b}" for a, b in FORBIDDEN])
def test_a_forbidden_transition_is_exit_2(tmp_path: pathlib.Path, old: str, new: str) -> None:
    text = with_probe(old)
    p = aged(write(tmp_path, text))
    assert status(p, "R-0020", new) == 2
    assert p.read_text(encoding="utf-8") == text


def test_closed_to_neu_in_particular_is_forbidden(
    capsys: pytest.CaptureFixture[str], tmp_path: pathlib.Path
) -> None:
    p = aged(write(tmp_path, with_probe("abgeschlossen")))
    assert status(p, "R-0020", "neu") == 2
    assert (
        "abgeschlossen -> neu is no transition (from abgeschlossen: abgelehnt)"
        in capsys.readouterr().err
    )


def test_the_life_of_a_row(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The live probe of the Abschluss, on a fixture repository: every step one
    commit, and the throwaway row ends abgelehnt so it counts for nothing."""
    repo = fixture_repo(tmp_path)
    monkeypatch.setattr(roadmap, "ROOT", code_repo(tmp_path, "feature/wegwerf"))
    p = aged(repo / "ROADMAP.md")
    assert add(p, "--class", "FEAT", "--title", "Wegwerf", "--source", "kevin 2026-09-25") == 0
    for step in (["status", "R-0010", "geplant", "--ledger", "tasks/wegwerf.md",
                  "--note", "Kevin 2026-09-25: diktiert"], ["approve", "R-0010"], ["status", "R-0010", "aktiv"],
                 ["status", "R-0010", "bereit"], ["status", "R-0010", "pr"],
                 ["status", "R-0010", "abgeschlossen", "--note", "PR #99"],
                 ["status", "R-0010", "abgelehnt", "--note", "Probe"]):  # fmt: skip
        assert roadmap.main(["--file", str(p), "--today", "2026-09-25", *step]) == 0, step
    section, r = placed(p, "R-0010")
    assert (section, r.cells[roadmap.STATUS]) == ("Abgeschlossen", "abgelehnt 2026-09-25 (Probe)")
    assert git(repo, "log", "--format=%s", "-8").splitlines() == [
        "roadmap: status R-0010 abgelehnt",
        "roadmap: status R-0010 abgeschlossen",
        "roadmap: status R-0010 pr",
        "roadmap: status R-0010 bereit",
        "roadmap: status R-0010 aktiv",
        "roadmap: approve R-0010",
        "roadmap: status R-0010 geplant --ledger tasks/wegwerf.md",
        "roadmap: add R-0010",
    ]
    assert findings(p.read_text(encoding="utf-8")) == []


def test_a_closed_status_carries_its_day_and_note_at_the_top(tmp_path: pathlib.Path) -> None:
    p = aged(write(tmp_path, with_probe("pr")))
    assert status(p, "R-0020", "abgeschlossen", "--note", "PR #7, Merge 1a2b3c4") == 0
    rows = [
        r for s, r in roadmap.Roadmap(p.read_text(encoding="utf-8")).rows() if s == "Abgeschlossen"
    ]
    assert rows[0].id == "R-0020"
    assert rows[0].cells[roadmap.STATUS] == "abgeschlossen 2026-09-25 (PR #7, Merge 1a2b3c4)"


def test_the_same_status_again_files_a_row_and_keeps_it(tmp_path: pathlib.Path) -> None:
    s = clean_sections()
    lost = row("R-0010", "neu", "REF", "Im Archiv vergessen", ablauf="2026-12-01")
    s["Archiv"].append(lost)
    p = aged(write(tmp_path, doc(s, wip="aktiv 1/1 · bereit 0/2 · pr 0/3 · neu 3/20 · ALT: 0")))
    assert status(p, "R-0010", "neu") == 0
    section, r = placed(p, "R-0010")
    assert section == "Neu" and r.text() == lost  # moved, not rewritten
    assert findings(p.read_text(encoding="utf-8")) == []


def test_the_same_status_again_keeps_its_note(tmp_path: pathlib.Path) -> None:
    p = aged(write(tmp_path, CLEAN))
    assert status(p, "R-0004", "aktiv") == 0
    assert placed(p, "R-0004")[1].cells[roadmap.STATUS] == "aktiv (T2/5)"


def test_a_new_status_without_note_keeps_the_note(tmp_path: pathlib.Path) -> None:
    """The note carries Kevin's word: `status` without --note dropped it, and
    approve refused the row afterwards (R-0438)."""
    p = aged(write(tmp_path, CLEAN))
    assert status(p, "R-0004", "bereit") == 0
    assert placed(p, "R-0004")[1].cells[roadmap.STATUS] == "bereit (T2/5)"
    assert status(p, "R-0004", "pr", "--pr", "#7") == 0
    assert placed(p, "R-0004")[1].cells[roadmap.STATUS].endswith("(T2/5)")


def test_clear_note_empties_the_note(tmp_path: pathlib.Path) -> None:
    p = aged(write(tmp_path, CLEAN))
    assert status(p, "R-0004", "bereit", "--clear-note") == 0
    assert placed(p, "R-0004")[1].cells[roadmap.STATUS] == "bereit"
    assert status(p, "R-0004", "bereit", "--note", "x") == 0
    assert status(p, "R-0004", "bereit", "--clear-note") == 0
    assert placed(p, "R-0004")[1].cells[roadmap.STATUS] == "bereit"


def test_note_and_clear_note_exclude_each_other(tmp_path: pathlib.Path) -> None:
    p = aged(write(tmp_path, CLEAN))
    before = p.read_text(encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        status(p, "R-0004", "bereit", "--note", "x", "--clear-note")
    assert e.value.code == 2
    assert p.read_text(encoding="utf-8") == before


def test_an_alias_becomes_the_word(tmp_path: pathlib.Path) -> None:
    s = clean_sections()
    s["Archiv"].append(row("R-0010", "geparkt", "IDEE", "Geparkt im Archiv"))
    p = aged(write(tmp_path, doc(s)))
    assert status(p, "R-0010", "zurückgestellt") == 0
    section, r = placed(p, "R-0010")
    assert (section, r.cells[roadmap.STATUS]) == ("Zurückgestellt", "zurückgestellt")


def test_a_closed_alias_keeps_its_day_note_and_place(tmp_path: pathlib.Path) -> None:
    """The cleanup of the real file turns `erledigt` into `abgeschlossen`: the
    day it closed and its note are history, not something to overwrite."""
    s = clean_sections()
    s["Archiv"].insert(0, row("R-0010", "erledigt 2026-09-20 (PR #12)", "BUG", "Alt"))
    p = aged(write(tmp_path, doc(s)))
    assert status(p, "R-0010", "abgeschlossen") == 0
    rows = roadmap.Roadmap(p.read_text(encoding="utf-8")).rows()
    assert [r.id for sec, r in rows if sec == "Archiv"] == ["R-0010", "R-0001"]
    assert placed(p, "R-0010")[1].cells[roadmap.STATUS] == "abgeschlossen 2026-09-20 (PR #12)"


def test_a_new_note_on_a_closed_row_keeps_its_day(tmp_path: pathlib.Path) -> None:
    p = aged(write(tmp_path, CLEAN))
    assert status(p, "R-0002", "abgeschlossen", "--note", "PR #3, nachgetragen") == 0
    assert (
        placed(p, "R-0002")[1].cells[roadmap.STATUS]
        == "abgeschlossen 2026-09-20 (PR #3, nachgetragen)"
    )


def test_status_ledger_fills_the_ledger_column_not_the_status(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The gate names the ledger of an existing row in its own column, where
    `next` and the parallel check read it — a path in the status note is lost to
    them (the 5b close probe on R-0095)."""
    branch_repo(tmp_path, monkeypatch)
    p = aged(write(tmp_path, CLEAN))
    rows = len(roadmap.Roadmap(p.read_text(encoding="utf-8")).rows())
    assert status(p, "R-0005", "geplant", "--ledger", "tasks/fix.md") == 0
    section, r = placed(p, "R-0005")
    assert (section, r.cells[roadmap.STATUS], r.cells[roadmap.LEDGER]) == (
        "Geplant",
        "geplant",
        "tasks/fix.md",
    )
    text = p.read_text(encoding="utf-8")
    assert len(roadmap.Roadmap(text).rows()) == rows
    assert findings(text) == []


def test_status_ledger_without_a_status_change(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An older row gets its ledger afterwards; its status, note and place stay."""
    branch_repo(tmp_path, monkeypatch)
    p = aged(write(tmp_path, CLEAN))
    assert status(p, "R-0004", "aktiv", "--ledger", "tasks/gross.md") == 0
    section, r = placed(p, "R-0004")
    assert (section, r.cells[roadmap.STATUS], r.cells[roadmap.LEDGER]) == (
        "In Arbeit",
        "aktiv (T2/5)",
        "tasks/gross.md",
    )


def test_status_ledger_and_note_stay_apart(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    branch_repo(tmp_path, monkeypatch)
    p = aged(write(tmp_path, CLEAN))
    assert status(p, "R-0005", "geplant", "--note", "bestätigt", "--ledger", "tasks/fix.md") == 0
    r = placed(p, "R-0005")[1]
    assert (r.cells[roadmap.STATUS], r.cells[roadmap.LEDGER]) == (
        "geplant (bestätigt)",
        "tasks/fix.md",
    )


def test_status_ledger_names_itself_in_the_commit(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    branch_repo(tmp_path, monkeypatch)
    repo = fixture_repo(tmp_path)
    p = aged(repo / "ROADMAP.md")
    assert status(p, "R-0007", "freigegeben", "--ledger", "tasks/x.md") == 0
    assert git(repo, "log", "--format=%s", "-1").strip() == (
        "roadmap: status R-0007 freigegeben --ledger tasks/x.md"
    )


def test_status_pr_fills_the_pr_column_not_the_status(tmp_path: pathlib.Path) -> None:
    """`sync` closes a row by its PR column; a number in the status note never
    reaches it (the 5b branch review)."""
    p = aged(write(tmp_path, with_probe("bereit")))
    rows = len(roadmap.Roadmap(p.read_text(encoding="utf-8")).rows())
    assert status(p, "R-0020", "pr", "--pr", "#42") == 0
    section, r = placed(p, "R-0020")
    assert (section, r.cells[roadmap.STATUS], r.cells[roadmap.PR]) == ("In Arbeit", "pr", "#42")
    text = p.read_text(encoding="utf-8")
    assert len(roadmap.Roadmap(text).rows()) == rows
    assert findings(text) == []


def test_status_pr_is_what_sync_closes(tmp_path: pathlib.Path) -> None:
    """The whole chain: the number set with the PR, then the merge closes the row."""
    p = aged(write(tmp_path, with_probe("bereit")))
    assert status(p, "R-0020", "pr", "--pr", "#42") == 0
    after = roadmap.Roadmap(p.read_text(encoding="utf-8"))
    assert roadmap.to_close(after, {41: TODAY}) == []
    assert roadmap.to_close(after, {42: TODAY}) == [("R-0020", [42])]


def test_status_pr_without_a_status_change(tmp_path: pathlib.Path) -> None:
    """A row already in `pr` gets its number, or a second one, afterwards."""
    p = aged(write(tmp_path, with_probe("pr")))
    assert status(p, "R-0020", "pr", "--pr", "#7, #8") == 0
    section, r = placed(p, "R-0020")
    assert (section, r.cells[roadmap.STATUS], r.cells[roadmap.PR]) == ("In Arbeit", "pr", "#7, #8")


@pytest.mark.parametrize("value", ["42", "PR 42", "https://github.com/o/r/pull/42"])
def test_status_pr_without_a_number_sync_can_read_is_exit_2(
    tmp_path: pathlib.Path, value: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """A value without `#<n>` would leave the row in `pr` for good, silently."""
    p = aged(write(tmp_path, with_probe("bereit")))
    text = p.read_text(encoding="utf-8")
    assert status(p, "R-0020", "pr", "--pr", value) == 2
    assert "'#42'" in capsys.readouterr().err
    assert p.read_text(encoding="utf-8") == text


def test_status_pr_names_itself_in_the_commit(tmp_path: pathlib.Path) -> None:
    repo = fixture_repo(tmp_path)
    p = aged(repo / "ROADMAP.md")
    assert status(p, "R-0004", "aktiv", "--pr", "#42") == 0
    assert git(repo, "log", "--format=%s", "-1").strip() == "roadmap: status R-0004 aktiv --pr #42"


def test_a_table_emptied_by_a_move_takes_the_next_row(tmp_path: pathlib.Path) -> None:
    p = aged(write(tmp_path, CLEAN))
    assert status(p, "R-0009", "geplant") == 0  # "Zurückgestellt" keeps only its table head
    assert status(p, "R-0003", "zurückgestellt", "--until", "R-0004") == 0
    assert f"## Zurückgestellt\n{HEAD}\n{SEP}\n| R-0003 |" in p.read_text(encoding="utf-8")


def test_the_header_follows_the_move(tmp_path: pathlib.Path) -> None:
    p = aged(write(tmp_path, CLEAN))
    assert status(p, "R-0004", "bereit") == 0
    assert (
        "Stand: 2026-09-25 · WIP: aktiv 0/2 · bereit 1/2 · pr 0/3 · neu 2/20 · ALT: 0"
        in p.read_text(encoding="utf-8")
    )


def test_closed_rows_older_than_7_days_leave_the_file(tmp_path: pathlib.Path) -> None:
    """Every write drops what closed more than 7 days ago; the private git keeps it."""
    s = clean_sections()
    kept, older = (
        row("R-0011", "abgeschlossen 2026-09-18 (7 Tage)", "BUG"),
        row("R-0012", "abgeschlossen 2026-09-17 (8 Tage)", "BUG"),
    )
    s["Abgeschlossen (letzte 7 Tage)"] = [
        row("R-0002", "abgeschlossen 2026-09-20", "BUG"),
        kept,
        older,
        row("R-0013", "abgelehnt 2026-08-01", "IDEE"),
        row("R-0014", "abgeschlossen (Datum fehlt)", "BUG"),
    ]
    s["Archiv"].append(row("R-0017", "abgeschlossen 2026-07-01"))
    p = aged(write(tmp_path, doc(s)))
    assert status(p, "R-0003", "geplant", "--note", "x") == 0  # any write prunes
    text = p.read_text(encoding="utf-8")
    rows = roadmap.Roadmap(text).rows()
    assert [r.id for sec, r in rows if sec == "Abgeschlossen"] == ["R-0002", "R-0011", "R-0014"]
    assert [r.id for sec, r in rows if sec == "Archiv"] == ["R-0001"]
    assert older not in text.split("\n")
    assert findings(text) == []


def test_an_old_closed_row_an_open_row_depends_on_moves_to_the_archive(
    tmp_path: pathlib.Path,
) -> None:
    """`next` counts a dependency as met only while its row stands abgeschlossen
    in the file: the row an open row names under "Hängt ab von" stays."""
    s = clean_sections()
    needed = row("R-0015", "abgeschlossen 2026-08-20", "BUG")
    s["Abgeschlossen (letzte 7 Tage)"].append(needed)
    s["Neu (untriagiert)"].append(row("R-0016", "neu", "BUG", depends="R-0015", ablauf="nie"))
    p = aged(write(tmp_path, doc(s)))
    assert status(p, "R-0003", "geplant", "--note", "x") == 0
    text = p.read_text(encoding="utf-8")
    rows = roadmap.Roadmap(text).rows()
    assert [r.id for sec, r in rows if sec == "Archiv"] == ["R-0015", "R-0001"]
    assert needed in text.split("\n")  # moved byte for byte
    # Once nothing open names it, the next write drops it.
    assert status(p, "R-0016", "abgelehnt", "--note", "kein Bedarf") == 0
    rows = roadmap.Roadmap(p.read_text(encoding="utf-8")).rows()
    assert "R-0015" not in [r.id for _, r in rows]


def test_the_closed_heading_names_the_days_rows_are_kept(tmp_path: pathlib.Path) -> None:
    text = CLEAN.replace("## Abgeschlossen (letzte 7 Tage)", "## Abgeschlossen (letzte 30 Tage)")
    assert "letzte 30 Tage" in text
    p = aged(write(tmp_path, text))
    assert status(p, "R-0003", "geplant", "--note", "x") == 0
    out = p.read_text(encoding="utf-8")
    assert "## Abgeschlossen (letzte 7 Tage)" in out and "letzte 30 Tage" not in out


def test_approve_and_revoke(tmp_path: pathlib.Path, plan_branch: pathlib.Path) -> None:
    p = aged(write(tmp_path, READY))
    assert approve(p, "R-0003") == 0
    assert placed(p, "R-0003")[1].status == "freigegeben"
    assert approve(p, "R-0003", "--revoke") == 0
    assert placed(p, "R-0003")[1].status == "geplant"


def test_approve_and_revoke_keep_the_note(
    tmp_path: pathlib.Path, plan_branch: pathlib.Path
) -> None:
    """The note of a geplant row often carries Kevin's word for the plan:
    approve changes only the word, both ways."""
    note = "(Kevin 2026-09-24: Semantik-Frage x, angenommen)"
    p = aged(write(tmp_path, READY.replace("(Kevin 2026-09-24: angenommen)", note)))
    assert approve(p, "R-0003") == 0
    section, r = placed(p, "R-0003")
    assert (section, r.cells[roadmap.STATUS]) == ("Geplant", f"freigegeben {note}")
    assert approve(p, "R-0003", "--revoke") == 0
    section, r = placed(p, "R-0003")
    assert (section, r.cells[roadmap.STATUS]) == ("Geplant", f"geplant {note}")
    assert findings(p.read_text(encoding="utf-8")) == []


def test_a_woken_row_drops_its_deferral_note(
    tmp_path: pathlib.Path, plan_branch: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Kevin's "zurückstellen" is no acceptance: kept across the wake, its mark
    would let approve free a row he never took (R-0438 review)."""
    text = READY.replace(
        "geplant (Kevin 2026-09-24: angenommen)", "zurückgestellt (Kevin 2026-09-24: zurückstellen)"
    )
    p = aged(write(tmp_path, text))
    assert status(p, "R-0003", "geplant") == 0
    assert placed(p, "R-0003")[1].cells[roadmap.STATUS] == "geplant"
    assert approve(p, "R-0003") == 2
    assert "no 'Kevin JJJJ-MM-TT" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("rid", "args"), [("R-0005", []), ("R-0003", ["--revoke"]), ("R-0007", [])]
)
def test_approve_only_from_geplant_and_revoke_only_from_freigegeben(
    tmp_path: pathlib.Path, rid: str, args: list[str]
) -> None:
    p = aged(write(tmp_path, CLEAN))
    assert approve(p, rid, *args) == 2
    assert p.read_text(encoding="utf-8") == CLEAN


@pytest.mark.parametrize(
    ("old", "new", "says"),
    [
        ("| tasks/x-1.md |", "| — |", "names no ledger tasks/<slug>.md"),
        ("| tasks/x-1.md |", "| tasks/x-2.md |", "no branch feature/x-2, local or on origin"),
        (
            "(Kevin 2026-09-24: angenommen)",
            "(Session 2026-09-24: angenommen)",
            "no 'Kevin JJJJ-MM-TT",
        ),
        ("(Kevin 2026-09-24: angenommen)", "(Kevin 2026-09-24: Frage offen)", "no 'Kevin"),
        ("(Kevin 2026-09-24: angenommen)", "(Kevin 2026-09-24: nicht angenommen)", "no 'Kevin"),
        ("(Kevin 2026-09-24: angenommen)", "(Kevin 2026-09-24: Nicht angenommen)", "no 'Kevin"),
        ("(Kevin 2026-09-24: angenommen)", "(Kevin 2026-09-24: angenommen? offen)", "no 'Kevin"),
        ("(Kevin 2026-09-24: angenommen)", "(Kevin 2026-09-24: Frage; angenommen)", "no 'Kevin"),
        (
            "(Kevin 2026-09-24: angenommen)",
            "(Session: erst wenn Kevin 2026-09-24: angenommen sagt)",
            "no 'Kevin",
        ),
        ("(Kevin 2026-09-24: angenommen)", "(kevin 2026-09-24)", "no 'Kevin JJJJ-MM-TT"),
        ("(Kevin 2026-09-24: angenommen)", "", "no 'Kevin JJJJ-MM-TT"),
    ],
)
def test_approve_refuses_a_row_not_ready(
    tmp_path: pathlib.Path,
    plan_branch: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
    old: str,
    new: str,
    says: str,
) -> None:
    """R-0579/R-0580: without a ledger, a plan branch or Kevin's word in the
    note (the source does not count) the row stays geplant, the file as it was."""
    text = READY.replace(old, new).replace("geplant  |", "geplant |")
    p = aged(write(tmp_path, text))
    assert approve(p, "R-0003") == 2
    assert says in capsys.readouterr().err
    assert p.read_text(encoding="utf-8") == text


@pytest.mark.parametrize(
    "note",
    [
        "Kevin 2026-09-24: diktiert",
        "Kevin 2026-09-24: Zug x-1 angenommen (Harness-Pfad); zuvor: Frage",
        "aus R-0001 geteilt; Kevin 2026-09-24: angenommen",
        "Kevin 2026-09-24: angenommen, Regression bestätigt",
    ],
)
def test_approve_reads_kevins_word(
    tmp_path: pathlib.Path, plan_branch: pathlib.Path, note: str
) -> None:
    p = aged(write(tmp_path, READY.replace("Kevin 2026-09-24: angenommen", note)))
    assert approve(p, "R-0003") == 0


@pytest.mark.parametrize(
    ("klass", "ledger", "rc"),
    [("REF", "klein-1", 0), ("BUG", "klein-1", 0), ("SEC", "klein-1", 2), ("REF", "x-1", 2)],
)
def test_the_standing_order_covers_small_rows_alone(
    tmp_path: pathlib.Path, plan_branch: pathlib.Path, klass: str, ledger: str, rc: int
) -> None:
    git(plan_branch, "branch", "feature/klein-1")
    text = READY.replace(
        "Kevin 2026-09-24: angenommen", "Dauerauftrag Kevin 2026-09-24; gesichtet 2026-09-25"
    )
    text = text.replace("| R-0003 | FEAT |", f"| R-0003 | {klass} |")
    p = aged(write(tmp_path, text.replace("tasks/x-1.md", f"tasks/{ledger}.md")))
    assert approve(p, "R-0003") == rc


def test_work_by_hand_closes_from_blockiert_a_row_with_a_ledger_does_not(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    p = aged(write(tmp_path, with_probe("blockiert")))
    assert status(p, "R-0020", "abgeschlossen") == 0
    assert placed(p, "R-0020")[1].state == "abgeschlossen"
    text = ready_probe(with_probe("blockiert"), "blockiert")
    p = aged(write(tmp_path, text))
    assert status(p, "R-0020", "abgeschlossen") == 2
    assert "closes from pr" in capsys.readouterr().err
    assert p.read_text(encoding="utf-8") == text


@pytest.mark.parametrize("old", ["geplant", "blockiert"])
@pytest.mark.parametrize("new", ["freigegeben", "aktiv"])
def test_status_releases_no_row_approve_would_refuse(
    tmp_path: pathlib.Path,
    plan_branch: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
    old: str,
    new: str,
) -> None:
    """R-1814: `status` led around approve, out of geplant and out of blockiert."""
    for text, says in (
        (with_probe(old), "names no ledger"),
        (ready_probe(with_probe(old), old, " (wartet auf Kevin)"), "no 'Kevin JJJJ-MM-TT"),
    ):
        p = aged(write(tmp_path, text))
        assert status(p, "R-0020", new) == 2
        assert says in capsys.readouterr().err
        assert p.read_text(encoding="utf-8") == text


def test_approve_takes_the_plan_branch_from_origin(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = code_repo(tmp_path)
    git(repo, "update-ref", "refs/remotes/origin/feature/x-1", "HEAD")
    monkeypatch.setattr(roadmap, "ROOT", repo)
    p = aged(write(tmp_path, READY))
    assert approve(p, "R-0003") == 0
    assert placed(p, "R-0003")[1].status == "freigegeben"


@pytest.mark.parametrize(
    ("text", "rid", "says"),
    [
        (CLEAN, "R-0099", "no row R-0099"),
        (CLEAN.replace("| R-0009 |", "| R-0005 |"), "R-0005", "R-0005 is on 2 rows"),
        (
            CLEAN.replace("| Etwas Großes |", "| Etwas | Großes |"),
            "R-0004",
            "R-0004 has 11 columns",
        ),
        (CLEAN.replace("| geplant |", "| angedacht |"), "R-0003", "unknown status 'angedacht'"),
    ],
    ids=["unknown-id", "duplicate-id", "eleven-columns", "unknown-status"],
)
def test_a_row_status_cannot_safely_touch_is_exit_2(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str], text: str, rid: str, says: str
) -> None:
    p = aged(write(tmp_path, text))
    assert status(p, rid, "zurückgestellt") == 2
    assert says in capsys.readouterr().err
    assert p.read_text(encoding="utf-8") == text


# ── show, next, sync, stats ──────────────────────────────────────────────────


def run(p: pathlib.Path, *args: str, today: str = "2026-09-25") -> int:
    return roadmap.main(["--file", str(p), "--today", today, *args])


def test_show_is_read_only(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    p = write(tmp_path, CLEAN)  # just written: a writer would refuse it, show must not care
    for args in ([], ["R-0004"], ["--wip"]):
        assert run(p, "show", *args) == 0
    assert p.read_text(encoding="utf-8") == CLEAN
    assert sorted(f.name for f in tmp_path.iterdir()) == ["ROADMAP.md"]


def test_show_wip_counts_the_rows_not_the_header(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    p = write(tmp_path, CLEAN.replace("neu 2/20", "neu 7/20"))
    assert run(p, "show", "--wip") == 0
    assert capsys.readouterr().out == "WIP: aktiv 1/2 · bereit 0/2 · pr 0/3 · neu 2/20 · ALT: 0\n"


def test_show_one_row(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(write(tmp_path, CLEAN), "show", "R-0006") == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "R-0006 · Neu"
    assert "  Quelle / Beweis: weekly 2026-09-19 · Dedup-Key: ref:web:src/a.ts:helper" in out
    assert "  Ablauf: 2026-12-18" in out


def test_every_write_rewrites_als_naechstes_from_the_rows(tmp_path: pathlib.Path) -> None:
    """Nobody keeps "Als Nächstes": a write replaces whatever stands there with
    what is in progress, the next waiting train of each stage, the open REL
    rows and the blocked ones."""
    s = clean_sections()
    s["In Arbeit"].append(
        "| R-0020 | SEC | Unterwegs | pr | kevin 2026-09-01 | tasks/kern-a-1.md | — | #12 | — | — |"
    )
    s["Geplant (Stufen in Reihenfolge)"] += [
        train_row("R-0021", "geplant", "REF", "tasks/kern-b-1.md"),
        train_row("R-0022", "geplant", "BUG", "tasks/kern-c-1.md"),
        train_row("R-0023", "freigegeben", "REF", "tasks/kern-c-1.md"),
        train_row("R-0024", "geplant", "REF", "tasks/klein-doku-1.md"),
        row("R-0025", "geplant", "REL", "Szenario-Lauf vor dem Release"),
    ]
    s["Blockiert"] = [
        row("R-0026", "blockiert (Kevin, Handarbeit)", "SEC", "Kevin: Passwort wechseln")
    ]
    text = doc(s).replace("1. In Arbeit: R-0004 aktiv", "1. Kevin, von Hand: alt")
    p = aged(write(tmp_path, text))
    assert status(p, "R-0003", "geplant", "--note", "x") == 0
    assert roadmap.next_up(roadmap.Roadmap(p.read_text(encoding="utf-8"))) == [
        "## Als Nächstes",
        roadmap.NEXT_UP_NOTE,
        "1. In Arbeit: R-0004 aktiv · R-0020 pr #12",
        "2. Nächster Zug Kern: tasks/kern-c-1.md (2 Zeilen, ab BUG); danach 1 weitere",
        "3. Nächster Zug Klein: tasks/klein-doku-1.md (1 Zeilen, ab REF)",
        "4. Vor dem Release: R-0025 geplant",
        "5. Wartet auf Kevin: R-0026 Kevin: Passwort wechseln",
    ]
    # Generated again from the same rows, it is the same section.
    before = p.read_text(encoding="utf-8")
    assert status(p, "R-0003", "geplant", "--note", "nur die Notiz") == 0
    after = p.read_text(encoding="utf-8")
    assert roadmap.next_up(roadmap.Roadmap(after)) == roadmap.next_up(roadmap.Roadmap(before))
    assert findings(after) == []


def test_a_file_without_als_naechstes_gets_none(tmp_path: pathlib.Path) -> None:
    text = CLEAN.replace(
        f"## Als Nächstes\n{roadmap.NEXT_UP_NOTE}\n1. In Arbeit: R-0004 aktiv\n\n", ""
    )
    assert "Als Nächstes" not in text
    p = aged(write(tmp_path, text))
    assert status(p, "R-0003", "geplant", "--note", "x") == 0
    assert "Als Nächstes" not in p.read_text(encoding="utf-8")


def test_show_the_overview(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    long = "Ein Titel, der so lang ist, dass ihn die Übersicht kürzen muss, damit eine Zeile eine Zeile bleibt"
    p = write(tmp_path, CLEAN.replace("| Etwas Großes |", f"| {long} |"))
    assert run(p, "show") == 0
    out = capsys.readouterr().out.splitlines()
    assert out[:3] == ["## Als Nächstes", roadmap.NEXT_UP_NOTE, "1. In Arbeit: R-0004 aktiv"]
    assert "WIP: aktiv 1/2 · bereit 0/2 · pr 0/3 · neu 2/20 · ALT: 0" in out
    assert "  R-0004  FEAT  aktiv (T2/5)  " + long[:89] + "…" in out
    assert "  R-0005  BUG   neu  Ein Fehler" in out
    # History is counted, not listed.
    i = out.index("Abgeschlossen (2)")
    assert out[i + 1 : i + 3] == ["", "Archiv (1)"]


def next_fixture(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, extra: list[str]
) -> pathlib.Path:
    monkeypatch.setattr(roadmap, "ROOT", tmp_path)
    (tmp_path / "tasks").mkdir()
    (tmp_path / "tasks" / "bug.md").write_text(
        "# Bug — Task-Ledger\n\n### T1 — x  [ ]\nKomponente: server · Dateien: a.py\n",
        encoding="utf-8",
    )
    s = clean_sections()
    s["Geplant (Stufen in Reihenfolge)"] += extra
    return write(tmp_path, doc(s))


FREIGEGEBEN = [
    row("R-0021", "freigegeben", "FEAT", "Ein Feature"),
    "| R-0022 | BUG | Erster Bug | freigegeben | hunt 2026-09-20 | tasks/bug.md | — | — | nie | — |",
    row(
        "R-0023",
        "freigegeben",
        "BUG",
        "Zweiter Bug",
        "weekly 2026-09-21 · Dedup-Key: bug:web:src/x.ts:f",
    ),
    "| R-0024 | SEC | Wartet auf Stufe X | freigegeben | kevin 2026-09-22 | — | R-0003 | — | nie | — |",
]


def test_next_takes_the_class_then_the_order_and_waits_for_dependencies(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    p = next_fixture(tmp_path, monkeypatch, FREIGEGEBEN)
    # R-0024 is SEC, but it depends on R-0003 (geplant); R-0021 is only a FEAT.
    assert run(p, "next") == 0
    assert capsys.readouterr().out == "R-0022 BUG Erster Bug (tasks/bug.md)\n"


def test_next_takes_a_row_whose_dependency_is_done(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    p = next_fixture(
        tmp_path, monkeypatch, [f.replace("| R-0003 |", "| R-0002 |") for f in FREIGEGEBEN]
    )
    assert run(p, "next") == 0
    assert capsys.readouterr().out.startswith("R-0024 SEC")


def test_next_skips_excluded_components(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    p = next_fixture(tmp_path, monkeypatch, FREIGEGEBEN)
    # server: from the ledger of R-0022; web: from the Dedup-Key of R-0023. Of
    # the FEATs left, R-0007 stands first.
    assert run(p, "next", "--exclude-components", "server", "web") == 0
    assert capsys.readouterr().out == "R-0007 FEAT Etwas\n"


def test_next_by_another_status(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(write(tmp_path, CLEAN), "next", "--status", "geplant") == 0
    assert capsys.readouterr().out.startswith("R-0003 FEAT")


def test_next_with_nothing_ready_is_exit_1(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(write(tmp_path, CLEAN.replace("| freigegeben |", "| geplant |")), "next") == 1
    assert "no freigegeben row is ready" in capsys.readouterr().err


def train_row(rid: str, status: str, klasse: str, ledger: str) -> str:
    return f"| {rid} | {klasse} | Zeile {rid} | {status} | kevin 2026-09-01 | {ledger} | — | — | — | — |"


TRAINS = {
    "In Arbeit": [
        train_row("R-0030", "aktiv", "BUG", "tasks/klein-doku-1.md"),
        train_row("R-0040", "aktiv", "REF", "tasks/arch-api-1.md"),
    ],
    "Neu (untriagiert)": [row("R-0031", "neu", "REF")],
    "Geplant (Stufen in Reihenfolge)": [
        train_row("R-0032", "geplant", "BUG", "tasks/klein-doku-1.md"),
        train_row("R-0033", "geplant", "REF", "tasks/klein-tests-web-1.md"),
        train_row("R-0034", "geplant", "REF", "tasks/klein-tests-web-1.md"),
        train_row("R-0035", "freigegeben", "BUG", "tasks/klein-ui-desktop-1.md"),
        train_row("R-0036", "geplant", "SEC", "tasks/ops-install-1.md"),
        row("R-0037", "geplant", "FEAT"),
    ],
    "Zurückgestellt": [train_row("R-0038", "zurückgestellt", "REF", "tasks/klein-doku-2.md")],
    "Blockiert": [],
    "Abgeschlossen (letzte 7 Tage)": [
        train_row("R-0039", "abgeschlossen 2026-09-15", "REF", "tasks/klein-alt-1.md")
    ],
    "Archiv": [],
}


def test_zuege_lists_waiting_trains_by_class_then_size_and_moving_ones_last(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    p = write(tmp_path, doc(TRAINS))
    assert run(p, "zuege") == 0
    assert capsys.readouterr().out.splitlines() == [
        "tasks/ops-install-1.md · kern · wartet · 1 Zeilen · R-0036:SEC",
        "tasks/klein-ui-desktop-1.md · klein · wartet · 1 Zeilen · R-0035:BUG",
        "tasks/klein-tests-web-1.md · klein · wartet · 2 Zeilen · R-0033:REF R-0034:REF",
        "tasks/klein-doku-1.md · klein · unterwegs (1 von 2) · 2 Zeilen · R-0030:BUG R-0032:BUG",
        "tasks/arch-api-1.md · arch · unterwegs (1 von 1) · 1 Zeilen · R-0040:REF",
    ]
    assert p.read_text(encoding="utf-8") == doc(TRAINS)  # read only


def test_zuege_by_stage(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    p = write(tmp_path, doc(TRAINS))
    assert run(p, "zuege", "--stufe", "kern") == 0
    assert (
        capsys.readouterr().out
        == "tasks/ops-install-1.md · kern · wartet · 1 Zeilen · R-0036:SEC\n"
    )
    assert run(p, "zuege", "--stufe", "klein") == 0
    assert "ops-install" not in capsys.readouterr().out
    # An architecture project is its own session's: never a kern train.
    assert run(p, "zuege", "--stufe", "arch") == 0
    assert capsys.readouterr().out.startswith("tasks/arch-api-1.md · arch")


def test_next_by_stage(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    p = write(tmp_path, doc(TRAINS))
    # R-0036 (SEC, ops- ledger) is kern; R-0037 has no ledger and is kern as well.
    assert run(p, "next", "--status", "geplant", "--stufe", "kern") == 0
    assert capsys.readouterr().out.startswith("R-0036 SEC")
    assert run(p, "next", "--status", "geplant", "--stufe", "klein") == 0
    assert capsys.readouterr().out.startswith("R-0032 BUG")


def test_zuege_without_a_train_is_exit_1(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(write(tmp_path, CLEAN), "zuege") == 1
    assert "no train" in capsys.readouterr().err


def fake_gh(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, body: str, rc: int = 0
) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(f"#!/bin/sh\ncat <<'JSON'\n{body}\nJSON\nexit {rc}\n", encoding="utf-8")
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")


MERGED = '[{"number": 7, "mergedAt": "2026-09-24T10:00:00Z"}, {"number": 3, "mergedAt": "2026-09-15T08:00:00Z"}]'


def sync_fixture(tmp_path: pathlib.Path) -> pathlib.Path:
    repo = fixture_repo(tmp_path)
    s = clean_sections()
    s["In Arbeit"] = [
        "| R-0004 | FEAT | Etwas Großes | pr | kevin 2026-09-01 | — | — | #7 | — | 15 |",
        "| R-0010 | BUG | Zwei PRs | pr | kevin 2026-09-02 | — | — | #7, #9 | — | — |",
    ]
    write(repo, doc(s))
    git(repo, "commit", "-qam", "two prs")
    return aged(repo / "ROADMAP.md")


def test_sync_closes_the_rows_whose_prs_are_all_merged(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_gh(tmp_path, monkeypatch, MERGED)
    p = sync_fixture(tmp_path)
    assert run(p, "sync") == 0
    out = capsys.readouterr().out.splitlines()
    assert out == [
        "sync: closed R-0004",
        f"sync: not pushed — push it yourself: git -C {p.parent.resolve()} push",
    ]
    section, r = placed(p, "R-0004")
    assert (section, r.cells[roadmap.STATUS]) == (
        "Abgeschlossen",
        "abgeschlossen 2026-09-24 (PR #7)",
    )
    assert placed(p, "R-0010")[1].status == "pr"  # PR #9 is not merged
    assert (
        placed(p, "R-0002")[1].cells[roadmap.STATUS]
        == "abgeschlossen 2026-09-20 (PR #3, Merge abc1234)"
    )
    assert git(p.parent, "log", "-1", "--format=%s").strip() == "roadmap: sync R-0004"
    assert findings(p.read_text(encoding="utf-8")) == []


def test_sync_with_nothing_to_close_writes_nothing(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_gh(tmp_path, monkeypatch, '[{"number": 3, "mergedAt": "2026-09-15T08:00:00Z"}]')
    p = aged(write(tmp_path, CLEAN))
    assert run(p, "sync") == 0
    assert capsys.readouterr().out.startswith("sync: no open row with a merged PR")
    assert p.read_text(encoding="utf-8") == CLEAN
    assert not (tmp_path / "ROADMAP.md.bak").exists()


def test_sync_without_an_answer_from_gh_is_exit_74(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_gh(tmp_path, monkeypatch, "not logged in", rc=1)
    p = aged(write(tmp_path, CLEAN))
    assert run(p, "sync") == 74
    assert "gh pr list failed" in capsys.readouterr().err
    assert p.read_text(encoding="utf-8") == CLEAN


def dated_commit(repo: pathlib.Path, when: str, message: str) -> None:
    env = {**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when}
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, env=env)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", message], check=True, env=env)


def ledger_text(t1: str, t2: str) -> str:
    return f"# X — Task-Ledger\n\n### T1 — eins  [{t1}]\nKomponente: server\n\n### T2 — zwei  [{t2}]\nKomponente: server\n"


def test_stats_on_a_repository_of_three_commits(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = fixture_repo(tmp_path)
    monkeypatch.setattr(roadmap, "ROOT", repo)  # the ledgers live here too
    (repo / "tasks").mkdir()
    s = clean_sections()

    def state(r10: str, r11: str) -> None:
        s["Neu (untriagiert)"] = [row("R-0010", r10, "BUG", "Zehn")] if r10 == "neu" else []
        s["Geplant (Stufen in Reihenfolge)"] = (
            [row("R-0010", r10, "BUG", "Zehn")] if r10 != "neu" else []
        )
        s["In Arbeit"] = [row("R-0011", r11, "FEAT", "Elf")] if r11 == "aktiv" else []
        s["Geplant (Stufen in Reihenfolge)"] += (
            [row("R-0011", r11, "FEAT", "Elf")] if r11 != "aktiv" else []
        )
        s["Abgeschlossen (letzte 7 Tage)"] = [
            "| R-0002 | BUG | Etwas | abgeschlossen 2026-09-15 | kevin | — | — | #3 | — | 12 |",
            "| R-0008 | FEAT | Etwas | abgeschlossen 2026-09-14 | kevin | — | — | #5 | — | 20 |",
            "| R-0012 | REF | Ohne PR | abgeschlossen 2026-09-14 | kevin | — | — | — | — | 99 |",
        ]
        s["Zurückgestellt"] = [row("R-0009", "zurückgestellt", "IDEE", "Alt", ablauf="2026-09-01")]
        write(repo, doc(s))

    state("neu", "geplant")
    (repo / "tasks" / "x.md").write_text(ledger_text(" ", " "), encoding="utf-8")
    dated_commit(repo, "2026-09-20T10:00:00+02:00", "one")
    state("geplant", "geplant")
    (repo / "tasks" / "x.md").write_text(ledger_text("x", " "), encoding="utf-8")
    dated_commit(repo, "2026-09-22T10:00:00+02:00", "two")
    state("freigegeben", "aktiv")
    (repo / "tasks" / "x.md").write_text(ledger_text("x", "x"), encoding="utf-8")
    dated_commit(repo, "2026-09-23T10:00:00+02:00", "three")

    assert run(repo / "ROADMAP.md", "stats", "--days", "10") == 0
    assert capsys.readouterr().out.splitlines() == [
        "tasks/day: 0.2 (2 closed in the last 10 days)",
        "wait neu: 2.0 d (1 rows)",
        "wait geplant: 2.0 d (2 rows)",
        "stale: 1/3 open rows past their Ablauf (33%)",
        "dedup: — (no add in the last 10 days)",
    ]


def test_tasks_closed_counts_an_untick_but_not_a_deleted_ledger(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = fixture_repo(tmp_path)
    monkeypatch.setattr(roadmap, "ROOT", repo)
    (repo / "tasks").mkdir()
    (repo / "tasks" / "x.md").write_text(ledger_text("x", "x"), encoding="utf-8")
    (repo / "tasks" / "y.md").write_text(ledger_text("x", " "), encoding="utf-8")
    dated_commit(repo, "2026-09-20T10:00:00+02:00", "ticked")
    since, until = dt.date(2026, 9, 19), dt.date(2026, 9, 30)
    assert roadmap.tasks_closed(since, until) == 3
    (repo / "tasks" / "y.md").write_text(ledger_text(" ", " "), encoding="utf-8")
    dated_commit(repo, "2026-09-21T10:00:00+02:00", "unticked")
    assert roadmap.tasks_closed(since, until) == 2
    (repo / "tasks" / "x.md").unlink()
    dated_commit(repo, "2026-09-22T10:00:00+02:00", "a finished ledger deleted")
    assert roadmap.tasks_closed(since, until) == 2


def test_a_refused_duplicate_leaves_one_empty_commit_and_counts(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = fixture_repo(tmp_path)
    p = repo / "ROADMAP.md"
    today = dt.date.today().isoformat()
    assert run(aged(p), "add", *ADD, today=today) == 0
    # A hand edit of the file and a staged edit elsewhere: neither may ride along.
    p.write_text(p.read_text(encoding="utf-8") + "Notiz von Hand\n", encoding="utf-8")
    aged(p)
    (repo / "other.md").write_text("gestagt\n", encoding="utf-8")
    git(repo, "add", "other.md")
    before = git(repo, "rev-list", "--count", "HEAD")
    assert run(p, "add", *ADD, "--dedup-key", "ref:web:src/a.ts:helper", today=today) == 4
    assert int(git(repo, "rev-list", "--count", "HEAD")) == int(before) + 1
    assert (
        git(repo, "log", "-1", "--format=%s").strip()
        == "roadmap: dedup ref:web:src/a.ts:helper -> R-0006"
    )
    assert git(repo, "show", "--name-only", "--format=", "HEAD").strip() == ""
    assert sorted(git(repo, "status", "--porcelain", "--untracked-files=no").splitlines()) == [
        " M ROADMAP.md",
        "M  other.md",
    ]
    capsys.readouterr()
    assert run(p, "stats", today=today) == 0
    assert "dedup: 1/2 adds refused as duplicates (50%)" in capsys.readouterr().out.splitlines()


def test_a_renamed_done_task_is_not_closed_twice(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = fixture_repo(tmp_path)
    monkeypatch.setattr(roadmap, "ROOT", repo)
    (repo / "tasks").mkdir()
    ledger = repo / "tasks" / "x.md"
    ledger.write_text(ledger_text(" ", " "), encoding="utf-8")
    dated_commit(repo, "2026-09-20T10:00:00+02:00", "one")
    ledger.write_text(ledger_text("x", " "), encoding="utf-8")
    dated_commit(repo, "2026-09-21T10:00:00+02:00", "two")
    # A later edit of a ticked heading shows in `git log -p` as - and + of an [x].
    ledger.write_text(
        ledger_text("x", " ").replace("T1 — eins", "T1 — eins, genauer"), encoding="utf-8"
    )
    dated_commit(repo, "2026-09-22T10:00:00+02:00", "three")
    assert run(repo / "ROADMAP.md", "stats", "--days", "10") == 0
    assert (
        capsys.readouterr().out.splitlines()[0] == "tasks/day: 0.1 (1 closed in the last 10 days)"
    )


@pytest.mark.parametrize("tz", ["UTC", "Asia/Tokyo", "America/Los_Angeles"])
def test_the_stats_window_is_the_same_in_every_time_zone(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tz: str,
) -> None:
    monkeypatch.setenv("TZ", tz)
    repo = fixture_repo(tmp_path)
    monkeypatch.setattr(roadmap, "ROOT", repo)
    (repo / "tasks").mkdir()
    ledger = repo / "tasks" / "x.md"
    ledger.write_text(ledger_text(" ", " "), encoding="utf-8")
    dated_commit(repo, "2026-09-10T10:00:00+00:00", "one")
    ledger.write_text(ledger_text("x", " "), encoding="utf-8")
    dated_commit(repo, "2026-09-16T01:00:00+02:00", "two")  # 2026-09-15 23:00 UTC: outside
    ledger.write_text(ledger_text("x", "x"), encoding="utf-8")
    dated_commit(repo, "2026-09-16T03:00:00+02:00", "three")  # 2026-09-16 01:00 UTC: inside
    assert run(repo / "ROADMAP.md", "stats", "--days", "10") == 0
    assert (
        capsys.readouterr().out.splitlines()[0] == "tasks/day: 0.1 (1 closed in the last 10 days)"
    )


def test_a_sync_that_finds_the_work_done_under_the_lock_writes_nothing(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_gh(tmp_path, monkeypatch, MERGED)
    p = sync_fixture(tmp_path)
    real, calls = roadmap.to_close, []

    def closed_meanwhile(
        rm: roadmap.Roadmap, merged: dict[int, dt.date]
    ) -> list[tuple[str, list[int]]]:
        calls.append(1)  # the check without the lock still sees R-0004 open
        return real(rm, merged) if len(calls) == 1 else []

    monkeypatch.setattr(roadmap, "to_close", closed_meanwhile)
    head = git(p.parent, "rev-parse", "HEAD")
    assert run(p, "sync") == 0
    assert capsys.readouterr().out.startswith("sync: no open row with a merged PR")
    assert len(calls) == 2
    assert git(p.parent, "rev-parse", "HEAD") == head
    assert not (p.parent / "ROADMAP.md.bak").exists()


def test_next_reads_no_ledger_outside_the_repository(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    outside = tmp_path / "outside.md"
    outside.write_text("Komponente: server\n", encoding="utf-8")
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.setattr(roadmap, "ROOT", root)
    s = clean_sections()
    s["Geplant (Stufen in Reihenfolge)"] = [
        f"| R-0022 | BUG | Draußen | freigegeben | hunt 2026-09-20 | {outside} | — | — | nie | — |"
    ]
    assert run(write(root, doc(s)), "next", "--exclude-components", "server") == 0
    assert capsys.readouterr().out.startswith("R-0022 BUG")


# ── from the review of the whole branch ──────────────────────────────────────


def test_sync_closes_only_rows_in_pr_and_reports_the_rest(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A stage with several PRs is `aktiv` while one of them is merged: sync
    must not close it, and nothing can take a close back."""
    fake_gh(tmp_path, monkeypatch, MERGED)
    repo = fixture_repo(tmp_path)
    s = clean_sections()
    s["In Arbeit"] = [
        "| R-0004 | FEAT | Eine Stufe | aktiv (5a gemergt, 5b offen) | kevin | — | — | #7 | — | — |",
        "| R-0010 | BUG | Fertig | pr | kevin | — | — | #7 | — | — |",
    ]
    write(repo, doc(s))
    git(repo, "commit", "-qam", "a stage and a pr")
    p = aged(repo / "ROADMAP.md")
    assert run(p, "sync") == 0
    out = capsys.readouterr().out.splitlines()
    assert "sync: closed R-0010" in out
    assert "sync: PR #7 merged, but R-0004 is aktiv — not closed" in out
    assert placed(p, "R-0004")[1].cells[roadmap.STATUS] == "aktiv (5a gemergt, 5b offen)"


def test_sync_with_only_rows_outside_pr_writes_nothing(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_gh(tmp_path, monkeypatch, MERGED)
    text = CLEAN.replace(
        "| aktiv (T2/5) | kevin 2026-09-01 | — | — | — |",
        "| aktiv (T2/5) | kevin 2026-09-01 | — | — | #7 |",
    )
    p = aged(write(tmp_path, text))
    assert run(p, "sync") == 0
    out = capsys.readouterr().out.splitlines()
    assert out[:2] == [
        "sync: PR #7 merged, but R-0004 is aktiv — not closed",
        "sync: no open row with a merged PR to close (sync closes rows in pr only)",
    ]
    assert p.read_text(encoding="utf-8") == text
    assert not (tmp_path / "ROADMAP.md.bak").exists()


def test_no_commit_in_a_clone_whose_private_dir_is_a_plain_directory(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A second clone of the public repository without its own private repo:
    tasks/private is a plain, ignored directory, and its HEAD is the clone's."""
    clone = tmp_path / "clone"
    clone.mkdir()
    git(clone, "init", "-q")
    git(clone, "config", "user.email", "fixture@example.invalid")
    git(clone, "config", "user.name", "Fixture")
    git(clone, "config", "commit.gpgsign", "false")
    (clone / ".gitignore").write_text("tasks/private/\n", encoding="utf-8")
    git(clone, "add", ".gitignore")
    git(clone, "commit", "-qm", "seed")
    private = clone / "tasks" / "private"
    private.mkdir(parents=True)
    p = aged(write(private, CLEAN))
    head = git(clone, "rev-parse", "HEAD")
    assert add(p, *ADD) == 0
    assert add(p, *ADD, "--dedup-key", "ref:web:src/a.ts:helper") == 4
    assert git(clone, "rev-parse", "HEAD") == head
    assert "is not the root of its own repository — not committed" in capsys.readouterr().err


def test_the_dedup_record_is_written_under_the_lock(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = []

    def probe(path: pathlib.Path, message: str) -> None:
        # Another open file description: a lock held by write() refuses it.
        with open(tmp_path / "ROADMAP.md.lock", "a+") as other:
            try:
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
                held.append(False)
            except BlockingIOError:
                held.append(True)

    monkeypatch.setattr(roadmap, "commit_empty", probe)
    p = aged(write(tmp_path, CLEAN))
    assert add(p, *ADD, "--dedup-key", "ref:web:src/a.ts:helper") == 4
    assert held == [True]


def test_an_id_that_vanished_by_hand_is_not_given_again(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    p = aged(write(tmp_path, CLEAN))
    assert add(p, *ADD) == 0
    # An editor saves an old buffer, well after the 5 s: R-0010 is gone again.
    aged(write(tmp_path, CLEAN))
    assert add(p, *ADD) == 0
    assert capsys.readouterr().out.split() == ["R-0010", "R-0011"]


def test_an_add_rolled_back_by_the_row_count_check_uses_no_id(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Exit 6 undoes the add: the ID it drew was never issued, so the next add
    takes it, not the one after."""
    real = roadmap.write_text

    def loses_the_last_row(path: pathlib.Path, text: str) -> None:
        lines = text.split("\n")
        last = max(i for i, line in enumerate(lines) if line.startswith("| R-"))
        real(path, "\n".join(lines[:last] + lines[last + 1 :]))

    p = aged(write(tmp_path, CLEAN))
    monkeypatch.setattr(roadmap, "write_text", loses_the_last_row)
    assert add(p, *ADD) == 6
    monkeypatch.setattr(roadmap, "write_text", real)
    assert add(p, *ADD) == 0
    assert capsys.readouterr().out.split() == ["R-0010"]


@pytest.mark.parametrize(
    ("key", "ledger", "components"),
    [
        ("reg:web-vitest", "", set()),  # a step, not a component
        ("rel:deps-audit", "", set()),
        ("ref:web:src/a.ts:helper", "", {"web"}),
        ("", "tasks/reg.md", set()),  # Komponente: (aus dem Schritt ableiten)
    ],
)
def test_only_a_real_component_is_a_component(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    key: str,
    ledger: str,
    components: set[str],
) -> None:
    monkeypatch.setattr(roadmap, "ROOT", tmp_path)
    (tmp_path / "tasks").mkdir()
    (tmp_path / "tasks" / "reg.md").write_text(
        "### R1 — x  [ ]\nKomponente: (aus dem Schritt ableiten)\n", encoding="utf-8"
    )
    source = f"weekly 2026-09-25 · Dedup-Key: {key}" if key else "weekly 2026-09-25"
    [(_, r)] = roadmap.Roadmap(
        doc(
            {
                "Neu": [
                    row("R-0010", "neu", "REG", "x", source).replace(
                        "| — | — | — | — |", f"| {ledger or '—'} | — | — | — |", 1
                    )
                ]
            }
        )
    ).rows()
    assert roadmap.components_of(r) == components


# ── next sees ledgers on branches (R-0099) ───────────────────────────────────


def branch_repo(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> pathlib.Path:
    """ROOT as a repository whose main carries no ledger, as after a gate."""
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "fixture@example.invalid")
    git(repo, "config", "user.name", "Fixture")
    git(repo, "config", "commit.gpgsign", "false")
    git(repo, "commit", "-q", "--allow-empty", "-m", "seed")
    monkeypatch.setattr(roadmap, "ROOT", repo)
    return repo


def plan_on(repo: pathlib.Path, branch: str, component: str, path: str = "tasks/x.md") -> None:
    """Commit a ledger on its own branch off main, then go back to main."""
    git(repo, "switch", "-q", "-c", branch, "main")
    (repo / path).parent.mkdir(exist_ok=True)
    (repo / path).write_text(
        f"### T1 — x  [ ]\nKomponente: {component} · Dateien: a\n", encoding="utf-8"
    )
    git(repo, "add", path)
    git(repo, "commit", "-qm", f"plan on {branch}")
    git(repo, "switch", "-q", "main")


def ledger_row(ledger: str, status: str = "freigegeben") -> str:
    return row("R-0022", status, "BUG", "Nur am Branch").replace(
        "| — | — | — | — |", f"| {ledger} | — | — | — |", 1
    )


def components(ledger: str) -> set[str]:
    [(_, r)] = roadmap.Roadmap(doc({"Neu": [ledger_row(ledger, "neu")]})).rows()
    return roadmap.components_of(r)


def test_a_ledger_only_on_a_local_branch_is_read(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = branch_repo(tmp_path, monkeypatch)
    plan_on(repo, "feature/x", "scripts")
    assert not (repo / "tasks" / "x.md").exists()
    assert components("tasks/x.md") == {"scripts"}


def test_a_ledger_only_on_a_remote_branch_is_read(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The worker's clone: main and, after a fetch, origin/* — no local branch."""
    repo = branch_repo(tmp_path, monkeypatch)
    plan_on(repo, "feature/x", "scripts")
    git(repo, "update-ref", "refs/remotes/origin/feature/x", "feature/x")
    git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/feature/x")
    git(repo, "branch", "-q", "-D", "feature/x")
    assert components("tasks/x.md") == {"scripts"}


def test_two_branches_with_different_components_are_the_union(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = branch_repo(tmp_path, monkeypatch)
    plan_on(repo, "feature/x", "scripts")
    plan_on(repo, "harness/x", "web")
    assert components("tasks/x.md") == {"scripts", "web"}


def test_next_skips_a_row_whose_ledger_is_only_on_a_branch(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = branch_repo(tmp_path, monkeypatch)
    plan_on(repo, "feature/x", "scripts")
    s = clean_sections()
    s["Geplant (Stufen in Reihenfolge)"] = [ledger_row("tasks/x.md")]
    p = write(tmp_path, doc(s))
    assert run(p, "next") == 0
    assert capsys.readouterr().out == "R-0022 BUG Nur am Branch (tasks/x.md)\n"
    assert run(p, "next", "--exclude-components", "scripts") == 1


def test_the_callers_git_dir_does_not_move_the_search(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A hook exports GIT_DIR and GIT_INDEX_FILE: the refs are still ROOT's."""
    other = tmp_path / "other"
    other.mkdir()
    git(other, "init", "-q", "-b", "main")
    for key, value in (
        ("user.email", "o@example.invalid"),
        ("user.name", "O"),
        ("commit.gpgsign", "false"),
    ):
        git(other, "config", key, value)
    git(other, "commit", "-q", "--allow-empty", "-m", "seed")
    plan_on(other, "feature/x", "web")
    repo = branch_repo(tmp_path, monkeypatch)
    plan_on(repo, "feature/x", "scripts")
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(other / ".git" / "index"))
    assert components("tasks/x.md") == {"scripts"}


def test_the_callers_git_config_does_not_blind_the_search(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Dotfiles with line numbers, columns or forced colour put something in
    front of every line git grep prints — and ^Komponente: would find nothing."""
    repo = branch_repo(tmp_path, monkeypatch)
    plan_on(repo, "feature/x", "scripts")
    config = tmp_path / "gitconfig"
    config.write_text(
        "[grep]\n\tlineNumber = true\n\tcolumn = true\n[color]\n\tgrep = always\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    assert components("tasks/x.md") == {"scripts"}


def fail_closed_fixture(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, rows: list[str]
) -> pathlib.Path:
    """R-0022's ledger lies nowhere; R-0023's only on feature/x (scripts)."""
    repo = branch_repo(tmp_path, monkeypatch)
    plan_on(repo, "feature/x", "scripts")
    s = clean_sections()
    s["Geplant (Stufen in Reihenfolge)"] = rows
    return write(tmp_path, doc(s))


GONE = ledger_row("tasks/gone.md")
ON_BRANCH = ledger_row("tasks/x.md").replace("| R-0022 |", "| R-0023 |")
SKIPPED = (
    "next: R-0022 skipped — ledger tasks/gone.md not found in the tree or on any branch"
    " (git fetch?)\n"
)


def test_a_ledger_found_nowhere_is_skipped_under_an_exclusion_and_named(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    p = fail_closed_fixture(tmp_path, monkeypatch, [GONE, ON_BRANCH])
    assert run(p, "next", "--exclude-components", "web") == 0
    out = capsys.readouterr()
    # R-0023's ledger is only on a branch: found, and scripts is not excluded.
    assert out.out == "R-0023 BUG Nur am Branch (tasks/x.md)\n"
    assert out.err == SKIPPED


def test_without_an_exclusion_a_ledger_found_nowhere_is_handed_out(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    p = fail_closed_fixture(tmp_path, monkeypatch, [GONE, ON_BRANCH])
    assert run(p, "next") == 0
    out = capsys.readouterr()
    assert out.out == "R-0022 BUG Nur am Branch (tasks/gone.md)\n"
    assert out.err == ""


def test_a_ledger_found_nowhere_as_the_only_row_is_exit_1(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    p = fail_closed_fixture(tmp_path, monkeypatch, [GONE])
    assert run(p, "next", "--exclude-components", "web") == 1
    assert capsys.readouterr().err == SKIPPED + "next: no freigegeben row is ready\n"


@pytest.mark.parametrize("ledger", ["—", "wochenlauf-gruen", "/nowhere/tasks/gone.md"])
def test_only_a_repository_path_is_fail_closed(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    ledger: str,
) -> None:
    p = fail_closed_fixture(tmp_path, monkeypatch, [ledger_row(ledger)])
    assert run(p, "next", "--exclude-components", "web") == 0
    out = capsys.readouterr()
    assert out.out.startswith("R-0022 BUG Nur am Branch")
    assert out.err == ""


# ── a merged ledger is never handed to a new train (R-1291) ──────────────────


def merged_ledger(repo: pathlib.Path, path: str = "tasks/alt.md") -> None:
    """Commit a ledger on main and point origin/main at it, as after a merge."""
    (repo / path).parent.mkdir(exist_ok=True)
    (repo / path).write_text("### T1 — x  [x]\n", encoding="utf-8")
    git(repo, "add", path)
    git(repo, "commit", "-qm", "merged train")
    git(repo, "update-ref", "refs/remotes/origin/main", "main")


def test_status_refuses_a_ledger_that_is_on_origin_main(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """R-1216 got tasks/kern-ca-7.md, merged before; its plan overwrote the
    spec, the ledger and an unreleased changelog fragment of the old train."""
    merged_ledger(branch_repo(tmp_path, monkeypatch))
    p = aged(write(tmp_path, CLEAN))
    assert status(p, "R-0005", "geplant", "--ledger", "tasks/alt.md") == 2
    assert "tasks/alt.md" in capsys.readouterr().err
    assert placed(p, "R-0005")[1].cells[roadmap.LEDGER] == "—"


def test_status_refuses_a_merged_ledger_written_another_way(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """` ./tasks//alt.md` names tasks/alt.md: it passed the check before (R-1314)."""
    merged_ledger(branch_repo(tmp_path, monkeypatch))
    p = aged(write(tmp_path, CLEAN))
    assert status(p, "R-0005", "geplant", "--ledger", " ./tasks//alt.md ") == 2
    assert (
        add(p, "--class", "BUG", "--title", "x", "--source", "s", "--ledger", "./tasks/alt.md") == 2
    )
    assert placed(p, "R-0005")[1].cells[roadmap.LEDGER] == "—"
    assert status(p, "R-0005", "geplant", "--ledger", " ./tasks//neu.md ") == 0
    assert placed(p, "R-0005")[1].cells[roadmap.LEDGER] == "tasks/neu.md"


def test_add_refuses_a_ledger_that_is_on_origin_main(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    merged_ledger(branch_repo(tmp_path, monkeypatch))
    p = aged(write(tmp_path, CLEAN))
    rows = len(roadmap.Roadmap(p.read_text(encoding="utf-8")).rows())
    assert (
        add(p, "--class", "BUG", "--title", "x", "--source", "s", "--ledger", "tasks/alt.md") == 2
    )
    assert len(roadmap.Roadmap(p.read_text(encoding="utf-8")).rows()) == rows


def test_status_keeps_a_merged_ledger_its_row_already_names(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The row of the merged train itself may still pass its ledger along."""
    repo = branch_repo(tmp_path, monkeypatch)
    p = aged(write(tmp_path, CLEAN))
    assert status(p, "R-0005", "geplant", "--ledger", "tasks/alt.md") == 0
    merged_ledger(repo)
    aged(p)
    assert status(p, "R-0005", "geplant", "--ledger", "tasks/alt.md") == 0
    assert placed(p, "R-0005")[1].cells[roadmap.LEDGER] == "tasks/alt.md"


def test_status_takes_a_ledger_that_is_only_on_a_branch(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A train still on its branch takes more rows; only main is history."""
    repo = branch_repo(tmp_path, monkeypatch)
    git(repo, "update-ref", "refs/remotes/origin/main", "main")
    plan_on(repo, "feature/zug", "scripts", "tasks/zug.md")
    p = aged(write(tmp_path, CLEAN))
    assert status(p, "R-0005", "geplant", "--ledger", "tasks/zug.md") == 0
    assert placed(p, "R-0005")[1].cells[roadmap.LEDGER] == "tasks/zug.md"


def test_status_takes_any_ledger_without_origin_main(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No remote, no history to protect: a clone without origin is no refusal."""
    repo = branch_repo(tmp_path, monkeypatch)
    merged_ledger(repo)
    git(repo, "update-ref", "-d", "refs/remotes/origin/main")
    p = aged(write(tmp_path, CLEAN))
    assert status(p, "R-0005", "geplant", "--ledger", "tasks/alt.md") == 0


# ── the wake condition of zurückgestellt (R-1780) ─────────────────────────────


def deferred_doc(depends: str = "—", dep_status: str = "geplant") -> str:
    """R-0030 is deferred and waits on R-0031 (or on nothing)."""
    s = clean_sections()
    s["Zurückgestellt"].append(row("R-0030", "zurückgestellt (wartet)", "FEAT", depends=depends))
    home = "Geplant (Stufen in Reihenfolge)"
    if dep_status in roadmap.CLOSED:
        home = "Abgeschlossen (letzte 7 Tage)"
        dep_status = f"{dep_status} 2026-09-24"
    s[home].append(row("R-0031", dep_status, "FEAT", "Die Voraussetzung"))
    return doc(s)


def points(p: pathlib.Path) -> list[str]:
    return roadmap.next_up(roadmap.Roadmap(p.read_text(encoding="utf-8")))


def test_deferring_without_a_wake_condition_is_exit_2(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    p = aged(write(tmp_path, CLEAN))
    before = p.read_text(encoding="utf-8")
    assert status(p, "R-0003", "zurückgestellt", "--note", "später") == 2
    assert "--until" in capsys.readouterr().err
    assert p.read_text(encoding="utf-8") == before


def test_until_a_row_and_a_date_land_in_haengt_ab_von(tmp_path: pathlib.Path) -> None:
    p = aged(write(tmp_path, CLEAN))
    args = ("--until", "R-0004", "--until", "2026-10-15", "--note", "nach R-0004")
    assert status(p, "R-0003", "zurückgestellt", *args) == 0
    section, r = placed(p, "R-0003")
    assert section == "Zurückgestellt"
    assert r.cells[roadmap.DEPENDS] == "R-0004, ab 2026-10-15"
    assert r.cells[roadmap.STATUS] == "zurückgestellt (nach R-0004)"
    assert findings(p.read_text(encoding="utf-8")) == []


def test_until_on_a_deferred_row_adds_rows_and_replaces_the_date(tmp_path: pathlib.Path) -> None:
    p = aged(write(tmp_path, CLEAN))
    assert status(p, "R-0009", "zurückgestellt", "--until", "R-0004", "--until", "2026-11-01") == 0
    assert placed(p, "R-0009")[1].cells[roadmap.DEPENDS] == "R-0001, R-0004, ab 2026-11-01"


def test_a_deferred_row_with_a_condition_takes_a_new_note_alone(tmp_path: pathlib.Path) -> None:
    p = aged(write(tmp_path, CLEAN))
    assert status(p, "R-0009", "zurückgestellt", "--note", "neu begründet") == 0
    assert placed(p, "R-0009")[1].cells[roadmap.DEPENDS] == "R-0001, ab 2026-12-01"


@pytest.mark.parametrize(
    ("args", "says"),
    [
        (("R-0003", "zurückgestellt", "--until", "R-0099"), "no row R-0099"),
        (("R-0003", "zurückgestellt", "--until", "R-0003"), "cannot wait for itself"),
        (("R-0003", "zurückgestellt", "--until", "2026-09-25"), "not after today"),
        (("R-0003", "zurückgestellt", "--until", "2026-02-30"), "R-nnnn or JJJJ-MM-TT"),
        (("R-0003", "zurückgestellt", "--until", "bald"), "R-nnnn or JJJJ-MM-TT"),
        (("R-0003", "blockiert", "--until", "R-0004"), "not of blockiert"),
    ],
    ids=["unknown-row", "itself", "today", "no-date", "no-form", "other-status"],
)
def test_a_wake_condition_that_cannot_be_checked_is_exit_2(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str], args: tuple[str, ...], says: str
) -> None:
    p = aged(write(tmp_path, CLEAN))
    before = p.read_text(encoding="utf-8")
    assert status(p, *args) == 2
    assert says in capsys.readouterr().err
    assert p.read_text(encoding="utf-8") == before


def test_until_names_itself_in_the_commit(tmp_path: pathlib.Path) -> None:
    repo = fixture_repo(tmp_path)
    p = aged(repo / "ROADMAP.md")
    assert status(p, "R-0003", "zurückgestellt", "--until", "R-0004") == 0
    subject = git(repo, "log", "--format=%s", "-1").strip()
    assert subject == "roadmap: status R-0003 zurückgestellt --until R-0004"


def test_a_closed_row_wakes_the_deferred_one_without_changing_it(tmp_path: pathlib.Path) -> None:
    p = aged(write(tmp_path, deferred_doc("R-0031", dep_status="freigegeben")))
    assert status(p, "R-0031", "aktiv") == 0
    assert not any("Wieder fällig" in line for line in points(p))
    for step in ("bereit", "pr", "abgeschlossen"):
        assert status(p, "R-0031", step) == 0
    assert "2. Wieder fällig: R-0030 (R-0031 abgeschlossen)" in points(p)
    assert placed(p, "R-0030")[1].cells[roadmap.STATUS] == "zurückgestellt (wartet)"


def test_a_rejected_row_wakes_too(tmp_path: pathlib.Path) -> None:
    p = aged(write(tmp_path, deferred_doc("R-0031", dep_status="abgelehnt")))
    assert status(p, "R-0004", "aktiv", "--note", "T3/5") == 0
    assert any(line.endswith("Wieder fällig: R-0030 (R-0031 abgelehnt)") for line in points(p))


def test_a_date_wakes_once_it_is_reached(tmp_path: pathlib.Path) -> None:
    p = aged(write(tmp_path, deferred_doc("ab 2026-10-01")))
    assert run(p, "status", "R-0004", "aktiv", "--note", "T3/5", today="2026-09-30") == 0
    assert not any("Wieder fällig" in line for line in points(p))
    aged(p)
    assert run(p, "status", "R-0004", "aktiv", "--note", "T4/5", today="2026-10-01") == 0
    assert any(line.endswith("Wieder fällig: R-0030 (2026-10-01 erreicht)") for line in points(p))


def test_a_row_and_a_date_both_have_to_hold(tmp_path: pathlib.Path) -> None:
    p = aged(write(tmp_path, deferred_doc("R-0031, ab 2026-10-01", dep_status="abgeschlossen")))
    assert run(p, "status", "R-0004", "aktiv", "--note", "T3/5", today="2026-09-30") == 0
    assert not any("Wieder fällig" in line for line in points(p))


def test_lint_names_a_deferred_row_without_a_wake_condition() -> None:
    text = deferred_doc()
    assert findings(text) == [
        f"R-0030 line {line_of(text, '| R-0030 |')}: zurückgestellt without a wake condition "
        "in 'Hängt ab von' (status … zurückgestellt --until R-nnnn|JJJJ-MM-TT)"
    ]
