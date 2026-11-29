<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-server-18 — Server: jeder Audit-Eintrag auch als Log-Zeile

Zug aus R-0759 (IDEE).

## Problem / Motivation

Der Audit-Trail liegt nur in der Tabelle `audit_log` (`apps/server/app/modules/audit/service.py`, `record`). Wer
Schreibrechte auf die Datenbank hat, kann Zeilen löschen, ohne dass eine Spur bleibt. Eine zweite Kopie im Server-Log
(stderr, `docker compose logs`) lässt sich aus der Datenbank heraus nicht ändern.

## Ziel & Nicht-Ziele

Ziel: `record` schreibt jeden Eintrag zusätzlich als eine Zeile des Loggers `adminhelper.audit` auf `INFO`, mit
Aktion, Status, Akteur (Typ, ID, Label, Quell-IP) und Ziel (Typ, ID, Label). Die Zeit setzt das Log-Format. Kein
`detail`, also kein Inhalt der Aktion (Kevin 2026-11-27). Die Zeile entsteht vor dem Schreiben in die Datenbank, damit
sie auch dann steht, wenn der Datenbank-Eintrag scheitert.

Form: `audit {"action": …, "status": …, "actor_type": …, …}`, ein JSON-Objekt mit ASCII-Escapes. So bricht kein
Label mit Zeilenumbruch oder Steuerzeichen die Zeile auf, und ein Log-Sammler kann sie parsen.

Nicht-Ziele: kein eigener Log-Kanal und keine Datei, kein Versand an einen Syslog-Server, keine Signatur der Zeilen.
Die Rechte der Hook-Skripte auf die Datenbank regelt R-0620.

## Betroffene Komponenten & Dateien

`apps/server/app/modules/audit/service.py`, `apps/server/tests/test_audit.py`, `docs/admin/betrieb.html`,
`docs/en/admin/operations.html`, `changelog.d/kern-server-18.md`.

## Datenmodell / API / Migrationen

Keine. Die Tabelle und `GET /api/audit` bleiben, wie sie sind.

## Externe Integrationen

Keine.

## Trade-offs & Alternativen

- **JSON oder `key=value`:** `key=value` liest sich leichter, braucht für Labels mit Leerzeichen aber ein eigenes
  Quoting. `json.dumps` escapt alles Nötige. Empfehlung: JSON.
- **Quell-IP und Status mitschreiben:** Kevin nannte Aktion, Akteur, Ziel und Zeit. Die Quell-IP gehört zum Akteur,
  wie in der Tabelle, und ohne den Status wäre ein gescheiterter Login nicht von einem gelungenen zu unterscheiden.
  Beides ist kein Inhalt der Aktion. Empfehlung: mitschreiben.

## Risiken & Rollback

- Eine Zeile mehr je auditierter Aktion im Log, also auch je Login.
- Wer `LOG_LEVEL=WARNING` setzt, verliert die Zeilen. Das sagt die Doku.
- Rollback: `git revert`.

## Doku-Impact

`docs/admin/betrieb.html` und `docs/en/admin/operations.html` (Abschnitt Audit-Trail) nennen die Log-Zeile und ihre
Form. Ein Changelog-Fragment unter `### Added`.

## Offene Fragen

Keine. Kevin hat die Zeile am 2026-11-27 angenommen.
