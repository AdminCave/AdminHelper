# Monitoring-Neuordnung P2a — die neue Server-Seite (R-1560)

Stand `origin/main@b51e961fe`, Alembic-Kopf des Monitorings `c8e0a2b4d6f8`. Grundlage: ADR 0004
(`docs/adr/0004-monitoring-neuordnung.md`, §2 Darstellungs-Grammatik, §3.1 Server-Seite, §5 Objektzustand, §11,
§13, §15) und das abgenommene Mockup `apps/desktop/ui/src/mockups/monitoring-neu/` (R-1558).

## Zuschnitt von P2 (Kevin 2026-11-30)

P2 hat sechs Schritte, die UI kommt zuerst. Dieses Vorhaben ist **P2a**. Die anderen bekommen eigene Roadmap-Zeilen
und Ledger:

| Schritt | Inhalt |
|---|---|
| **P2a** (R-1560, hier) | neue Server-Seite: Objektgruppen, Objektzeile mit Kennzahl und Schwelle, Schublade nur lesend (Attribute, Kennzahlen, Verlauf, Regeln, Ausnahme); Sortierung, „weitere anzeigen“; Kennzahlen und Attribute je Objekt in der Objekt-API |
| P2b | Ausnahmen bedienen: Dialog, „Ausgeblendet“, Geltung Regel/Tag/Cluster, wertgebunden, bedingt; R-1826 fährt mit |
| P2c | Reiter Objekte, die neun Querschnitte, Paritätsliste; die alte Ansicht fällt; R-1535, R-1536, R-1537, R-1544 fahren mit |
| P2d | Regel-Editor für Modul-Checks |
| P2e | Sensor + Regelsatz für die eingebauten Checks (`rises`, `not in`, `unless`-Liste) |
| P2f | VictoriaMetrics-Reihen je Objektschlüssel |

Ebenfalls am 2026-11-30 entschieden:
- Die neue Server-Seite ist Standard.
- Ein Umschalter „Bisherige Ansicht“ führt bis zur Parität (P2c) zur alten Seite. Die Wahl gilt für die Sitzung.

## Problem / Motivation

P1 (R-1559, R-1636–R-1638) hat das Objektmodell auf dem Server gebaut: Objektzustand, Statuswechsel-Log,
Ausnahmen, Regelschicht. Die Desktop-App zeigt davon nichts. Ihre Server-Seite (`MonServerDashboard`) ist eine
Liste von Checks mit Karten je Check-Typ.

Ein Admin sieht deshalb nicht, welche Platte, welcher Mount oder welcher Container schlecht ist. Er muss die Karte
öffnen und die Details lesen. Die Grammatik aus ADR 0004 §2 fehlt im Produkt:
- Hauptzustand;
- höchstens vier Kennzahlen, jede mit ihrer Schwelle;
- Schublade.

Die Objekt-API `GET /objects` liefert heute Zustand, Grund und Ausnahme, aber keine Kennzahl. Die Checker kennen
die Werte und Schwellen beim Bewerten, geben sie aber nur als Text im Grund weiter.

## Ziel

1. **Kennzahlen und Attribute je Objekt.**
   - Die Checker geben je Objekt höchstens vier Kennzahlen mit, dazu Attribute.
     - Kennzahl: Schlüssel, Wert, Einheit, Warn- und Kritisch-Schwelle, Richtung, eigener Zustand.
     - Attribute: Schlüssel und Wert, etwa Modell, Seriennummer, Image.
   - Der Monitoring-Dienst legt sie je Lauf am Check-Zustand ab. `GET /objects` liefert sie mit.
   - Abgedeckt sind die Objektarten, die P1 schon erzeugt:
     - aus `agent_resources`: `cpu`, `memory`, `mount`, `sensor`;
     - aus `smart_health`: `disk`;
     - aus `system_state`: `reboot`, `updates`, `clock`;
     - aus den Plugin-Checks: `pool`, `container`, `guest-backup`.
2. **Verlauf je Objekt.** `GET /objects/history` liefert die Statuswechsel eines Objekts aus `monitor_status_log`,
   höchstens 90 Tage.
