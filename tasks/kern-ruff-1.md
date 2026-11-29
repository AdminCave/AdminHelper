<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-ruff-1 — ruff: die Standardregeln seit 0.16 übernehmen — Task-Ledger
Status: geplant · Branch: feature/kern-ruff-1 · Review: pro Task
Spec: docs/features/kern-ruff-1.md (Roadmap R-1189)
Heavy: linux-full — Server, Monitoring und CA-Issuer geändert (Sammellauf)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

## Entscheidungen
- Kevin 2026-11-09: R-1189 nach 0.47.0 als eigener Zug; 2026-11-26: eigener Zug kern-ruff-1.
- Regelbewertung in der Spec (Abschnitt „Bewertung je Regel“): Standard plus `ignore` für UP031, PLW1510, BLE001,
  ISC004, RUF012; B008 mit `extend-immutable-calls` für das FastAPI-Muster.

### T1 — R-1189: apps/server und apps/pycommon unter dem Zielsatz  [ ]
Komponente: server · Dateien: apps/server, apps/pycommon
Änderung: Sichere Autofixes (`ruff check --fix` mit dem Prüfbefehl der Spec), danach die Handfixes der übernommenen Regeln; `ruff format`. Mehr als acht Dateien: mechanische Umformung, ein Regelsatz. Der Prüfbefehl der Spec ist für beide Pfade sauber.
Verify: bash scripts/dev/verify.sh server --strict
Doku: → T5

### T2 — R-1189: apps/monitoring unter dem Zielsatz  [ ]
Komponente: monitoring · Dateien: apps/monitoring
Änderung: wie T1 für `apps/monitoring`.
Verify: bash scripts/dev/verify.sh monitoring --strict
Doku: → T5

### T3 — R-1189: apps/ca-issuer und scripts ohne Harness unter dem Zielsatz  [ ]
Komponente: ca-issuer · Dateien: apps/ca-issuer
Änderung: wie T1 für `apps/ca-issuer`. Unter `scripts/` trifft außerhalb des Harness nur `scripts/tests/upgrade_exceptions.py` (PIE810); das fixt T5 mit.
Verify: bash scripts/dev/verify.sh ca-issuer --strict
Doku: → T5

### T4 — R-1189: Harness-Pfade unter dem Zielsatz  [?] (Harness-Pfade scripts/dev, scripts/vm bereinigen oder per per-file-ignores beim alten Satz lassen?)
Komponente: scripts · Dateien: scripts/dev, scripts/vm
Änderung: Die 21 Treffer unter `scripts/dev/` und `scripts/vm/` wie T1 beheben (FURB167, RUF100, UP037 per Autofix; PIE810, EXE001, C402, RUF015, S110, SIM117 von Hand).
Verify: bash scripts/dev/verify.sh scripts --strict
Doku: keine (intern)

### T5 — R-1189: ruff.toml auf den Standard, Doku  [ ]
Komponente: scripts · Dateien: ruff.toml, DEVELOPMENT.md, scripts/tests/upgrade_exceptions.py
Änderung: `select` entfällt; `ignore` mit den fünf Regeln und je einem Grund, `lint.flake8-bugbear.extend-immutable-calls`; ohne T4 `per-file-ignores` für `scripts/dev/**` und `scripts/vm/**` mit den dort treffenden Regeln. PIE810 in `upgrade_exceptions.py`. `DEVELOPMENT.md` nennt den Regelsatz. `ruff check` über alle fünf Pfade ist sauber.
Verify: bash scripts/dev/verify.sh scripts --strict
Doku: DEVELOPMENT.md
Abhängt von: T1, T2, T3
