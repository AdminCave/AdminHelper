# kern-monitoring-59 — Nachbesserungen der neuen Server-Seite (Nachrelease 0.48.1)

Roadmap: R-1917, R-1918, R-1919, R-1920, R-1921, R-1922, R-1923, R-1924 (Kevin 2026-12-02: diktiert, sofort als 0.48.1)

## Problem / Motivation

0.48.0 bringt die neue Server-Seite des Monitorings im Desktop (Objekte, Schublade, Ausnahmen). Im ersten Einsatz
fehlt einiges, und manches wirkt falsch:

- **R-1917:** Eine neue oder geänderte Ausnahme (`skip`, `no_rating`) wirkt erst mit dem nächsten Lauf des Checks
  (Service Health: 5 min). Danach hält die Erholungs-Haltezeit Check und Server noch mehrere Läufe im alten Zustand.
  Objekt, Check und Server stehen so lange weiter gelb oder rot, obwohl der Admin das Objekt gerade ausgenommen hat.
  Der Objekt-Router zeigt die Marke einer Objekt-Ausnahme erst „at its last run“ (`routers/objects.py`, `_exception`).
  `create_exception` zieht nur einen Skip auf Check-Ebene sofort nach (`routers/exceptions.py`, `_follow`).
- **R-1918:** Aufgeklappte Objektgruppen (`objects/KindGroups.svelte`) klappen mit jedem 30-s-Auto-Refresh wieder zu.
- **R-1919:** Auf der neuen Seite fehlen die neu gefundenen Module zum Annehmen. Die alte Ansicht zeigt sie als
  Karte „Neu gefunden“ (`MonServerDashboard.svelte`, `card/FindingsInbox.svelte`). Ebenso fehlt „Jetzt scannen“.
- **R-1920:** Es gibt keinen Weg, einen Server sofort ganz neu prüfen zu lassen. Gewünscht ist ein Knopf
  „Alles jetzt prüfen“: Er stößt den Discovery-Scan an, lässt jeden zentralen Check sofort laufen und bringt den Agent
  dazu, im nächsten Zyklus jede Probe ohne Rücksicht auf ihr Intervall zu fahren.
- **R-1921:** Die Taskleiste zeigt nach dem Update weiter das alte Logo, obwohl die Icons seit 840d1f18d das
  AdminCave-Zeichen tragen.
- **R-1922:** Ein Sensor, den der Host nicht kann (`ErrUnsupported`, z. B. Galera ohne Galera), steht als
  „Unbekannt“ (`checkers/probe.py`, `_NOT_RUN["unsupported"]`). Das sieht wie ein Problem aus und verlangt je Host
  eine Ausnahme.
- **R-1923:** Weitere Paritätslücken zur alten Ansicht: Kopf ohne „Wartung“ und „Check hinzufügen“, keine
  Heartbeat-Leiste, keine Kosten je Check. Die Schublade kann den Check des Objekts weder sofort prüfen noch bearbeiten
  oder löschen.
- **R-1924:** Ausgeschaltete Checks (etwa die eines Nextcloud-Moduls) haben keine Objekte und fehlen auf der neuen
  Seite; einschalten lassen sie sich nur in der alten Ansicht.

## Ziel & Nicht-Ziele

Ziel: Die neue Server-Seite ist für den Alltag vollständig. Eine Ausnahme wirkt sichtbar sofort, nicht anwendbare
Sensoren stören nicht, und ein Knopf prüft einen Server so schnell wie möglich neu.

Nicht-Ziele:
- Kein Sofort-Kanal zum Agent (Long-Poll, Push vom Server). Der Agent fragt weiter alle 5 min
  (`cmd/adminhelper-agent/run.go`, `defaultInterval`). „Alles jetzt prüfen“ wirkt auf Agent-Proben deshalb mit dem
  nächsten Zyklus, zentrale Checks laufen sofort.
- Keine neuen Status-Werte im Check-Vokabular (Kevin 2026-11-19: der Check-Status behält sein Vokabular). „Nicht
  anwendbar“ wird das vorhandene Objekt-„Nicht erhoben“ (`not_collected`).
- Nichts aus P2c (R-1886: Querschnitte, objektartspezifische Detailblöcke, Wegfall der alten Ansicht).

## Betroffene Komponenten & Dateien

- **monitoring:**
  - `app/checkers/probe.py` (`_NOT_RUN`)
  - `app/routers/exceptions.py` (`create_exception`, `update_exception`, `end_exception`, `_follow`)
  - `app/exception_scope.py`, `app/check_engine.py` (Neubewertung ohne Haltezeit)
  - `app/routers/findings.py` (neue Route unter `/discovery/{server_id}/…`, damit `monitoring_proxy` sie ohne
    Änderung der Positivliste durchlässt)
  - `app/routers/agent.py` bzw. der Plan-Bau (Plan-Feld für „alle Proben jetzt“)
  - Tests unter `apps/monitoring/tests/`
