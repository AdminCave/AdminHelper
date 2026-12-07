<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-ca-16 — Erneuerung nur mit Besitznachweis — Task-Ledger
Status: erledigt · Branch: feature/kern-ca-16 · Review: am Ende
Spec: docs/features/kern-ca-16.md (Roadmap R-1843)
Heavy: linux-full — apps/ca-issuer und der Stack-Test der Erneuerung durchs Gateway; Merge erst nach dem Tag von 0.48.3
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

## Entscheidungen
- Kevin 2026-11-27: diktiert (ab dem übernächsten Release nach R-1812 ein Renew ohne `proof` ablehnen).
- Kevin 2026-12-07: jetzt planen, Merge nach dem Tag von 0.48.3.
- Ablehnung im Issuer (`IssuanceError`, `403`) statt Pflichtfeld im Schema (`422`): ein alter Client bekommt dieselbe
  Antwortklasse wie jeder abgelehnte Renew, und die Log-Zeile nennt CN und Scope.

## Tasks

### T1 — R-1843: ca-issuer lehnt Renew ohne proof ab  [x]
Komponente: ca-issuer · Dateien: apps/ca-issuer/app/issuer.py, apps/ca-issuer/app/main.py, apps/ca-issuer/tests/test_enroll_renew.py, apps/ca-issuer/tests/test_trust_generation.py, docs/developer/index.html, docs/en/developer/index.html, docs/admin/frp-tunnel.html, docs/en/admin/frp-tunnel.html, changelog.d/kern-ca-16.md, apps/ca-issuer/tests/client_keys.py, apps/ca-issuer/tests/test_gateway_peer.py
Evidenz: run.sh[quick] ca-issuer: 4 passed, 0 failed, 14 skipped @4c282eec0 2026-12-07T13:12:06+01:00
Review: am Ende (Branch-Review)
Änderung: `Issuer.renew` wirft ohne `proof` `IssuanceError` (403) und loggt CN und Scope; der Test des Übergangs wird
zum Test der Ablehnung (vorher rot), jeder andere Renew in den Tests trägt einen gültigen Nachweis. Doku und Fragment
(`### Changed`: Clients älter als 0.48.0 erneuern nicht mehr, zuerst heben).
Verify: bash scripts/dev/verify.sh ca-issuer --strict
Doku: docs/developer/index.html, docs/en/developer/index.html, docs/admin/frp-tunnel.html, docs/en/admin/frp-tunnel.html, changelog.d/kern-ca-16.md

### T2 — R-1843: Stack-Test erneuert mit Nachweis  [x]
Komponente: scripts · Dateien: scripts/tests/integration_stack_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @5ff3a631f 2026-12-07T13:25:40+01:00
Review: am Ende (Branch-Review)
Änderung: Schritt 8 und `renew_with` signieren `RENEW_PROOF_PREFIX` plus DER der CSR mit dem Schlüssel des
vorgelegten Zertifikats (`openssl dgst -sha256 -sign`) und senden `proof`. Den echten Lauf fährt der Job
integration-stack der PR-CI.
Verify: bash scripts/dev/verify.sh scripts --strict
Doku: keine (Test)
Abhängt von: T1
