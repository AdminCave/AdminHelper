# Monitoring: Dämpfung je Katalog-Check, Einmal-Regeln der Backups wieder wirksam

Roadmap R-1957 (Zug monitoring-einmal-regeln, REG).

## Problem
`drop_pct_gt` vergleicht nur mit dem Lauf davor (`apps/monitoring/app/checkers/probe.py:175-178`). Ein Schrumpfen der
Backup-Datei gilt also für genau eine Messung. Seit R-1931 zählt die Dämpfung Messungen statt Berichte: ein erneut
gesendeter Lauf hebt `fail_count` nicht über 1 (`check_engine.py:334-336`, `_damp`, `same_run`). Modul-Checks entstehen
ohne eigene Dämpfung und erben den Spaltenstandard `consecutive_fails = 3` (`models.py:130`, `module_sync._create`).
Eine Regel, die eine Messung lang gilt, erreicht drei Fehl-Messungen nie: Die Warnung „nur halb so groß wie beim letzten
Lauf“ der Module `gitlab_backup`, `gitlab_backup_docker` und `3cx_backup` wird nicht mehr wirksam. Der Check bleibt `ok`
mit „(failure 1/3)“. Vor R-1931 wurde sie nach dem dritten Bericht wirksam: Regression auf `main`.

Semantik: `docs/admin/monitoring.html:720`, Tabelle der Module: „nur halb so groß wie beim letzten Lauf oder kleiner
warning, für ein Intervall“.

## Ziel und Nicht-Ziele
- Ziel: Der Katalog kann je Check die Dämpfung angeben (`Check.fails`, Standard 3). Die drei Backup-Checks setzen 1.
  Die Warnung steht damit nach der Messung, die das Schrumpfen zeigt, und endet mit dem nächsten Lauf.
- Ziel: Neue Modul-Checks übernehmen den Wert. Bestehende übernehmen ihn mit dem Katalog-Update (Fund `changed`,
  Übernehmen), außer der Admin hat die Dämpfung des Checks selbst geändert.
- Nicht-Ziel: Die `delta_gt`-Regeln (pm2, php-fpm, redis, nginx, mariadb) bleiben bei 3. Dämpfung 1 machte sie bei
  jedem einzelnen Anstieg laut. Ob „anhaltend“ dort so gemeint ist, ist eine eigene Frage an Kevin (sichtbares
  Verhalten) und kein Teil dieser Regression; vor R-1931 galt bei 5-min-Läufen dasselbe.
- Nicht-Ziel: keine Halte-Semantik für Regeln (Alternative im Audit), keine Änderung an `_damp`.

## Betroffene Komponenten und Dateien
Nur `apps/monitoring`:
- `app/catalog/model.py`, Klasse `Check`: Feld `fails: int = Field(3, ge=1, le=10, strict=True)`. Der Serializer
  `_options_only_when_set` lässt `fails` beim Standardwert weg. Damit bleiben der Hash aller übrigen Checks
  (`module_sync.definition_hash`) und die Katalog-Version der übrigen Module gleich.
- `app/catalog/modules/gitlab_backup.py`, `gitlab_backup_docker.py`, `threecx_backup.py`: `"fails": 1` am Check
  `newest`.
- `app/module_sync.py`:
  - `_create` setzt `consecutive_fails=check.fails`.
  - `_update` schreibt `check.fails` in die Zeile, außer `consecutive_fails` steht in `overridden_fields`.
  - `mark_module_overrides` markiert `consecutive_fails`, wenn der Admin den Wert ändert.
- `app/routers/checks.py`: Der PUT übergibt den alten Wert an `mark_module_overrides`.
- Tests: `tests/test_catalog_backup.py` (Ende-zu-Ende über `ProbeChecker` und `apply_result`, Katalogregel
  „`drop_pct_gt` nur in Checks mit `fails == 1`“), `tests/test_module_sync.py` (anlegen, aktualisieren, Admin-Wert
  bleibt, Hash beim Standard unverändert).

## Datenmodell, API, Migrationen
- Keine Migration: Die Spalte `monitor_checks.consecutive_fails` gibt es schon.
- `overridden_fields` nimmt für Modul-Checks zusätzlich `consecutive_fails` auf. Den Namen kennt
  `TEMPLATE_CHECK_FIELDS` schon.
- Die Katalog-Version ändert sich für die drei Backup-Module. Übernommene Instanzen werden beim Start `changed` und
  offen (`sync_catalog`); erst das Übernehmen schreibt die neue Dämpfung. Das ist der vorhandene Weg für jede
  geänderte Definition.
- `GET /catalog`: `fails` erscheint nur, wo es gesetzt ist; kein Vertrag mit Web oder Desktop ändert sich.

## Trade-offs und Alternativen
- **Feld im Katalog (gewählt)** gegen eine Halte-Semantik der Regel (eine haltende Regel bleibt N Läufe `firing`): Das
  Feld nutzt die vorhandene Dämpfung und die Admin-Einstellung je Check. Die Halte-Semantik wäre eine neue
  Regel-Mechanik in Probe-Checker und Regel-Schicht.
- **Alter Admin-Wert:** Ein Admin, der die Dämpfung eines der drei Backup-Checks vor diesem Stand geändert hat, ist
  nicht markiert. Beim Übernehmen bekommt der Check 1. Hingenommen: Jeder Wert ab 2 ließ die Regel ohnehin nie wirken,
  und 1 hätte die Zeile unverändert. Von jetzt an markiert der PUT eine Änderung, und der Sync überschreibt sie nicht.
- **Auch `exists` und `age_s` werden mit 1 sofort wirksam** statt nach drei stündlichen Läufen. Beides sind anhaltende
  Zustände; die Meldung kommt zwei Stunden früher. Getrennte Checks nur für die Größe brächten eine zweite Dateiabfrage
  je Stunde, ohne Gewinn.

## Risiken und Rollback
- Risiko: Ein unvollständiges Backup im Moment des Laufs warnt jetzt wirklich einmal. Das steht so in der Doku
  (Spalte Hinweise).
- Rollback: Revert des Task-Commits. Zeilen, die schon `consecutive_fails = 1` tragen, behalten den Wert; der Admin
  kann ihn je Check zurücksetzen.

## Doku-Impact
- `docs/developer/monitoring.html` und EN: Abschnitt Modul-Modell (`fails`), Abschnitt Übernehmen (`_create`/`_update`
  übernehmen die Dämpfung, Markierung `consecutive_fails`).
- `docs/admin/monitoring.html` und EN: Tabelle der Backup-Module, ohne Dämpfung.
- `changelog.d/monitoring-einmal-regeln.md`.

## Offene Fragen
- Keine für diesen Zug. Die `delta_gt`-Dämpfung geht als eigene Frage an Kevin (Empfehlung: bei 3 lassen und im
  Modultext sagen, was „anhaltend“ heißt).
