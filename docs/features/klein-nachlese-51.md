# klein-nachlese-51 — Nits an Server-Tests

Roadmap R-2649.

## Problem / Motivation

Prüfer-Nits aus `klein-tests-server-18`: fünf Server-Testdateien prüfen lockerer, als ihr Name sagt, oder
begründen etwas nicht oder falsch.

- `test_monitoring_proxy_audit.py`: ein gescheiterter Lesezugriff gilt mit jedem 5xx als bestanden.
- `test_frps_policy_live.py`: die Visitor-Konfiguration hat keine Gegenprobe; die der Tunnel prüft nur den Exit.
- `test_openapi_string_bounds.py`: der Kommentar sagt, der Parser begrenze die Länge der Formate selbst. Für
  `date-time` und `time` stimmt das nicht (pydantic nimmt beliebig viele Nachkommanullen).
- `test_scheduler_reconcile.py`: das Herunterfahren des Schedulers in der Fixture ist nicht begründet.
- `test_update_null_matrix.py`: optionale Felder sind beim Anlegen leer, `null` darauf prüft wenig;
  `PUT incidents/{id}/mute` fehlt.

## Ziel & Nicht-Ziele

Die Tests halten, was sie behaupten. Kein Produktcode; zeigt ein schärferer Test einen Fehler, wird er eine
Roadmap-Zeile.

## Betroffene Komponenten & Dateien

`apps/server/tests/`. Keine API-, Schema- oder Datenänderung.

## Risiken & Rollback

Nur Tests. Rollback: Revert.

## Doku-Impact

keine.

## Offene Fragen

keine.
