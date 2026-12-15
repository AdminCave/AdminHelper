# kern-monitoring-65: Abfragen, Ping-Ziel, Metriknamen, Fehlertexte, Entwarnung, Stopp, Erkennung

Zug aus dem Projekt-Audit vom 2026-12-09 (Roadmap R-2138, R-2139, R-2140, R-2141, R-2142, R-2143,
R-2144). Drei Zeilen des Zugs fahren nicht mit und gehen mit einer Frage an Kevin in den nächsten
Monitoring-Zug: R-2007 (Regel-Overrides, Migration), R-2013 (Dämpfung je Stufe: Verhaltensänderung,
neue Spalte), R-2145 (Schwellen für SMART-Lebenszeitzähler: Verhalten und Config-Vertrag).

## Problem je Zeile

- **R-2138:** Der Heartbeat-Sammelalarm fragt je Kandidat `muted_reason` und `_awaits_check` einzeln ab
  (`apps/monitoring/app/alert_bundle.py:183`, `:190`), obwohl `alerter.muted_reasons`
  (`app/alerter.py:477`) die Muting-Daten einmal lädt; der Template-Sync ruft `check_runs` je Check
  (`app/template_sync.py:505`, `:516`).
- **R-2139:** Der Ping-Checker (`app/checkers/ping.py:10`) nimmt ein Ziel mit führendem `-` und
  einem Zeilenende am Schluss an, IPv6-Literale nicht, und verwirft eine RTT von `0.0`.
- **R-2140:** `zfs_health` baut den Metriknamen aus dem rohen Poolnamen (`app/checkers/plugins.py:470`);
  SMART nutzt `safe_metric_part`.
- **R-2141:** Der Text einer beliebigen Ausnahme eines Checkers wird zur Statusmeldung und damit zum
  Alarmtext (`app/check_engine.py`, `_run_checker`).
- **R-2142:** `_adopt` (`app/module_sync.py:611`, Löschung `:654`) löscht einen Tag-fremden Check ohne
  `deleted_all_clear`/`send_all_clears` (`app/bell_catch_up.py:66`, `:77`); ein offener Vorfall im
  Hub bleibt offen.
- **R-2143:** `scheduler.shutdown(wait=False)` (`app/main.py:128`), `_alert_pool`
  (`app/check_engine.py:43`) wird nie beendet; ein geclaimter, noch nicht versandter Alarm geht beim
  Stopp verloren.
- **R-2144:** Der Compose-Zweig der Erkennung filtert je Container die ganze Liste
  (`app/discovery.py:445-468`): quadratisch in der Containerzahl.

## Ziel und Nicht-Ziele

Ziel: die sieben Befunde beheben, je mit Test (BUG rot zuerst, REF mit gleichem Ergebnis vorher und
nachher). Nicht-Ziele: R-2007, R-2013, R-2145 (oben), eine Drossel der Erkennung.

## Datenmodell, API, Migrationen

Keine Migration, kein API-Vertrag. R-2140 benennt Zeitreihen von Pools mit Sonderzeichen um (der
Leser in `routers/checks.py` nimmt den bereinigten Namen). R-2141 ändert den Meldungstext bei einer
unerwarteten Ausnahme: Typ statt Text, der volle Text ins Log.

## Trade-offs

- R-2139: IPv6 über `ipaddress` zulassen; `ping` aus `iputils-ping` (Image `apps/monitoring/Dockerfile`)
  erkennt die Adressfamilie selbst. `--` vor dem Ziel trennt es von Optionen.
- R-2143: `_alert_pool.shutdown` mit kurzer Frist vor `victoria.close()`; der Stopp wird höchstens
  um die Frist länger.

## Risiken und Rollback

Jede Task ist einzeln zurücknehmbar. R-2138 muss die Prüfung unter der Sperre in `_claim` frisch
halten.

## Doku-Impact

`docs/admin/monitoring.html` und EN: der Hinweis, dass `ping` kein IPv6-Literal annimmt, entfällt;
`changelog.d/kern-monitoring-65.md`.

## Offene Fragen

Keine im Zug; R-2007, R-2013, R-2145 gehen als Fragen an Kevin.
