<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-harness-25 — Freigabe nur mit Kevins Annahme

**Problem:** `roadmap.py approve` nimmt jedes Datum mit Kevins Namen in der Notiz als Annahme, auch eine Rückstellung
oder eine beantwortete Frage (R-1807). `status` setzt eine Zeile aus `geplant` oder `blockiert` ohne diese Prüfung auf
`freigegeben` oder `aktiv` (R-1814).

**Ziel:** Die Notiz braucht einen Abschnitt, der mit `Kevin JJJJ-MM-TT:` beginnt und `angenommen` oder `diktiert` sagt;
für BUG und REF in `klein-`-Zügen genügt der Dauerauftrag. `status` prüft dasselbe wie `approve`. Eine
`blockiert`-Zeile ohne Ledger (Kevins Handarbeit) schließt direkt nach `abgeschlossen`, denn der bisherige Umweg über
`aktiv` fällt damit weg.

**Nicht-Ziel:** Notizen bestehender Zeilen umschreiben.

**Risiken:** Eine Zeile mit anders formulierter Annahme wird verweigert, bis die Notiz stimmt. Rollback: Revert.

**Doku-Impact:** DEVELOPMENT.md und die Skilltexte.
