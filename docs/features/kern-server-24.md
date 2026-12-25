<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-server-24 — Fehlertexte, Log und Audit des Servers (R-2579, R-2581, R-2586, R-2592)

## Problem / Motivation

- R-2581: Die Antwort eines Webhook-Triggers und die eines Laufs über `/run` nennen nach einer Ausnahme im Skript
  denselben Text. Der Lauf ist für Admins, der Trigger für externe Dienste.
- R-2579: Die SQLAlchemy-Engines schreiben die gebundenen Werte einer gescheiterten Anweisung in den Fehlertext.
- R-2586: Routen lesen Name und ID für den Audit-Eintrag erst, nachdem `sync_policy` die Session zurückgerollt hat.
- R-2592: Zwei Nachbesserungen an Tests des Servers.

## Ziel und Nicht-Ziele

- Ein gescheiterter Webhook-Trigger antwortet mit `error: "Script mit Fehler beendet"`; der Text steht gekürzt auf
  `WARNING` im Server-Log und weiter vollständig im Lauf über `/run`. `result` und die Zeilen, die das Skript selbst
  geloggt hat, bleiben in der Antwort.
- Alle Engines laufen mit `hide_parameters=True`.
- Audit-Werte stehen fest, bevor die Transaktion endet.
- Nicht: die festen Texte des Runners (Timeout, Hook-Limit, Ausgabe-Limit) und das Verhalten erfolgreicher Läufe.

## Betroffene Dateien

`apps/server/app/modules/hooks/script_runner.py` · `apps/pycommon/ah_common/database.py` · `apps/ca-issuer/app/db.py` ·
`apps/server/app/modules/{users,frp,servers}/` · Tests dazu. Keine Migration, kein Schema geändert.

## Risiken und Rollback

Wer den Fehlertext seines Hooks aus der Antwort des Triggers liest, findet ihn jetzt im Log oder im Lauf über `/run`.
Rollback per Revert.

## Doku-Impact

`docs/developer/hooks.html` DE und EN (Fehlerverhalten); Changelog.
