<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-deps-9 — Task-Ledger
Status: erledigt · Branch: feature/kern-deps-9 · Review: am Ende
Spec: docs/features/kern-deps-9.md (Roadmap R-1913)
Heavy: linux-full — Web-Lockfile geht in den Image-Build (npm ci); kein Stack-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

## Entscheidungen
- Kevin 2026-12-01 R-1913: angenommen, gleich bauen; R-1914 (roter Audit-Lauf) schließt mit dem Fix.
- Nur `npm audit fix --package-lock-only` ohne `--force`: die 14 moderaten Funde in `apps/desktop/e2e` brauchen einen
  Major-Sprung der wdio-Kette und liegen unter `--audit-level=high`; sie gehen als eigene Roadmap-Zeile weiter.

## Tasks

### T1 — R-1913: Web-Lockfile über die Advisory-Grenze heben  [x]
Komponente: web · Dateien: apps/web/package-lock.json
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @9155951dc 2026-12-01T08:57:08+01:00
Review: am Ende (Branch-Review)
Änderung: `npm audit fix --package-lock-only` in `apps/web` (u. a. `cross-spawn` 7.1.2, `eslint` 10.16.0,
`typescript-eslint` 8.74.0, `minimatch` 11.0.10), keine Änderung an `package.json`; `npm audit` meldet keine
Vulnerability mehr.
Beweis: Dependency Audit 2026-12-01 (gh run 46599667027, Job npm audit (web + desktop-ui)): 10 vulnerabilities,
1 critical; Probe auf Kopien der Lockfiles: nach dem Fix 0.
HEAD: 3879bd424
Verify: bash scripts/dev/verify.sh web --strict
Doku: → T3

### T2 — R-1913: Desktop-UI-Lockfile über die Advisory-Grenze heben  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/package-lock.json
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @c8068e47c 2026-12-01T09:08:40+01:00
Review: am Ende (Branch-Review)
Änderung: wie T1 in `apps/desktop/ui` (dieselben Versionen); `npm audit` meldet keine Vulnerability mehr.
Beweis: wie T1 (10 vulnerabilities, 1 critical).
HEAD: 3879bd424
Verify: bash scripts/dev/verify.sh desktop-ui --strict
Doku: → T3

### T3 — R-1913: e2e-Lockfile unter die Gate-Schwelle bringen  [x]
Komponente: desktop-e2e · Dateien: apps/desktop/e2e/package-lock.json, changelog.d/kern-deps-9.md
Evidenz: run.sh[quick] desktop-e2e: 1 passed, 0 failed, 17 skipped @004ec1c77 2026-12-01T09:12:40+01:00
Review: am Ende (Branch-Review)
Änderung: `npm audit fix --package-lock-only` ohne `--force` in `apps/desktop/e2e` (`cross-spawn` 7.1.2, `eslint`
10.16.0, `glob` 13.0.7); `npm audit --audit-level=high` grün, moderate Reste siehe Entscheidungen. Fragment
`changelog.d/kern-deps-9.md` unter `### Security` für alle drei Lockfiles.
Beweis: wie T1 (17 vulnerabilities, 1 critical).
HEAD: 3879bd424
Verify: bash scripts/dev/verify.sh desktop-e2e --strict
Doku: changelog.d/kern-deps-9.md
