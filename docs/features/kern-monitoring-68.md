# Monitoring: Dämpfung je Stufe (kern-monitoring-68)

Zug aus dem Projekt-Audit vom 2026-12-09 (Roadmap R-2013). Kevin hat am 2026-12-23 die Empfehlung
angenommen (Dämpfung je Stufe mit neuer Spalte für den letzten Rohstatus). Der erste Entwurf in
kern-monitoring-67 T3 ist in zwei Prüfrunden nicht freigegeben worden; dieser Entwurf behebt beide Funde.

## Problem

`_damp` (`apps/monitoring/app/check_engine.py`) zählt jedes Nicht-OK in einen Zähler (`fail_count`).
Steht ein Check nach drei `warning` auf `warning`, schlägt ein einziges `critical` sofort durch, ebenso
`unknown` → `critical`: die Eskalation ist ungedämpft.

Der erste Entwurf setzte den Zähler bei jedem Stufenwechsel auf 1. Das hatte zwei Lücken:
- Ein wirksames `unknown` hielt einen Check, der zwischen `critical` und `unknown` pendelt, für immer auf
  `unknown`, und `unknown` benachrichtigt nie.
- Ab einem wirksamen `warning` eskalierte ein Check, der zwischen `warning` und `critical` pendelt, nie.

## Ziel

- Steht ein Problem schon (`warning`, `critical`, `unknown`), braucht ein Wechsel auf eine andere
  Nicht-OK-Stufe `consecutive_fails` Messungen dieser Stufe in Folge.
- Obergrenze: Nach `2 × consecutive_fails` Nicht-OK in Folge gilt ein Ergebnis, das schlimmer ist als der
  wirksame Status, sofort. Rang: `unknown` < `warning` < `critical`. Ein Pendeln eskaliert damit
  spätestens nach doppelter Dämpfungszeit, und ein wirksames `unknown` hält kein echtes Problem still.
- Aus `ok`/`pending` heraus zählt der Fehlerzähler wie heute über alle Stufen.

## Nicht-Ziele

- Objekte (`damp_object`) bleiben unverändert (wie in kern-monitoring-67 entschieden).
- Kein neues Verhalten der Erholung (`consecutive_oks`, `holds_recovery`).
- `unknown` benachrichtigt weiter nie.

## Betroffene Dateien

- `apps/monitoring/app/check_engine.py`: `_damp`, `_write_state`, `apply_result`.
- `apps/monitoring/app/models.py`: `MonitorState.stage_count`.
- `apps/monitoring/alembic/versions/<neu>_state_stage_count.py`: Spalte `monitor_states.stage_count`.
- Tests unter `apps/monitoring/tests/`.
- Doku: `docs/admin/monitoring.html`, `docs/developer/monitoring.html` (DE + EN), `changelog.d/kern-monitoring-68.md`.

## Datenmodell

- Neue Spalte `monitor_states.stage_count` (Integer, `NOT NULL`, Server-Default `0`): wie viele Nicht-OK
  derselben Stufe zuletzt in Folge kamen.
- `monitor_states.last_raw_status` (aus kern-monitoring-67, bisher ungenutzt) hält das letzte
  ungedämpfte Ergebnis.
- Bestehende Zeilen: `last_raw_status` NULL. Das erste Ergebnis nach dem Update verhält sich wie heute,
  danach greift die neue Regel.

## Regel (je Ergebnis, `same_run` wie heute ohne Zählung über eins hinaus)

1. `fail_count` wie heute (aufeinanderfolgende Nicht-OK, gleich welcher Stufe).
2. `stage_count`: OK → 0; Nicht-OK gleich `last_raw_status` → +1; sonst 1.
3. Wirksamer Status zuerst wie heute (`effective_status`). Steht schon ein Problem (`old_status` in
   `warning`/`critical`/`unknown`), ist das Ergebnis Nicht-OK, anders als `old_status`, nicht mehr vom
   Fehlerzähler unterdrückt, und ist `last_raw_status` bekannt, dann wechselt der Status nur, wenn
   `stage_count ≥ consecutive_fails` oder (`fail_count ≥ 2 × consecutive_fails` und Rang des Ergebnisses >
   Rang von `old_status`); sonst bleibt `old_status`, die Meldung trägt „(failure n/m)“ mit `n = stage_count`.
4. Danach die Erholungs-Logik wie heute.

Beispiele (`consecutive_fails` 3):
- `ok` + w, w, w, c → `warning` (c gedämpft, 1/3); weitere c, c → `critical`.
- `pending` + u, c, u, c, u, c → `unknown`, beim sechsten Ergebnis `critical` (Obergrenze).
- `ok` + w, c, w, c, w, c → `warning` ab dem dritten, `critical` ab dem sechsten.
- `critical` + w, w, w → `warning` erst nach drei.

## Trade-offs

- Ein zweiter Zähler statt eines Verlaufs der letzten Ergebnisse: eine Integer-Spalte, kein JSON,
  konstante Kosten je Ergebnis. Empfehlung: Zähler.
- `unknown` setzt den Stufenzähler von `warning`/`critical` zurück; die Obergrenze fängt das Pendeln
  ab. Eine Sonderregel „unknown zählt nicht“ wäre schwerer zu erklären und bräuchte einen dritten Zähler.

## Risiken & Rollback

- Migration additiv (neue Spalte mit Default); `downgrade` entfernt sie. Revert des Codes lässt die
  Spalte ungenutzt stehen.
- Eine Eskalation kommt später als heute (bis zu `consecutive_fails`, höchstens bis `2 × consecutive_fails`
  Nicht-OK in Folge). Das ist der Zweck der Zeile.

## Doku-Impact

Admin-Doku Monitoring (Dämpfungs-Parameter) und Entwickler-Doku Monitoring (`apply_result`, Spalten),
je DE + EN; CHANGELOG-Fragment.

## Offene Fragen

Keine: Kevin hat die Dämpfung je Stufe am 2026-12-23 angenommen; die Obergrenze schließt die Funde
der Prüfrunden aus kern-monitoring-67.
