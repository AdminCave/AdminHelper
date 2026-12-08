# kern-monitoring-60 — Ausnahmen: Kosten, Wertvergleich, Prüfgrund, Schublade

Roadmap: R-1897, R-1898, R-1899, R-1907, R-1908, R-1909, R-1910 (Kevin 2026-12-07: angenommen).

## Problem / Motivation
- **R-1897, R-1898:** `composed_config` (apps/monitoring/app/exception_scope.py:788) hängt die Einträge der
  no_rating-Ausnahmen eines Checks per Listensuche an; die Kosten wachsen quadratisch mit der Zahl der Ausnahmen an
  einem Check. `split_list` (exception_scope.py:813) sucht je
  Listeneintrag alle stehenden Ausnahmen ab, ebenso quadratisch. Der Kommentar an `CONFIG_LIST_MAX`
  (check_configs.py:39) nennt die Leser ungenau. Einzelheiten zu R-1897 nur in `tasks/private/`.
- **R-1899:** Die Einträge der Objektlisten einer Check-Config (`ignore_mounts`, `ignore`, `services`,
  `ignore_devices`, `exclude_vmids`, `ignore_containers`) haben keine eigene Längengrenze, nur die des Bodys.
- **R-1907:** `value_text` (exception_scope.py:209) schreibt einen Kennzahlwert unter 1e-4 als Python-`repr`
  (`1e-05`), der Desktop schreibt den Bedingungswert mit `String()` (`0.00001`): eine Bedingung auf so einen Wert
  greift nie.
- **R-1908:** `review_reason` (exception_scope.py:521) legt eine Ausnahme nicht zur Prüfung vor, deren
  Bedingungs-Objekt oder -Check weg ist; sie ruht dann still für immer (`condition_no_data`).
- **R-1909:** Die Objekt-Schublade (ObjectDrawer.svelte) sagt im Abschnitt Ausnahme „Keine Ausnahme.“, während eine
  Ausnahme mit Geltung Regel greift und der Abschnitt Regeln die Regel als ausgenommen zeigt.
- **R-1910:** Nachlese eines Risikopfad-Nits in apps/monitoring/app/routers/agent.py (Einzelheiten privat).

## Ziel & Nicht-Ziele
Ziel: lineare Kosten in `composed_config` und `split_list` bei gleichem Ergebnis; eine Längengrenze je Listeneintrag
(422 darüber, Kevin 2026-12-07); `value_text` schreibt Zahlen wie JavaScripts `Number.prototype.toString`; ein
neuer Prüfgrund `condition_gone`; die Schublade nennt eine greifende Regel-Ausnahme. Nicht-Ziel: eine Obergrenze der
Ausnahmen je Check (lineare Kosten reichen, jede Ausnahme braucht einen eigenen Request), eine Änderung am
Desktop-`String()`, eine Änderung an `routers/objects.py`.

## Betroffene Komponenten & Dateien
- monitoring: `app/exception_scope.py`, `app/check_configs.py`, `app/routers/exceptions.py`, `app/schemas.py`,
  `app/routers/agent.py`, Tests `test_exception_scope.py`, `test_check_configs.py`, `test_exceptions_api.py`,
  `test_agent_report.py`, `openapi.snapshot.json`.
- desktop-ui: `lib/api/types.ts`, `lib/models/monitorExceptions.ts`, `lib/i18n/dictionaries.ts`,
  `components/monitoring/objects/ObjectDrawer.svelte` und ihre Tests.

## Datenmodell / API / Migrationen
Keine Migration. API: `ExceptionOut.reviewReason` bekommt den Wert `condition_gone` (additiv, Snapshot); die
Check-Configs lehnen einen Listeneintrag über `CONFIG_ENTRY_MAX` Zeichen mit 422 ab. Die Web-App kennt
`reviewReason` nicht.

## Trade-offs & Alternativen
- Grenze je Eintrag: 4096 (Linux `PATH_MAX`), damit kein gültiger Mount-Pfad abgelehnt wird; eine Ausnahme nimmt
  ohnehin nur Muster bis 255 Zeichen, ein längerer Eintrag bleibt in der Config. Empfehlung: 4096.
- `condition_gone` statt `no_object`: `no_object` zählt die Objekte der Geltung, nicht die der Bedingung; ein
  eigener Grund sagt, was zu tun ist (Bedingung ändern oder Ausnahme aufheben).
- R-1909 im Desktop statt im Server: die Schublade kennt die Regel-Ausnahmen schon (`exceptedRules`); `objects.py`
  bleibt unberührt und `object.exception` behält seine Bedeutung (was das Objekt herausnimmt).

## Risiken & Rollback
Ein gespeicherter Config-Eintrag über 4096 Zeichen macht ein späteres `PUT` dieses Checks 422, bis er gekürzt ist.
Jede Task ist einzeln zurücknehmbar.

## Doku-Impact
docs/admin/monitoring.html DE+EN (Gruppe „Zur Prüfung“, Bedingungswerte, Längengrenze),
changelog.d/kern-monitoring-60.md.

## Offene Fragen
Keine.