3. **Neue Server-Seite im Desktop** (ADR §3.1), Standard in der Listen-Ansicht der Übersicht:
   - Kopf mit Name, Identitätszeile, Zustandsbalken und Abdeckung (überwacht · ausgeblendet · nicht erhoben).
   - Kacheln der wichtigsten Objekte: `cpu`, `memory`, `updates`, `reboot`, jeweils mit erster Kennzahl und Balken.
   - Offene Probleme.
   - Alle Objekte in Objektart-Gruppen:
     - feste Ordnung, Gruppen mit Problemen zuerst;
     - geschlossen als Punkte;
     - Zeilen erst beim Öffnen gezeichnet, in Seiten zu 60 mit „N weitere anzeigen“;
     - ab mehr als 42 Objekten ein Statusbalken statt der Punkte.
   - Sortierung der Gruppen nach Zustand oder Name.
   - Die Serverliste links lässt sich nach Zustand oder Name sortieren. Die Wahl gilt für die Sitzung.
4. **Schublade nur lesend** (ADR §2 Ebene 3, §15):
   - Identität und Attribute.
   - Kennzahlen mit Schwellen-Kontext („41 °C (Warnung ab 55)“) und Balken mit Warn- und Kritisch-Marke.
   - Verlauf: die Statuswechsel.
   - Regeln: bei einem Modul-Check die wirksamen Regeln aus `GET /checks/{id}/rules` mit Herkunft (Katalog,
     geändert); bei einem eingebauten Check die Schwellen der Kennzahlen.
   - Ausnahme: was das Objekt ausnimmt, aus dem Feld `exception`.
   - Rohdaten: Schlüssel, Check, zuletzt geprüft.
   - Escape schließt, der Fokus kehrt zur Zeile zurück. Keine Fernaktionen, kein Bearbeiten.
5. **Umschalter „Bisherige Ansicht“** über der Server-Seite. Er zeigt die alte `MonServerDashboard`; Wahl für die
   Sitzung.
6. **Handy bis 760 px:** Die Serverliste wird eine Schublade. `prefers-reduced-motion` schaltet die Animationen ab.

## Nicht-Ziele (YAGNI, je mit Ziel-Schritt)

- **Ausnahmen anlegen oder ändern**, Ansicht „Ausgeblendet“, Geltung Regel/Tag/Cluster, wertgebundene und bedingte
  Ausnahmen, R-1826 → P2b. P2a zeigt die Ausnahme nur an.
- **Objektartspezifische Detailblöcke** der Schublade → P2c, zusammen mit der Paritätsliste. Gemeint sind:
  SMART-Attributtabelle, vdev-Baum, Backup-Liste, Trend-Diagramm, Log-Zeilen, Prozesstabelle. Bis dahin zeigt die
  alte Ansicht diese Details, erreichbar über den Umschalter.
- **Reiter Objekte, Querschnitte, Flotten-Teppich, Lagekarte** → P2c. Die Kachel-Ansicht (`grid`) der Übersicht
  bleibt in P2a wie sie ist.
- **Regeln bearbeiten** → P2d. **Sensor + Regelsatz, Kennzahlen der zentralen Checks** (HTTP, TLS, Ping, DNS; heute
  das Rückfall-Objekt `check`) → P2e. Das Rückfall-Objekt zeigt in P2a Zustand und Grund ohne Kennzahl.
- **Verlauf als Messreihe** (Sparkline je Objekt) → P2f. P2a zeigt nur die Statuswechsel.
- **Kennzahlen, die der Agent noch nicht liefert:**
  - Gemeint sind etwa Hardware-Grenze eines Sensors, OOM-Kills je Speicher, Prognose am Mount, Agent-Version am Host.
  - Sie sind kein Teil von P2a. Die Schublade zeigt sie nicht als „neue Agent-Daten“ an (ADR §11), solange der
    Server sie nicht als solche meldet.
  - Ein eigenes Objekt `host` gibt es erst mit P2e. Die Identitätszeile kommt bis dahin aus den Server-Daten, die
    die heutige Seite schon zeigt.
- **Zustand „veraltet“:** Der Server liefert ihn heute nicht, und die UI bewertet nie selbst (ADR §2). Die Schublade
  nennt „zuletzt geprüft“.
- **Bestätigen** und Problem-Lebenszyklus → P3.

## Betroffene Komponenten & Dateien

