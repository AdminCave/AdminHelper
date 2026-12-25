<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-ca-17 — CA-Issuer: Schlüsseltyp, Erneuerungsquote, Root-Passphrase — Task-Ledger
Status: erledigt · Branch: feature/kern-ca-17 · Review: pro Task
Spec: docs/features/kern-ca-17.md (Roadmap R-2016, R-2018, R-2019)
Heavy: linux-full — apps/ca-issuer (Enrollment und Erneuerung im Sammellauf)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — CSR nur mit ECDSA P-256  [x]
Komponente: ca-issuer · Dateien: apps/ca-issuer/app/pki.py, apps/ca-issuer/tests/test_pki.py, apps/ca-issuer/tests/test_enroll_renew.py, tasks/kern-ca-17.md, apps/ca-issuer/app/issuer.py
Evidenz: run.sh[quick] ca-issuer: 3 passed, 0 failed, 15 skipped @0f26dd9a9 2026-12-10T06:12:49+01:00
Review: approve (.ah-out/review/kern-ca-17/T1.verdict.json)
Änderung: R-2016: `sign_leaf` nimmt nur einen `ec.EllipticCurvePublicKey` auf `pki.CURVE` an, sonst `ValueError`
(die Aufrufer in `issuer.py` machen daraus 403). Tests: RSA- und P-384-CSR abgelehnt, P-256 signiert, über die API 403.
Verify: bash scripts/dev/verify.sh ca-issuer --strict -- tests/test_pki.py tests/test_enroll_renew.py
Doku: → T4

### T2 — Erneuerungen je Gerätelinie begrenzen  [x]
Komponente: ca-issuer · Dateien: apps/ca-issuer/app/db.py, apps/ca-issuer/app/tokens.py, apps/ca-issuer/tests/test_db_token_store.py, apps/ca-issuer/tests/test_enroll_renew.py, tasks/kern-ca-17.md
Evidenz: run.sh[quick] ca-issuer: 3 passed, 0 failed, 15 skipped @634be2ed4 2026-12-10T06:15:41+01:00
Review: approve (.ah-out/review/kern-ca-17/T2.verdict.json)
Änderung: R-2018: `DbTokenStore.renew` zählt unter der Zeilensperre die Zertifikate der Linie mit `created_at` in den
letzten 24 h; ab `RENEWALS_PER_LINE` (10) je `RENEWAL_WINDOW` `RenewalRefused`. `InMemoryTokenStore.renew` gleich. Tests für
beide Stores (Grenze erreicht, ältere Zeilen zählen nicht, andere Linie unberührt).
Verify: bash scripts/dev/verify.sh ca-issuer --strict -- tests/test_db_token_store.py tests/test_enroll_renew.py
Doku: → T4

### T3 — Neue Root-Passphrase: Mindestlänge, Terminal-Eingabe getrimmt  [x]
Komponente: ca-issuer · Dateien: apps/ca-issuer/app/pki.py, apps/ca-issuer/app/storage.py, apps/ca-issuer/app/rotation.py, apps/ca-issuer/app/cli.py, apps/ca-issuer/tests/test_storage.py, apps/ca-issuer/tests/test_rotation.py, apps/ca-issuer/tests/test_root_rollover.py, apps/ca-issuer/tests/test_cli.py, tasks/kern-ca-17.md, apps/ca-issuer/tests/renewal.py, apps/ca-issuer/tests/test_enroll_renew.py, apps/ca-issuer/tests/test_frps_cert.py, apps/ca-issuer/tests/test_gateway_cert.py, apps/ca-issuer/tests/test_inventory.py, apps/ca-issuer/tests/test_trust.py, apps/ca-issuer/tests/test_trust_generation.py
Evidenz: run.sh[quick] ca-issuer: 4 passed, 0 failed, 14 skipped @776daa262 2026-12-10T06:22:22+01:00
Review: approve (.ah-out/review/kern-ca-17/T3.verdict.json)
Änderung: R-2019: `ensure_hierarchy` (Erstanlage des Root) und `stage_root` verlangen mindestens
`MIN_ROOT_PASSPHRASE_LEN` (20) Zeichen; das Laden eines bestehenden Root prüft die Länge nicht. `_ask_passphrase`
trimmt wie `config._secret`. Test-Fixtures mit kürzeren Passphrasen werden verlängert.
Verify: bash scripts/dev/verify.sh ca-issuer --strict
Doku: → T4

### T4 — Doku und Changelog  [x]
Komponente: scripts · Dateien: docs/admin/installation.html, docs/en/admin/installation.html, docs/admin/betrieb.html, docs/en/admin/operations.html, changelog.d/kern-ca-17.md, tasks/kern-ca-17.md, docs/features/kern-ca-17.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @48517bfc9 2026-12-10T06:27:39+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Mindestlänge der Root-Passphrase (Erstanlage, `stage`), Schlüsseltyp der Clients, Erneuerungsgrenze;
Changelog-Fragment (umlautfrei, neutral).
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: die genannten Dateien
Task-Review: am Ende

## Entscheidungen
- 2026-12-10: Quote 10 Erneuerungen je Linie in 24 h statt Mindestalter (Spec, Trade-offs).
- 2026-12-10: KDF-Format von `root.key.enc` nicht in diesem Zug; Frage an Kevin, eigene Roadmap-Zeile.
- T3: die kurzen Passphrasen stecken in elf Testdateien; die Task nimmt sie alle auf und fährt deshalb die ganze ca-issuer-Suite als Verify. `stage_root` prüft die Länge vor dem Zustand der Erneuerung (ohne Lock).