- **agent:** `internal/monitor/plan.go` und `internal/probe` (Plan-Feld lesen, alle Proben in diesem Zyklus fällig).
- **desktop-ui:**
  - `components/monitoring/objects/{ServerObjectsPage,KindGroups,ObjectDrawer}.svelte`
  - `lib/api/monitoring.ts`, `lib/i18n/dictionaries.ts`
  - wiederverwendet: `card/FindingsInbox.svelte`, `MaintenanceModal.svelte`, `MonitorCheckModal.svelte`,
    `MonHeartbeatBar.svelte`, `card/MonCosts.svelte`
- **desktop (Rust/Paket):** `src-tauri/` Icon-Pfad, Ursache in R-1921 erst finden.

## Datenmodell / API / Migrationen

- Keine Alembic-Migration. „Alles jetzt prüfen“ nutzt `MonitorDiscovery.scan_requested_at`: Solange es gesetzt ist,
  trägt der Plan zusätzlich ein Feld, das jede Probe fällig macht. Der Agent setzt es mit seinem nächsten Bericht
  zurück, so wie heute den Scan.
- Neue Route `POST /discovery/{server_id}/check-all` (intern, `require_internal`). Sie setzt die Scan-Anforderung,
  stößt jeden zentralen Check des Servers im Hintergrund an (`execute_check`, wie `/checks/{id}/run`) und antwortet
  wie `/scan` mit `DiscoveryOut`. Die Route kommt hinzu, keine bestehende ändert sich.
- Plan-Vertrag Monitoring → Agent: ein zusätzliches, optionales Feld. Ein Agent 0.48.0 ignoriert es; dort wirkt der
  Knopf nur auf zentrale Checks und den Scan.
- `unsupported` (R-1922): Das Objekt bekommt `not_collected`, der Check-Status wird `ok` mit der Meldung
  „Sensor not supported on this host“. So wird schon heute `not_collected` auf Check-Ebene gespeichert
  (`check_engine.py`, `NOT_COLLECTED`).

## Externe Integrationen

Keine (Tauri-Icons: Tauri-Bundle-Konfiguration, wird in der Task gegen die Tauri-Doku geprüft).

## Trade-offs & Alternativen

- **R-1917 sofortige Wirkung:**
  - Gewählt: Neubewertung aus dem gespeicherten letzten Ergebnis, ohne Haltezeit. Sie wirkt auch für Agent-Checks
    sofort.
  - Verworfen: den Check einfach neu laufen lassen. Das ginge nur für zentrale Checks.
  - Wo kein Ergebnis gespeichert ist, läuft ein zentraler Check im Hintergrund neu. Ein Agent-Check bekommt die Marke
    dann sofort am Objekt, sein Status folgt mit dem nächsten Bericht.
- **R-1920:** Alternative war ein eigener Sofort-Kanal zum Agent. Das ist Architektur (neue Verbindung, mTLS, FRP),
  nicht für ein Nachrelease. Empfehlung: nächster Agent-Zyklus (≤ 5 min), zentrale Checks sofort.
- **R-1922:** Alternative war ein neuer Status `not_applicable` in API, Web und Desktop. Das widerspräche der
  Vokabular-Entscheidung vom 2026-11-19. `not_collected` zeigt grau „Nicht erhoben“, ohne Alarm.

## Risiken & Rollback

- Die Neubewertung beim Speichern einer Ausnahme darf keine Benachrichtigung „wieder gut“ auslösen, die es ohne die
  Ausnahme nicht gäbe. Das Ende eines Problems durch eine Ausnahme bleibt still, wie heute beim Skip (`stopped`).
  Test dazu.
- „Alles jetzt prüfen“ kostet einen vollen Lauf aller Checks. Es läuft nur auf Knopfdruck, und ein erneuter Druck,
  solange die Anforderung ansteht, ändert nichts (wie `/scan`). Das verträgt sich mit „nie Dienst-Leistung kosten“
  (Kevin 2026-11-09).
- Rollback: Revert des Merge-Commits. Es gibt keine Migration, und das Plan-Feld ist optional.

## Doku-Impact

`docs/admin/monitoring.html` und `docs/en/admin/monitoring.html` beschreiben folgende Änderungen:

- Ausnahmen wirken sofort.
- Nicht unterstützte Sensoren erscheinen als „Nicht erhoben“.
- Es gibt den Knopf „Alles jetzt prüfen“, mit seiner Grenze: Agent-Proben laufen erst im nächsten Zyklus.
- Die Server-Seite trägt jetzt Wartung, Check hinzufügen und Neu gefunden.

Dazu kommt das Fragment `changelog.d/kern-monitoring-59.md`.

## Offene Fragen

- R-1921: Auf welchem System zeigt die Taskleiste das alte Logo (Linux-Desktop welcher Art, Windows)? Die Task
  sucht die Ursache in beiden Paketen. Ohne Kevins Antwort wird geprüft, was ohne Plattform prüfbar ist.
