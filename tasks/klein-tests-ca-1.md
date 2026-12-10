<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-ca-1 — Testcode-Audit CA-Issuer — Task-Ledger
Status: erledigt · Branch: feature/klein-tests-ca-1 · Review: am Ende
Spec: docs/features/klein-tests-ca-1.md (Roadmap R-2256, R-2257, R-2319, R-2320, R-2321, R-2322, R-2323, R-2399)
Heavy: none — nur pytest-Testcode unter apps/ca-issuer/tests, hermetisch
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2257, R-2322 — Log ohne URL und Mock ohne geschluckten AssertionError  [x]
Komponente: ca-issuer · Dateien: apps/ca-issuer/tests/test_inventory.py, apps/ca-issuer/tests/test_cli.py
Evidenz: run.sh[quick] ca-issuer: 3 passed, 0 failed, 15 skipped @f87e6fce1 2026-12-10T05:41:18+01:00
Review: am Ende (Branch-Review)
Beweis: Testcode-Audit 2026-12-09 TPW-04/20
Änderung: Der Mock zählt Aufrufe statt zu werfen; der DB-Fehler enthält die URL und das Log zeigt nur den Fehlertyp. Gegenprobe: `exc` statt Typ geloggt, Kurzschluss ohne URL entfernt, `_read_register` in `status` ohne Erneuerung: jeweils rot.
Verify: bash scripts/dev/verify.sh ca-issuer --strict -- tests/test_inventory.py tests/test_cli.py
Doku: keine (nur Tests)

### T2 — R-2321 — KeyUsage und Kritikalität je Zertifikatsart  [x]
Komponente: ca-issuer · Dateien: apps/ca-issuer/tests/test_pki.py
Evidenz: run.sh[quick] ca-issuer: 3 passed, 0 failed, 15 skipped @abf6b4f32 2026-12-10T05:41:29+01:00
Review: am Ende (Branch-Review)
Beweis: Testcode-Audit 2026-12-09 TPW-19
Änderung: Root, Intermediate, Cross-Zertifikat, Client- und Server-Blatt tragen ihr KeyUsage-Profil, kritisch markiert. Gegenprobe: vier Mutationen in `pki.py` (Blatt mit `key_cert_sign`, Blatt/Cross/Intermediate nicht kritisch): rot.
Verify: bash scripts/dev/verify.sh ca-issuer --strict -- tests/test_pki.py
Doku: keine (nur Tests)

### T3 — R-2319 — conftest hermetisch  [x]
Komponente: ca-issuer · Dateien: apps/ca-issuer/tests/conftest.py, apps/ca-issuer/tests/test_conftest_env.py
Evidenz: run.sh[quick] ca-issuer: 3 passed, 0 failed, 15 skipped @f1baab91a 2026-12-10T05:41:35+01:00
Review: am Ende (Branch-Review)
Beweis: Testcode-Audit 2026-12-09 TPW-17
Änderung: Die Liste der gelesenen Variablen wird vor jedem Lauf geleert; ein Test vergleicht sie mit `app/*.py` und fährt einen Subprozess mit vergifteter Umgebung. Neue Datei mit SPDX-Header. Gegenprobe: Variable aus der Liste, Löschschleife, DATABASE_URL-Pop, Zusatzname: rot.
Verify: bash scripts/dev/verify.sh ca-issuer --strict -- tests/conftest.py tests/test_conftest_env.py
Doku: keine (nur Tests)

### T4 — R-2256 — Fuzz-Kontext mit echtem Blatt  [x]
Komponente: ca-issuer · Dateien: apps/ca-issuer/tests/test_schemathesis.py
Evidenz: run.sh[quick] ca-issuer: 4 passed, 0 failed, 14 skipped @03607287e 2026-12-10T05:42:22+01:00
Review: am Ende (Branch-Review)
Beweis: Testcode-Audit 2026-12-09 TPW-03
Änderung: Das Blatt kommt aus `POST /enroll`; ein Lebensbeweis-Test ruft `/trust` mit dem Kontext. Gegenprobe: mit dem selbstsignierten Blatt rot.
Verify: bash scripts/dev/verify.sh ca-issuer --strict
Doku: keine (nur Tests)

### T5 — R-2320, R-2399 — Fristen 30 s, Sperre sichtbar, 403 statt 4xx, Port, Tautologie  [x]
Komponente: ca-issuer · Dateien: apps/ca-issuer/tests/test_db_token_store.py, apps/ca-issuer/tests/test_enroll_renew.py, apps/ca-issuer/tests/test_entrypoint.py, apps/ca-issuer/tests/test_frps_cert.py
Evidenz: run.sh[quick] ca-issuer: 3 passed, 0 failed, 15 skipped @1f9dcceb5 2026-12-10T05:42:35+01:00
Review: am Ende (Branch-Review)
Beweis: Testcode-Audit 2026-12-09 TPW-18/24
Änderung: Wartestellen 30 s; die Sperre wird über `pg_stat_activity` bewiesen statt über `sleep`; der Thread-Test startet über eine Barriere; drei 4xx-Bereiche sind 403; uvicorn-Log im Test; die Tautologie ist ein Bündel-Test. Gegenprobe: `with_for_update` weg, unsicherer `consume`, `--no-proxy-headers` weg, Blatt von fremder Intermediate: rot.
Verify: bash scripts/dev/verify.sh ca-issuer --strict -- tests/test_db_token_store.py tests/test_enroll_renew.py tests/test_entrypoint.py tests/test_frps_cert.py
Doku: keine (nur Tests)

### T6 — R-2323, R-2399 — Re-Mint-Schwelle, kaputtes PEM, Verweigerungen der Rotation, umask  [x]
Komponente: ca-issuer · Dateien: apps/ca-issuer/tests/test_gateway_cert.py, apps/ca-issuer/tests/test_root_rollover.py
Evidenz: run.sh[quick] ca-issuer: 3 passed, 0 failed, 15 skipped @ae42ba50c 2026-12-10T05:42:45+01:00
Review: am Ende (Branch-Review)
Beweis: Testcode-Audit 2026-12-09 TPW-23/24
Änderung: Schwelle bei 45 % und 55 % der Laufzeit, abgeschnittenes PEM; drei Verweigerungen ändern nichts (alte Root, neue Root noch nicht gültig, finish mit alter Root); umask 022 gepinnt. Gegenprobe: Schwelle 0.6, `ValueError` entfernt, die drei Prüfungen in `rotation.py` ausgeschaltet: rot.
Verify: bash scripts/dev/verify.sh ca-issuer --strict -- tests/test_gateway_cert.py tests/test_root_rollover.py
Doku: keine (nur Tests)

## Entscheidungen
