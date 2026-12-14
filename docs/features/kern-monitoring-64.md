# kern-monitoring-64: Alarm-Cooldown, eingefrorene Checks, Mail-Fairness, Pools

Zug aus dem Projekt-Audit vom 2026-12-09 (Roadmap R-1947, R-1958, R-1959, R-2008, R-2009, R-2010,
R-2011, R-2012). R-2007 (Regel-Overrides im Template-Sync) braucht eine Migration und wartet im
nächsten Monitoring-Zug auf Kevins Wort.

## Problem je Zeile

- **R-1947:** `_claim_transition` setzt `notified_status` vor der Cooldown-Prüfung. Ist jede passende
  Regel im Cooldown, gilt der Status als gemeldet, obwohl kein Kanal ihn bekam; ein Rückfall nach
  einer Entwarnung oder eine Eskalation warning → critical wird nie gemeldet
  (`apps/monitoring/app/alerter.py:134`, `:256`, `:678`; Bündel `app/alert_bundle.py:351`).
- **R-1958:** Wirft die Auswertung eines Push-Checks, bleibt er auf seinem letzten Status
  (`app/routers/agent.py:198`); im Scheduler-Pfad ebenso bei einer Ausnahme nach dem Checker-Lauf
  (`app/check_engine.py:722`).
- **R-2008:** `temp_overrides` mit `null` wirft `TypeError` (`app/checkers/agent.py:563`), die Disks
  filtern `None` schon (`:506`).
- **R-1959:** `mail_turn` (`app/central/limits.py:87`) gibt bei zwei Checks auf dieselbe
  Adresse:Port mit gleichem Intervall immer demselben den Zug.
- **R-2009:** Check-Läufe und System-Jobs teilen einen Pool von 30 Workern (`app/scheduler.py:39`).
- **R-2010:** Jeder Lauf mit `notify` reiht einen Dispatch ein, auch wenn für denselben Check schon
  einer wartet (`app/check_engine.py:720`).
- **R-2011:** Der Glocken-Nachholjob läuft ohne Hub, zählt gescheiterte POSTs gegen die Obergrenze
  und nimmt immer dieselben ältesten (`app/bell_catch_up.py:164`).
- **R-2012:** `AgentResourcesConfig` und `SmartHealthConfig` (`app/check_configs.py:92`, `:140`)
  prüfen Schwellenpaare nicht.

## Ziel und Nicht-Ziele

Ziel: die acht Fehler beheben, je mit rotem Test zuerst.
Nicht-Ziele: gemeldeter Stand je Regel statt je Check (R-1561), Timeout-Deckel der Checks
(API-Vertrag, Frage an Kevin), `unknown` nach wiederholten Skips (Verhaltensentscheidung, Frage an
Kevin), Regel-Overrides (R-2007).

## Datenmodell, API, Migrationen

Keine Migration. R-2012 lehnt widersprüchliche Schwellen mit 422 ab (Validierung von Eingaben, die
nie funktionierten); der OpenAPI-Snapshot des Monitorings ändert sich nicht, falls die Validatoren
keine Feldbeschreibung ändern.

## Trade-offs

- R-1947: Cooldown vor dem Claim prüfen (kleiner Schritt aus dem Audit). Bei mehreren Regeln mit
  verschiedenem Cooldown bleibt ein Feld je Check ungenau, bis R-1561 den Stand je Regel bringt.
  Empfehlung: der kleine Schritt; der Hub-Slot bleibt getrennt verbucht.
- R-1959: Fairness über eine Warteliste je Adresse:Port in `Limits`; der Zug geht reihum an
  den Check, der am längsten nicht gemessen hat.
- R-2009: eigener Executor für System-Jobs; Pool und Grace-Zeit der Checks bleiben.

## Risiken und Rollback

R-1947 bringt während eines Cooldowns einen Dispatch-Versuch je Lauf (R-2010 entdoppelt). Jede Task
ist einzeln zurücknehmbar.

## Doku-Impact

`docs/developer/monitoring.html` und EN (Alerter, Scheduler, Nachholjob, Grenzen der Configs),
`docs/features/alert-sent-state.md` (Cooldown verzögert statt verwirft), `changelog.d/kern-monitoring-64.md`.

## Offene Fragen

Keine im Zug; R-2007, Timeout-Deckel und `unknown` nach Skips gehen als Fragen an Kevin.
