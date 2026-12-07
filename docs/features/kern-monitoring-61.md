# kern-monitoring-61 — Monitoring-Nachlese: Sperre, Dämpfung, Ersatz-Objekt, Prüfer-Nits

Roadmap: R-1929, R-1931, R-1932, R-1896 (BUG), R-1894, R-1930 (REF). Kevin 2026-12-07: alle angenommen.

## Problem / Motivation
- **R-1929:** `POST /discovery/{server_id}/check-all` (`apps/monitoring/app/routers/findings.py`, `check_all`) setzt
  `_check_all_at[server_id]` vor der DB-Arbeit. Scheitert der Commit, bleibt der Knopf für `RERUN_FOR` (15 min)
  ohne Wirkung.
- **R-1931:** Probe-Checks werden bei jedem Bericht neu bewertet, also etwa alle 5 min. Die Probe selbst misst aber
  vielleicht nur stündlich. Die Dämpfung (`check_engine.next_fail_count`) zählt jede Neubewertung desselben Messwerts
  (gleiches `measured_ts`) als neuen Fehlschlag. Damit ist `consecutive_fails=3` nach rund 10 min erreicht statt nach
  drei Messungen.
- **R-1932:** Ein Probe-Check ohne eigene Objekte zeigt nur sein Ersatz-Objekt (kind `check`, `objects._apply_fallback`).
  Dieses trägt die Probe-Werte nicht. Die Objekt-Detailansicht (`ObjectDrawer.svelte`) zeigt deshalb „Keine
  Kennzahlen“.
- **R-1896:** Der Verlauf des Ersatz-Objekts (`routers/objects.py`, `object_history`) liest alle Check-Zeilen mit
  `object_key` NULL im Zeitraum. Dazu gehören auch Zeilen aus Zeiten, in denen der Check eigene Objekte trug.
- **R-1894:** Nachlese arch-monitoring-neu-p2, zwei Nits:
  - Grenzen für Query-Parameter des Objekt-Verlaufs.
  - Der Desktop-Typ `MonitorCheckRule` ist unvollständig.
  - Einzelheiten stehen in `tasks/private/arch-monitoring-neu-p2-notes.md`.
- **R-1930:** Prüfer-Nits aus kern-monitoring-59, verteilt auf drei Komponenten:
  - Monitoring:
    - Fallback-Objekt und Wiederherstellungs-Mail bei `unsupported`
    - Docstring `dnsmasq.py`, Testname `test_catalog_dns`
    - Dämpfungszähler, Cache gelöschter Server, `docker_health`-Warnung, quiet-Quittung
    - Neubewertung nach Lastabwurf (`rerate_push_check`)
  - Agent: Kommentar `plan.go`, Drossel in `report.go`, Rerun-Kette ohne Ende-zu-Ende-Test.
  - Desktop-UI: Reload-Fehler schließt Gruppen, Seitentests `adoptAll`/`adoptNote`, Löschfehler-Test und
    `isAdmin`-Reset in `ObjectDrawer.test`.
  - Doku: `docs/admin/monitoring.html` „ebenfalls auf unknown“ ohne Bezug, DE und EN.

## Ziel & Nicht-Ziele
- **Ziel:**
  - Die Sperre gilt erst nach erfolgreicher Arbeit.
  - Gedämpft wird je Messung, nicht je Bewertung.
  - Das Ersatz-Objekt zeigt die Werte seiner Probe, sein Verlauf nur die eigenen Zeiten.
  - Die Nits sind geschlossen. Ein Nit, der sich beim Bauen am Code als kein Fehler erweist, bekommt eine Zeile
    unter `## Entscheidungen` im Ledger, statt den Code zu ändern.
- **Nicht-Ziele:**
  - Keine neue Dämpfungsregel für Nicht-Probe-Checks.
  - Keine Migration.
  - Keine neue API-Route.

## Betroffene Komponenten & Dateien
- **Monitoring:**
  - `app/routers/findings.py`, `app/check_engine.py`, `app/checkers/probe.py`, `app/routers/agent.py`
  - `app/objects.py`, `app/routers/objects.py`, `app/checkers/dnsmasq.py`
  - Tests unter `apps/monitoring/tests/`
- **Agent:** `apps/agent/internal/monitor/plan.go`, `report.go` und deren Tests.
- **Desktop-UI:** `src/components/monitoring/objects/*` und deren Tests, `src/lib/api/types.ts`.
- **Doku:** `docs/admin/monitoring.html`, `docs/en/admin/monitoring.html`, `changelog.d/kern-monitoring-61.md`.

## Datenmodell / API / Migrationen
Keine Migration. `object_history` bekommt Längengrenzen auf `check_id` und `key`, was den OpenAPI-Snapshot ändert.
Die Dämpfung merkt sich das zuletzt gezählte `measured_ts`. Dafür nimmt sie vorhandene `details` des States, keine
neue Spalte. Ob `details` reicht, entscheidet T2 am Code und hält es unter `## Entscheidungen` fest.

## Externe Integrationen
Keine.

## Trade-offs & Alternativen
- **R-1931:** Für Probe-Checks erhöht eine Neubewertung mit unverändertem `measured_ts` den Fehlerzähler nicht, und
  der Status bleibt der vorige effektive.
  - Empfohlen: Diese Lösung bleibt lokal und erklärt sich selbst.
  - Verworfen: Probe-Checks nur bei neuem Messwert zu bewerten. Dann bliebe ein Check, der veraltet ist („stopped“,
    zwei Intervalle), unbewertet.
- **R-1932:** Das Ersatz-Objekt übernimmt die Kennzahlen aus den Probe-Werten des Ergebnisses, und zwar dieselben,
  die die Check-Ansicht zeigt.

## Risiken & Rollback
- **Dämpfung (T2):** Wird sie falsch gebaut, wird ein Probe-Check gar nicht mehr kritisch.
  - Der Test belegt beides: Drei Bewertungen derselben Messung bleiben gedämpft. Drei neue Messungen schlagen durch.
  - Rollback je Task-Commit.

## Doku-Impact
- `docs/admin/monitoring.html` DE+EN:
  - Dämpfung bei Probe-Checks zählt Messungen.
  - Ersatz-Objekt zeigt Probe-Werte.
  - Der Satz „ebenfalls auf unknown“ wird korrigiert.
- Changelog-Fragment.

## Offene Fragen
Keine. Kevin hat alle Zeilen am 2026-12-07 angenommen.
