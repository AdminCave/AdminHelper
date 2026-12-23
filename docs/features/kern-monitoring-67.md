# kern-monitoring-67: Eindeutige Template-Objekte, Regel-Overrides, Dämpfung je Stufe, SMART-Basis

Zug aus dem Projekt-Audit vom 2026-12-09 (Roadmap R-2003, R-2007, R-2013, R-2145). Die vier Zeilen
wurden aus kern-monitoring-66 mit je einer Frage verschoben; Kevin hat am 2026-12-23 die Empfehlung zu
jeder angenommen (steht in der Notiz der Zeile).

## Problem je Zeile

- **R-2003:** Template-Checks (`monitor_checks.template_id`, `server_id`, `template_def_id`) und
  Template-Regeln (`monitor_alert_rules.template_id`, `match_server_id`, `template_def_id`) haben keinen
  Unique-Constraint. Zwei gleichzeitige Syncs (`app/template_sync.py`, `_sync_checks_for_server`,
  `_sync_alerts_for_server`) legen dieselbe Definition zweimal an; der nächste Sync pflegt nur eine
  davon, die andere bleibt als Waise und zählt doppelt.
- **R-2007:** Alarmregeln aus einem Template haben weder `overridden_fields` noch Tombstones, anders als
  Template-Checks (`MonitorCheck.overridden_fields`, `MonitorCheckTombstone`). Jeder Sync überschreibt
  Name, Schwere, Kanal, Kanal-Konfiguration, Cooldown und `enabled`, schaltet also eine abgeschaltete
  Regel wieder ein, und legt eine gelöschte Regel neu an.
- **R-2013:** Die Dämpfung (`app/check_engine.py`, `next_fail_count`, `effective_status`) zählt jedes
  Nicht-OK in einen Zähler. Nach drei `warning` springt ein einziges `critical` sofort durch, ebenso
  `unknown` → `critical`: die Eskalation ist ungedämpft.
- **R-2145:** Lebenszeitzähler im SMART-Check (`app/checkers/smart.py`: `reported_uncorrect`,
  `udma_crc_errors`, NVMe `media_errors`) bewerten jeden Wert über 0. Ein einmaliger alter Fehler
  warnt bzw. alarmiert für die Lebensdauer der Platte; es gibt keinen Weg, ihn zur Kenntnis zu nehmen.

## Ziel und Nicht-Ziele

Ziel: jede Zeile behoben, je mit einem Test, der vorher rot ist; die zwei Migrationen sind einzeln
zurücknehmbar und laufen auf bestehenden Daten (Dubletten werden vorher bereinigt).

Nicht-Ziele: keine Dämpfung je Stufe für Objekte (`damp_object`, `monitor_object_state`): sie trägt
weder Haltezeit noch gemeldeten Status (ADR 0004 P3) und bekommt die Stufe mit der Benachrichtigung je
Objekt. Keine neue Schwelle in `SmartHealthConfig`. Keine Anbindung an das Quittieren von Incidents im
Server: „Quittieren“ der SMART-Basis ist der vorhandene Knopf „Basislinie neu lernen“ am Check.

## Entscheidungen (Kevin 2026-12-23, Empfehlungen angenommen)

- **R-2003:** Unique-Constraint (Template, Server, `def_id`) für Checks und Regeln per Alembic, samt
  Bereinigung bestehender Dubletten: behalten wird je Gruppe die älteste Zeile (`created_at`, dann
  `id`); die übrigen werden gelöscht, ihr Zustand und Verlauf über die vorhandenen `ondelete=CASCADE`.
  Der Sync fängt den Konflikt eines gleichzeitigen Laufs (Savepoint, IntegrityError → die schon
  angelegte Zeile gilt).
- **R-2007:** Spalte `overridden_fields` und Tombstone-Tabelle `monitor_alert_rule_tombstones` für
  Template-Regeln, wie bei Template-Checks: `PUT /alerts/{id}` und `toggle` markieren geänderte Felder,
  der Sync lässt sie stehen; `DELETE` einer Template-Regel legt einen Tombstone an, der Sync legt sie
  nicht neu an. Bestehende Regeln starten mit `[]` (wie die Checks vor a7c9e1b3d5f7).
