<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# Zertifikats-Erneuerung nur noch mit Besitznachweis (kern-ca-16)

Roadmap: R-1843. Kevin 2026-11-27: diktiert (ab dem übernächsten Release nach R-1812); Kevin 2026-12-07: jetzt
planen, Merge nach dem Tag von 0.48.3.

## Problem

Seit 0.48.0 (R-1812) signieren Agent und Desktop bei der Erneuerung die neue CSR mit dem Schlüssel ihres bisherigen
Zertifikats (`proof` an `/ca/renew`). Für ein Übergangs-Release nimmt der ca-issuer eine Erneuerung ohne `proof`
noch an und schreibt nur eine WARN-Zeile, damit ältere Clients weiter erneuern. Dieser Übergang endet jetzt.

## Ziel und Nicht-Ziele

Ziel: `/renew` ohne `proof` lehnt der ca-issuer mit `403` ab, wie einen falschen Nachweis; die Log-Zeile nennt CN
und Scope, damit der Betrieb einen veralteten Client findet. Das Feld bleibt im Schema optional, damit ein alter
Client dieselbe Antwortklasse bekommt wie bei jedem anderen abgelehnten Renew. Die Testsuite des ca-issuer und der
Stack-Test erneuern mit Nachweis.

Nicht-Ziele: Änderungen an Agent oder Desktop (senden `proof` seit 0.48.0); eine Versionsprüfung der Clients.

## Betroffene Dateien

`apps/ca-issuer/app/issuer.py`, `apps/ca-issuer/app/main.py` (Kommentar am Feld), Tests unter
`apps/ca-issuer/tests/`, `scripts/tests/integration_stack_test.sh`, Doku `docs/developer/index.html`,
`docs/admin/frp-tunnel.html` (je DE+EN), `changelog.d/kern-ca-16.md`.

## Risiken und Rollback

Ein Agent oder Desktop älter als 0.48.0 kann sein Zertifikat danach nicht mehr erneuern und braucht nach dessen Ablauf
ein neues Enrollment. Der CHANGELOG-Eintrag sagt das unter „Changed“ mit der Handlung (Clients zuerst auf 0.48.0 oder
neuer heben). Rollback: Revert des Commits; das Schema bleibt dasselbe.

## Doku-Impact

`docs/developer/index.html` DE+EN (der Satz zum Übergang), `docs/admin/frp-tunnel.html` DE+EN (Erneuerung verlangt
einen Agent ab 0.48.0), CHANGELOG-Fragment.
