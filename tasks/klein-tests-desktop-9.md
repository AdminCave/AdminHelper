<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-desktop-9 — Testcode-Audit Desktop-Backend, Teil 9 — Task-Ledger
Status: erledigt · Branch: feature/klein-tests-desktop-9 · Review: am Ende
Spec: docs/features/klein-tests-desktop-9.md (Roadmap R-2262, R-2263, R-2342)
Heavy: none — nur Rust-Testcode unter apps/desktop/src-tauri, hermetisch
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2342 — Host-Alphabet, Klammerwerte und `@`-Regel  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/validation.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @9f87fd4bc 2026-12-10T06:57:31+01:00
Review: am Ende (Branch-Review)
Beweis: Testcode-Audit 2026-12-09 TRS-06 · Dedup-Key: ref:desktop:validation.rs:testaudit-2026-12-09-trs-06
Änderung: `validate_host` lehnt jedes Zeichen außerhalb des Host-Alphabets ab (25 Zeichen, je mitten in einem sonst gültigen Namen) und beurteilt einen Wert in Klammern wie einen ohne; `validate_proxy_path` lehnt ein `@` überall im Pfad ab. Gegenprobe: ein erweitertes Host-Alphabet und der Wegfall der `@`-Regel machen je einen Test rot.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- validation::
Doku: keine (nur Tests)

### T2 — R-2263 — RDP-Argumente und Passwort nur über stdin  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/connection/rdp.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @d67ced2da 2026-12-10T06:57:42+01:00
Review: am Ende (Branch-Review)
Beweis: Testcode-Audit 2026-12-09 TRS-04 · Dedup-Key: bug:desktop:rdp.rs:testaudit-2026-12-09-trs-04
Änderung: `password_never_in_argv` hält die ganze Argumentliste von `build_rdp_args` fest statt nur das Fehlen von `/p:`; neu: `/cert:tofu` ist das einzige Plus bei `trust_cert`, leere Nutzer/Domäne ergeben keinen Schalter; `check_rdp_auth` läuft gegen ein Skript als xfreerdp, das Argumente und stdin aufzeichnet (Schalter genau, Passwort mit Zeilenende auf stdin, nie in argv). Gegenprobe: ein zusätzliches Argument, ein zweites `/cert`-Argument und der Wegfall von `/from-stdin:force` machen je einen Test rot.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- connection::rdp
Doku: keine (nur Tests)

### T3 — R-2262 — `redeem` gegen einen Stub-Server  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/enrollment.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @88c986ae0 2026-12-10T06:57:48+01:00
Review: am Ende (Branch-Review)
Beweis: Testcode-Audit 2026-12-09 TRS-02 · Dedup-Key: bug:desktop:enrollment.rs:testaudit-2026-12-09-trs-02
Änderung: Drei Tests über den vorhandenen Loopback-Helfer `answer_once`: Erfolg (POST an den Endpunkt, JSON, beide Ketten), Ablehnung (Status in der Meldung, Geheimnisse im Body maskiert) und eine Antwort mit leerer `fullchain` oder `chain`. Gegenprobe: ohne die Leer-Prüfung und ohne `redact_body` wird je ein Test rot.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- enrollment::
Doku: keine (nur Tests)

### T4 — R-2263, R-2262 — Abschlussprüfung: Frist 30 s, ehrlicher Testname  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/connection/rdp.rs, apps/desktop/src-tauri/src/enrollment.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @f8f6849ef 2026-12-10T07:08:25+01:00
Review: am Ende (Branch-Review)
Beweis: Abschlussprüfung 2026-12-10 (wichtig 1, Nit 2)
Änderung: Die Frist von `check_rdp_auth` in `run_auth_probe` ist 30 s statt 10 s; der Redeem-Test heißt nach dem, was er prüft (Methode, Pfad, Content-Type, Ketten).
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- connection::rdp
Doku: keine (nur Tests)

## Entscheidungen