- **Monitoring**
  - `app/models.py`: `MonitorState` an `:189`, neue Spalte.
  - `alembic/versions/<rev>_object_values.py`: neu.
  - `app/objects.py`: `_entry` an `:114`, `apply_objects` an `:163`.
  - `app/routers/objects.py`: `GET /objects`, neu `GET /objects/history`.
  - `app/schemas.py`: `MonitorObjectOut` an `:530`.
  - Checker:
    - `app/checkers/agent.py`: `_Grader` `:362`, `_host_object` `:584`, `_resource_objects` `:599`.
    - `app/checkers/smart.py`: `_disk_object` `:235`.
    - `app/checkers/system.py`: `_system_objects` `:95`.
    - `app/checkers/plugins.py`: `_guest_object` `:103`, Pool `:441`, `_container_object` `:570`.
  - Tests, `tests/openapi.snapshot.json`.
- **Server:** keine Änderung. `objects` steht schon in `_ALLOWED_PATH_PREFIXES`
  (`monitoring_proxy/router.py:82`), und der Proxy prüft nur das erste Pfadsegment (`:202`); `objects/history`
  geht also durch.
- **Desktop-UI**
  - `src/lib/api/types.ts` und `src/lib/api/monitoring.ts`: neue Typen und Aufrufe.
  - `src/lib/api/types.contract.test.ts`: Zuordnung zu den Schemas.
  - Modell und Store.
  - Neue Komponenten unter `src/components/monitoring/objects/`, portiert aus dem Mockup. Produktcode darf nichts aus
    `src/mockups/` importieren (`isolation.test.ts`).
  - `MonitoringOverview.svelte` (Split an `:169`), `MonServerList.svelte`, `src/lib/i18n/dictionaries.ts`.
- **Desktop-E2E**
  - Neue Spec `apps/desktop/e2e/test/specs/monitoring-objects.live.js`.
  - Die bestehenden Specs der alten Server-Seite schalten zuerst auf „Bisherige Ansicht“.
  - `scripts/tests/desktop_e2e_monitoring.sh`.
- **Doku:** `docs/admin/monitoring.html` und `docs/developer/monitoring.html`, jeweils DE und EN, dazu
  `changelog.d/arch-monitoring-neu-p2.md`.

## Datenmodell / API / Migration

### Item-Format der Checker

Erweitert wird `_objects.items[]`, das P1 in `app/objects.py` beschreibt. Beide Felder sind optional:

```
"metrics":    [{"key": str, "value": number|str, "unit"?: str, "warn"?: number, "crit"?: number,
                "below"?: bool, "status"?: <SEVERITY>}]          # höchstens 4
"attributes": [{"key": str, "value": str}]                        # höchstens 8
```

Regeln für das Lesen:
- `_entry` liest beide Felder und kappt sie: `key` bis 40 Zeichen, `unit` bis 12, Textwerte bis 200, Zahlen nur
  endlich, ein `status` nur aus `SEVERITY`.
- Ein ungültiger Eintrag fällt einzeln weg. Er macht das Ergebnis **nicht** unvollständig: Kennzahlen sind Anzeige,
  kein Zustand.
- Der Zustand des Objekts bleibt der, den der Checker setzt. Ein `status` an der Kennzahl sagt nur, welche Kennzahl
  ihn trägt.
- Das Feld `below` heißt: schlecht, wenn der Wert fällt (freie GB).

Kennzahlen je Objektart in P2a. Die Schlüssel sind stabil, die Beschriftung übersetzt die UI:

| Objektart | Kennzahlen (`key`, Einheit, Schwelle) | Attribute |
|---|---|---|
| `cpu` | `usage` % (cpu_warn/cpu_crit), `load` je CPU (Last-Schwellen, wenn eingestellt) | — |
| `memory` | `used` % (memory_warn/crit), `swap` % (Swap-Schwellen) | — |
| `mount` | `used` % (disk_warn/crit, je Mount überschrieben), `free` GB (`disk_free_gb`, `below`), `inodes` % | Dateisystem, Größe, wenn gemeldet |
| `sensor` | `temp` °C (temp_warn/crit, je Sensor überschrieben) | — |
| `disk` | `temp` °C, `realloc`, `pending`, `hours` h bzw. `wear` % bei NVMe/SSD, je nach Meldung | Modell, Seriennummer, Gerät, Kapazität |
| `updates` | `pending` Anzahl, `security` Anzahl (Schwellen des Checks) | — |
| `reboot` | `required` ja/nein | — |
| `clock` | `offset` s (Schwellen des Checks) | Zeitquelle, wenn gemeldet |
| `pool` | `used` % (Pool-Schwellen), `errors` Anzahl | Zustand (health), Größe |
| `container` | `state`, `restarts` Anzahl (wenn gemeldet) | Image, Compose-Projekt |
| `guest-backup` | `age` h (warn/crit des Checks) | VMID, Cluster, Knoten |

