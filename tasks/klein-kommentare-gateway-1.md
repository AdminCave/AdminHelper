<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-kommentare-gateway-1 — Task-Ledger
Status: geplant · Branch: feature/klein-kommentare-gateway-1 · Review: am Ende
Spec: docs/features/klein-kommentare-gateway-1.md (Roadmap R-1880)
Heavy: none — nur Kommentare, keine Direktive ändert sich
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-1880: Warum-Kommentar der :8444-Guards vor `provision/activate`  [ ]
Komponente: server · Dateien: apps/gateway/nginx.conf
Beweis: nit reviewer+security kern-gateway-3 T1 2026-11-29 · Dedup-Key: ref:gateway:apps/gateway/nginx.conf:enroll_guard_comment
Änderung: Der Absatz „nginx picks a location by the normalized URI …“ wandert vor die Location `provision/activate` und nennt alle Guards der Plane; der Webhook-Kommentar verweist darauf. Nur `#`-Zeilen ändern sich.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_gateway_container.py
Doku: keine (interner Kommentar)
