<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-nachlese-32 — Nachlese kern-monitoring-66/-67/-68 und kern-web-7 (R-2510, R-2513, R-2549, R-2557)

## Problem
- **R-2557:** `tests/test_damping_per_stage.py` ruft `_state()` im ersten Test auf, definiert den Helfer aber erst
  darunter (Zeile 63); die Datei liest sich von unten nach oben.
- **R-2510 (kern-monitoring-66):**
  - Die Barrieren `_meet_first` (`test_exceptions_api.py`) und `_Meet.token_urlsafe` (`test_admin_router.py`) warten
    höchstens zwei Sekunden. Der Kommentar sagt nicht, dass mit der Sperre das Ablaufen der Zeit der Normalfall ist
    (der zweite Thread kommt erst nach dem ersten), nicht ein Fehler.
  - Die Tag-Routen, der Tag-Abgleich und `take_builtin_update` schicken die Entwarnung nach der Antwort
    (`_after_answer` bzw. `_send_clears_in_background`); kein Test belegt, dass sie dort ankommt.
  - Der Docstring von `MonitorException` nennt bei `ended_reason` nur `bound_changed` und `bound_missing`; der
    Scheduler setzt auch `expired`.
  - `docs/developer/monitoring.html` und `docs/en/developer/monitoring.html` (Zeile 114) sowie das Changelog nennen
    für den 422 bei `null` in `PUT /templates/{id}` nur `check_definitions`; der Code weist auch `name` und
    `alert_definitions` ab.
- **R-2513:** `Users.test.ts` („deletes nothing when declined“) prüft nicht, dass beim Abbrechen kein DELETE
  rausgeht; er sieht nur, dass die Zeile noch steht.
- **R-2549 (kern-monitoring-67):**
  - Für die Migration `c4e6a8b0d2f5` (`overridden_fields`, `monitor_alert_rule_tombstones`, `last_raw_status`) gibt es
    keinen Downgrade-Test; `test_the_stage_count_upgrades_to_zero_and_downgrades` hört bei `c4e6a8b0d2f5` auf.
  - Der `smart_health`-Zweig in `onRebaseline` (`MonitorCheckModal.svelte`, Text `rebaselineConfirmSmart`) hat keinen
    Komponententest.
  - **Erledigt, nicht gebaut:** `models.py:205` als „reserviert (R-2013)“ kennzeichnen. `last_raw_status` wird seit
    kern-monitoring-68 gelesen und geschrieben (`check_engine.py:303`, `:349`); der Kommentar stimmt.

## Ziel & Nicht-Ziele
Jedes belegte Nit wird behoben, ohne sichtbares Verhalten, API-Form oder Schema zu ändern. Nicht Teil: R-2437
(die Nit-Texte der Prüfer sind nicht mehr verfügbar), R-2509 (überlappt `feature/kern-server-22`), R-2550
(Paketskript), R-2555 (Datenformat und Keyring-Verhalten), R-2559 und R-2560 (Code steht noch auf offenen Branches).

## Betroffene Komponenten & Dateien
`apps/monitoring` (`tests/test_damping_per_stage.py`, `test_exceptions_api.py`, `test_admin_router.py`,
`test_migrations_smoke.py`, ein Test der Entwarnung, `app/models.py` Docstring), `apps/web`
(`src/pages/Users.test.ts`), `apps/desktop/ui` (`MonitorCheckModal.test.ts`), `docs/developer/monitoring.html`
und `docs/en/developer/monitoring.html`, `changelog.d/klein-nachlese-32.md`.

## Doku-Impact
Ein Satz (DE+EN) in der Entwickler-Doku zum Monitoring: welche Felder von `PUT /templates/{id}` bei `null` mit 422
antworten. Sonst keiner.

## Risiken & Rollback
Gering: Tests, Kommentare, Doku. Die Entwarnungs-Tests laufen gegen die echte Test-DB; ein Test, der sich nicht grün
zeigen lässt, wird `[~]` statt abgeschwächt. Je Task einzeln zurücknehmbar.

## Offene Fragen
Keine.