Grundsätze:
- Eine Kennzahl, deren Wert der Agent nicht meldet, fehlt. Sie wird nicht erfunden.
- Die genaue Zuordnung prüft jede Checker-Task an den Detail-Schlüsseln, die der Checker heute schon liest.
- Die Schwellen sind dieselben, mit denen der Checker bewertet. `_Grader.grade` merkt sich dafür Wert, Schwellen und
  Einheit jeder bewerteten Größe.

### Ablage: Spalte `monitor_states.object_values`

`monitor_states.object_values` ist Text, NULL erlaubt, und hält JSON der Form
`{"<object_key>": {"metrics": […], "attributes": […]}}`.

So wird sie geschrieben:
- `apply_objects` schreibt sie bei **jedem** Ergebnis.
- Gespeichert werden nur Objekte mit Werten. Ohne Werte steht NULL.
- Die Werte gelten für das letzte Ergebnis.
- Ein Objekt, das das Ergebnis nicht nennt, hat keine Werte: unvollständiges Ergebnis, `others_ok`.

Begründung (ADR §5: „Objektzustand wird nur bei Änderung geschrieben; Messwerte bleiben in VictoriaMetrics und
`_details`“):
- Die Werte stehen neben dem Zustand, der je Lauf ohnehin geschrieben wird. Das kostet kein zusätzliches UPDATE.
- `monitor_object_state` bleibt änderungsgetrieben.
- `/status` liefert `details` aller Checks bei jeder Aktualisierung aus und bleibt damit so groß wie heute.

Revision und Grenzen:
- Revision nach `c8e0a2b4d6f8`. Sie fügt nur eine Spalte an und nimmt sie zurück. Es gibt keine Umschreibung
  gespeicherter Daten.
- Ein Ergebnis ohne Werte (alter Checker, Rückfall-Objekt) schreibt NULL.
- Obergrenze 256 KiB je Check. Darüber werden die Werte weggelassen, mit einer Log-Warnung; der Zustand ist davon
  nicht betroffen.

### API (Monitoring-Dienst, über den Server-Proxy)

- **`GET /objects`**
  - Jeder Eintrag bekommt `metrics: ObjectMetricOut[]` und `attributes: ObjectAttributeOut[]`. Ohne Werte sind
    beide leere Listen.
  - Gelesen wird je Seite einmal je Check aus `MonitorState.object_values`, das schon mitgelesen wird
    (`outerjoin`).
  - Ist das gespeicherte JSON unlesbar, gibt es leere Listen und keinen 500.
- **`GET /objects/history?check_id=&key=&days=`**
  - `days` 1–90, Default 30.
  - Höchstens 500 Einträge, neueste zuerst: `[{at, oldStatus, newStatus}]`.
  - Gelesen wird aus `monitor_status_log`. Den Teilindex `ix_status_log_object_at` gibt es schon.
  - Ein unbekanntes Objekt liefert eine leere Liste.
- Additiv. Alte Desktops ignorieren die neuen Felder. Der OpenAPI-Snapshot ändert sich.

### Desktop

- Neue Typen in `types.ts`, im Contract-Test auf die Schemas abgebildet:
  - `MonitorObject`, `MonitorObjectMetric`, `MonitorObjectAttribute`, `MonitorObjectException`,
    `MonitorObjectHistoryEvent`, `MonitorCheckRules`.
  - `MAPPINGS` wächst entsprechend.
- Nur Desktop: Das Web hat keine Monitoring-Seite für Objekte. `sync-from-web.sh --check` prüft nur die
  Schnittmenge.