- **R-2013** (verschoben in kern-monitoring-68, zwei Prüfrunden ohne Freigabe; Entwurf dort neu): Dämpfung je Stufe mit neuer Spalte `monitor_states.last_raw_status`: der Fehlerzähler
  beginnt bei 1, wenn der Rohstatus die Stufe wechselt (`warning`, `critical`, `unknown`), sonst zählt
  er weiter. Eine Eskalation braucht so `consecutive_fails` Messungen der neuen Stufe; bis dahin bleibt
  der bisherige Status stehen. Eine Entspannung (`critical` → `warning`) wird ebenso gedämpft.
- **R-2145:** Warnung bzw. Alarm nur bei Anstieg gegen eine gespeicherte Basis je Datenträger. Die
  Basis steht in den Details des Check-Zustands (`details["baseline"]`, je Datenträger-Schlüssel und
  Zähler), beginnt bei 0 und wird mit „Basislinie neu lernen“ (`POST /checks/{id}/rebaseline`, heute nur
  für den zentralen DNS-Sensor) auf die zuletzt gelesenen Werte gesetzt. Ein alter Fehler meldet sich
  also einmal, bis jemand ihn quittiert.

## Betroffene Komponenten und Dateien

- Monitoring: `app/models.py`, `alembic/versions/` (zwei neue Revisionen auf `a2c4e6f8b0d2`),
  `app/template_sync.py`, `app/routers/alerts.py`, `app/check_engine.py`, `app/checkers/smart.py`,
  `app/routers/checks.py`, Tests, `tests/openapi.snapshot.json` (Beschreibung der Rebaseline-Route).
- Desktop-UI: `src/lib/models/monitorCheck.ts` (`learnsBaseline`), `MonitorCheckModal.svelte`
  (Bestätigungstext je Sensor), `src/lib/i18n/dictionaries.ts`.
- Doku: `docs/admin/monitoring.html` + EN, `docs/developer/api-reference.html` + EN,
  `docs/developer/monitoring.html` + EN, `changelog.d/kern-monitoring-67.md`.

## Datenmodell, API, Migrationen

- Revision 1 (R-2003): Dubletten löschen, dann `uq_check_template_server_def` auf `monitor_checks`
  (`template_id`, `server_id`, `template_def_id`) und `uq_rule_template_server_def` auf
  `monitor_alert_rules` (`template_id`, `match_server_id`, `template_def_id`). NULL-Werte bleiben frei
  (Hand-Checks und Hand-Regeln haben kein Template). Downgrade entfernt die Constraints, nicht die
  gelöschten Dubletten.
- Revision 2 (R-2007 + R-2013): `monitor_alert_rules.overridden_fields` (Text, `[]`), Tabelle
  `monitor_alert_rule_tombstones` (Unique `template_id`, `server_id`, `def_id`; FK auf
  `monitor_templates` mit `ondelete CASCADE`), `monitor_states.last_raw_status` (String, nullable; NULL
  verhält sich wie heute bis zur ersten Messung).
- API: keine neue Route, kein neues Pflichtfeld. `POST /checks/{id}/rebaseline` nimmt zusätzlich
  `smart_health`-Checks an (400 für andere Typen wie bisher). `AlertRuleOut` bekommt kein neues Feld.

## Trade-offs

- Dämpfung je Stufe hält eine Eskalation `consecutive_fails − 1` Messungen zurück (Default 3: zwei
  Intervalle). Das ist der Zweck der Zeile; die Doku nennt es.
- SMART-Basis in den Details statt einer Spalte: die DNS-Basis liegt schon so, `rebaseline` und
  `prev_details` tragen sie ohne Migration. Ein Verlust der Details (neuer Check) setzt die Basis auf 0
  zurück: der alte Fehler meldet sich einmal neu, was sicherer ist als ihn zu verschweigen.

## Risiken und Rollback

- Migration 1 löscht Zeilen. Abnahme auf einer Kopie mit erzeugten Dubletten im Test; einzeln per
  Revert und Downgrade zurücknehmbar.
- Heavy: `linux-full` (zwei Alembic-Revisionen des Monitoring-Dienstes laufen im Stack beim Start).

## Doku-Impact

Monitoring-Handbuch DE+EN: Dämpfung je Stufe (Abschnitt `consecutive_fails`), SMART-Lebenszeitzähler
und „Basislinie neu lernen“, Template-Regeln behalten Änderungen. Entwickler-Doku: Rebaseline für
`smart_health`. CHANGELOG-Fragment.

## Offene Fragen

Keine.