- Die Objekte eines Servers lädt `fetchObjects(serverId)` in Seiten zu 1000, bis eine Seite kürzer ist, höchstens
  zehn Seiten. Neu geladen wird mit der Auto-Aktualisierung der Übersicht.

## Externe Integrationen

Keine. Es gibt keine VictoriaMetrics-Abfrage (P2f) und kein Agent-Feld. Das Wire-Format zwischen Agent und
Monitoring bleibt unverändert.

## Trade-offs & Alternativen

1. **Wo die Werte liegen.**
   - (a) Spalte am Check-Zustand (gewählt).
   - (b) Reservierter Schlüssel in `details`: Er ginge bei jeder `/status`-Aktualisierung an jeden Desktop und
     würde in die alten Detail-Ansichten gemischt.
   - (c) Spalte in `monitor_object_state`: Sie widerspricht ADR §5, weil je Lauf ein UPDATE je Objekt nötig wäre.
   - (d) VictoriaMetrics: kommt mit P2f für Verläufe; für den letzten Wert ist es eine Abfrage je Objekt.
   - Empfehlung (a).
2. **Kennzahlen am Checker statt am Lesepfad.** Würde `/objects` die Werte aus `details` und der Konfiguration
   ableiten, müsste der Lesepfad die Bewertung nachbauen (Hysterese, Überschreibungen je Mount). Der Checker hat
   Wert und Schwelle schon in der Hand.
3. **Bausteine portieren statt importieren.**
   - Das Mockup bleibt unverändert als Referenz, bis P2c es ablöst.
   - Die Produktkomponenten sind übersetzt (i18n) und arbeiten auf API-Typen statt auf Fixtures.
4. **Umschalter statt Parallelbetrieb im selben Bild.** Kevin 2026-11-30: Die neue Seite ist Standard, die alte ist
   über den Umschalter erreichbar, bis P2c Parität nachweist (ADR §13).

## Risiken & Rollback

- **Migration:** nur additiv, nullable. Downgrade entfernt die Spalte. Alte Monitoring-Versionen lesen sie nicht.
  Test auf und ab in `test_migrations_smoke.py`.
- **Schreiblast:** Die Zeile `monitor_states` wird je Lauf ohnehin geschrieben. Die Werte vergrößern sie um wenige
  KiB (Mounts, Platten, Container); die Obergrenze kappt Ausreißer.
- **Bestehende E2E-Specs** der alten Server-Seite schalten zuerst auf „Bisherige Ansicht“. Ihre Prüfungen bleiben
  unverändert.
- **Bestehende Unit-Tests** von `MonitoringOverview` und `MonServerDashboard`, die die alte Seite erwarten, setzen
  die Wahl auf „bisherig“. Kein Test wird gelöscht oder geschwächt.
- **Rollback:** Revert des Merges. Die Spalte bleibt bis zum Downgrade ungenutzt stehen, das ist harmlos.

## Doku-Impact

- `docs/admin/monitoring.html` und EN, Abschnitt „Server-Seite“: neue Seite, Umschalter, Schublade, Sortierung,
  Handy.
- `docs/developer/monitoring.html` und EN: Item-Format `metrics`/`attributes`, Spalte `object_values`,
  `GET /objects` (neue Felder), `GET /objects/history`.
- CHANGELOG über `changelog.d/arch-monitoring-neu-p2.md`.

## Prüfung

- Je Task das `Verify:` des Ledgers.
- **Heavy `linux-full`** im nächtlichen Sammellauf über `main`.
- Vor dem Merge fährt die neue Live-Spec auf der warmen Desktop-VM, mit Screenshots hell und dunkel für Kevin
  (Konzept §6.7, Kevin 2026-11-09).
- Kevins Abnahme von P2 als Ganzes über Paritätsliste und Screenshots echter Zustände kommt mit P2c (ADR §13).

## Offene Fragen

Keine aus Kevins Bereich. Zuschnitt, Standard-Ansicht und R-1826 hat Kevin am 2026-11-30 entschieden. Die Spalte
`object_values` ist eine additive Schema-Änderung ohne Umschreibung gespeicherter Daten, wie die Spalten von P1, P1b
und P1d. Eine Abnahme an Kevins Daten (Datenmigration) braucht sie deshalb nicht.
