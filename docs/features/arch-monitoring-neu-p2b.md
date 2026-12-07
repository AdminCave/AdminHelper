# Monitoring-Neuordnung P2b — Ausnahmen bedienen (R-1885, R-1826, R-1892)

Stand `origin/main@105362c7d`, Alembic-Kopf des Monitorings `d0f2a4c6e8b0`. Grundlage: ADR 0004
(`docs/adr/0004-monitoring-neuordnung.md`, §6.4, §6.5, §7, §10, §14 Frage 10, §15), der P2-Zuschnitt in
`docs/features/arch-monitoring-neu-p2.md` (Kevin 2026-11-30) und das abgenommene Mockup
`apps/desktop/ui/src/mockups/monitoring-neu/` (`exceptions.ts`, `views/ExceptionDialog.svelte`,
`views/HiddenView.svelte`).

## Problem / Motivation

**R-1885 (FEAT).** P1c hat Ausnahmen auf dem Server eingeführt, P2a zeigt sie in der Schublade der neuen
Server-Seite, aber nur lesend (`ObjectDrawer.svelte:372`). Ein Admin kann heute im Desktop keine Ausnahme anlegen,
ändern oder beenden. Es gibt auch keine Liste aller Ausnahmen. Der Server kennt nur die Geltungen Objekt, Check,
Check-Typ, Server und alle. Er kennt weder Regel noch Tag noch Ausnahmen, die an einen Wert oder eine Bedingung
gebunden sind.

Zusagen aus P1, die hier eingelöst werden:
- P1c: „Weitere Dauern kommen mit dem Ausnahme-Dialog in P2“. Heute ist „nicht bewerten“ nur dauerhaft möglich
  (`schemas.py:456`, `STANDING_EFFECTS`).
- P1c: „Geltung Regel, Tag oder Cluster und Wirkung `mute_me` kommen mit P2/P3“.
- P1b: „Die Einschränkung [des Check-Typs] auf einen Tag folgt in P2“.

**R-1826 (FEAT).** Geltung Regel (ADR §7): Die Ausnahme nimmt nur eine Regel eines Modul-Checks aus der Bewertung,
die übrigen Regeln bewerten weiter. Heute geht das nur, indem man die Regel abschaltet. Das gilt dann für alle und
ohne Spur.

**R-1892 (BUG).** In der App scrollt die Serverliste der Monitoring-Seite mit der Seite weg. Die Box-Screenshots
aus P2a T13 (`server-page-12-fixture-zfs`, `objects-03-groups`) zeigen nach dem Scrollen eine leere Listenspalte.
`.mon-split-sidebar` hat `position: sticky; top: 12px` (`MonitoringOverview.svelte:347`), und das Grid setzt
`align-items: start` (`:345`). Die übliche Ursache, ein gestrecktes Grid-Element, scheidet damit aus. Die Ursache
wird zur Laufzeit auf der Desktop-VM bestimmt: welcher Vorfahr scrollt und welcher `overflow` die Haftung bricht.

## Ziel

1. **Dialog aus der Schublade** (nur Admins). Er bietet die Geltungen rund um das Objekt an: Objekt, Regel (bei
   Modul-Checks), Check, Check-Typ (optional nur auf Servern mit einem Tag), Server und Tag. Dazu Wirkung, Dauer
   (dauerhaft, bis Zeitpunkt, wiederkehrendes Fenster mit Zeitzone), optional Wertbindung oder Bedingung, und einen
   Grund. Eine Vorschau zählt die betroffenen Objekte. Ein zweiter Schritt wiederholt alles in Worten, bevor
   gespeichert wird (ADR §7 „Rückfrage vor dem Speichern“). Ändern und Beenden laufen über denselben Dialog.
2. **Ansicht „Ausgeblendet“** als neuer Reiter der Monitoring-Seite. Sie listet alle Ausnahmen mit Zustand
   (`gilt`, `ruht: <Grund>`, `beendet: <Grund>`), Geltung, Wirkung, Dauer, Spur (wer, wann, Grund) und Zahl der
   betroffenen Objekte. Zur Prüfung vorgelegt werden migrierte, dauerhafte älter als 90 Tage und solche ohne Objekt;
   „Geprüft“ quittiert. Die eigenen „nur für mich“-Stummschaltungen des Hubs (Server- und Vorfall-Mutes) stehen in
   derselben Liste und lassen sich dort aufheben (ADR §10: „die Liste führt beides zusammen“).
3. **Geltung Regel** (R-1826). Nur Wirkung „nicht bewerten“; „nicht prüfen“ gibt es dafür nicht (ADR §7). Der
   Probe-Checker überspringt die Regel. Die Schublade zeigt sie als „ausgenommen“.
4. **Geltung Tag**, auch als Ersatz für Cluster (ADR §14 Frage 10, Kevin: ja). Dazu Check-Typ mit Tag-Einschränkung.
   Das Monitoring legt dafür die Server-Tags ab, die es beim Tag-Sync ohnehin vom Hub liest.
5. **Wertgebunden** (ADR §6.5): nur Objekt-Geltung mit „nicht bewerten“. Der Server liest beim Anlegen den aktuellen
   Wert der gewählten Kennzahl. Meldet das Objekt einen anderen Wert oder keinen mehr, endet die Ausnahme
   endgültig (Spur „System“), und das Objekt wird im selben Lauf wieder bewertet.
6. **Bedingt** (ADR §6.4): Die Ausnahme gilt nur, solange ein anderes Objekt desselben Servers in einem Feld
   (`status` oder eine Kennzahl) einen Wert meldet. Ohne Daten ruht sie, es wird also wieder bewertet und gemeldet.
7. **Weitere Dauern** für „nicht bewerten“ an Objekt und Regel (P1c-Zusage).
8. **R-1892**: Die Serverliste bleibt beim Scrollen stehen. Bewiesen wird das mit einer Live-Assertion, die auf HEAD
   rot ist.

Das Ende einer Ausnahme meldet den aktuellen Zustand nach (ADR §7 „Ende“). Der Alerter tut das schon, sobald die
Unterdrückung im nächsten Zyklus fehlt; neue Gründe für ein Ende (Fenster vorbei, Bedingung verloren, Bindung
gelöst) laufen über denselben Pfad.

## Nicht-Ziele

- **Vervollständigung der Wirkungs-Matrix** (Kevin 2026-11-30: eigene Zeile R-1903 direkt hinter P2b): „nicht
  prüfen“ mit Dauer oder auf Objekt/Check-Typ/Server/Tag, „nicht bewerten“ auf ganzen Checks/Check-Typen/Servern/Tags,
  „nicht melden“ auf Objekt oder Regel. Diese Kombinationen bietet der Dialog in P2b nicht an, und der Server lehnt
  sie mit 422 ab.
- „Nur für mich“ mit Fenster, dauerhaft oder auf anderen Geltungen als Server: Der Hub speichert nur Server- und
  Vorfall-Mutes mit Endzeit. Daran ändert P2b nichts (kein Hub-Backend).
- Ein eigenes Cluster-Modell (ADR §14 Frage 10: Tag als Ersatz).
- Bedingungen über einen anderen Server (ADR §15), andere Operatoren als „gleich“ (das Mockup kennt nur sie).
- Reiter Objekte, Querschnitte, Parität (P2c), Regel-Editor (P2d).

## Betroffene Komponenten & Dateien

**Monitoring** (`apps/monitoring/`):
- `alembic/versions/<neu>_exception_scopes.py`: additive Migration auf `d0f2a4c6e8b0`. `app/models.py:604`
  `MonitorException` bekommt neue Spalten, dazu ein Modell `MonitorServerTag`.
- `app/tag_sync.py:68` `sync_tag_assignments` legt die Server-Tags ab (Lauf alle 15 min, `app/scheduler.py:351`).
- `app/exception_scope.py`:
  - `SCOPE_RANK` (`:29`) und `covers` (`:104`) um `rule` und `tag` erweitern, dazu die Tag-Einschränkung von
    `check_type`.
  - Zustand einer Ausnahme mit Bedingung und Bindung; `load_no_notify` (`:172`).
  - Der Loader `load_no_rating` (`:212`) wird zweigeteilt (siehe Datenmodell).
- `app/routers/agent.py:489` und `app/check_engine.py:455` setzen `config[NO_RATING]`: Sie bekommen die geltenden
  Ausnahmen samt Dauer, Bedingung und Bindung. Neu ist die Regel-Ausnahme für den Probe-Pfad.
- `app/checkers/probe.py:219` `_rating` überspringt ausgenommene Regeln und meldet sie in den Details.
- `app/alerter.py:388/462`, `app/alert_bundle.py:207`, `app/routers/objects.py` (`_mark`): Geltung, Tag und Zustand.
- `app/schemas.py:380–490` (`ExceptionInput`) und `:767` (`ExceptionOut`); `app/routers/exceptions.py`
  (`:135/158/184/215`): neue Felder, Matrix-Prüfung, Bindung beim Anlegen, `POST /exceptions/{id}/review`,
  Zustand und Zahl der betroffenen Objekte in der Ausgabe.
- `app/routers/checks.py:115/127/147/550/824`: nur auf den Loader für schlichte Ausnahmen umstellen, sonst keine
  Änderung.

**Desktop-UI** (`apps/desktop/ui/src/`):
- `lib/api/types.ts` (Typen `MonitorException…`), `lib/api/monitoring.ts` (Client `/api/monitoring/exceptions`),
  `lib/api/types.contract.test.ts`.
- `components/monitoring/ExceptionDialog.svelte` (neu, aus dem Mockup portiert, nicht importiert:
  `isolation.test.ts`); `components/monitoring/objects/ObjectDrawer.svelte` (Knopf „Ausnahme …“ für Admins).
- `components/monitoring/MonitoringHidden.svelte` (neu); `pages/Monitoring.svelte:53` (Reiter);
  `lib/stores/monitoring.ts:39` (`MonitoringTab` + `'hidden'`); `lib/api/notifications.ts` (Hub-Mutes, vorhanden).
- `components/monitoring/MonitoringOverview.svelte:341–369` und ggf. `styles/app.css` (R-1892).
- `lib/i18n/dictionaries.ts`.

**Desktop-E2E**: `apps/desktop/e2e/test/specs/monitoring-exceptions.live.js` (neu) und
`monitoring-server-page.live.js` (Assertion R-1892), Treiber `scripts/tests/desktop_e2e_monitoring.sh`.

**Hub (Server)**: keine Änderung. Der Proxy `monitoring_proxy/router.py` lässt `exceptions` schon durch. Er
verlangt `get_current_admin` und `require_scope(SCOPE_ACCESS)` und auditiert Schreibzugriffe (`_audit_write`).
Damit sind „nur Admins“ und „Audit“ aus ADR §7 erfüllt. Die Hub-Mutes (`/api/notifications/server-mutes`,
`/incidents/{id}/mute`) gibt es schon.

## Datenmodell / API / Migrationen

**Migration** (additiv, Monitoring-DB, eine Datei auf `d0f2a4c6e8b0`):
- `monitor_exceptions` + `rule_key String(100)`, `tag String(100)`, `bound_metric String(100)`, `bound_value Text`
  (JSON-Wert), `cond_check_id String`, `cond_object_key String(200)`, `cond_field String(100)`, `cond_value String(200)`,
  `reviewed_at DateTime`, `reviewed_by String`, `reviewed_by_id String`. Alle `nullable`, Bestand bleibt unverändert.
- Neue Tabelle `monitor_server_tags(server_id String PK, tag String(100) PK)`, Index auf `tag`.
- Downgrade entfernt beides, die Spalten samt `cond_check_id`, und löscht vorher die Ausnahmen, die die Fassung davor
  falsch läse (siehe Risiken). Getestet gegen Postgres (Test-DB) und im Migrations-Smoke.

**Geltungen** (`scope_kind`), Rang von eng nach weit (ADR §7): `object` > `rule` > `check` > `check_type` > `server`
> `tag` > `all`.
- `rule`: `check_id` + `rule_key`, nur Probe-Checks. Der Schlüssel muss unter den wirksamen Regeln des Checks
  stehen (`config["rules"]`, `rule_key`).
- `tag`: `tag`. `check_type` + optional `tag`.
- `all` bleibt für migrierte Wartungsfenster.

**Matrix in P2b** (Server prüft, Dialog bietet nur das an):

| Wirkung | Geltungen | Dauern | Bindung | Bedingung |
|---|---|---|---|---|
| `no_rating` | object, rule | alle | nur object, Muster ohne Platzhalter | ja |
| `no_notify` | check, check_type(+tag), server, tag, all | alle | — | ja, außer `all` |
| `skip` | check | dauerhaft (wie heute) | — | — |
| „nur für mich“ | server | bis Zeitpunkt | — | — |

„Nur für mich“ ist keine Monitoring-Ausnahme: Der Desktop speichert sie als Hub-Server-Mute
(`PUT /api/notifications/server-mutes/{id}`).

**Zustand** (berechnet, nicht gespeichert): `active | resting | ended` mit einem Grund-Code. `resting` gilt außerhalb
des Fensters, vor `starts_at`, bei nicht erfüllter Bedingung und bei fehlenden Daten der Bedingung. `ended` gilt
nach `ends_at`, nach dem Ende durch einen Nutzer und bei gelöster Bindung. Die Grund-Codes sind englisch; der
Desktop übersetzt sie.

**Zwei Leser für „nicht bewerten“** (Schutz der Listen-Rundreise): `composed_config`/`split_list` (`:319/:344`)
spiegeln die stehenden Objekt-Ausnahmen in die Listen-Felder alter Desktops (`ignore_mounts` …). Eine Ausnahme,
die ein alter Desktop nicht zurückschickt, beendet `split_list`. Deshalb:
- Der bisherige Leser liefert nur **schlichte** Ausnahmen (dauerhaft, ohne Bindung, ohne Bedingung). Er bedient
  `routers/checks.py` und `exception_migration.py`.
- Ein neuer Leser liefert der Engine **alle geltenden** Ausnahmen.
- Ein Rücksetzen auf die Vorlage (`checks.py:824`) beendet weiter nur die schlichten.

**API** (Monitoring, hinter dem Hub-Proxy unter `/api/monitoring/exceptions`):
- `ExceptionInput` + `ruleKey`, `tag`, `boundMetric`, `boundValue` (optional: der erwartete Wert; weicht der aktuelle
  ab → 409), `condition {checkId, objectKey, field, value}`.
- `ExceptionOut` + dieselben Felder, `state`, `stateReason`, `affected` (Zahl der aktuellen Objekte),
  `reviewReason` (`migrated | permanent_old | no_object | null`), `reviewedAt/By`.
- `POST /exceptions/{id}/review`.
- OpenAPI-Snapshot nachziehen.

**Vertrag Desktop ↔ Monitoring**: neue Typen in `types.ts`, Contract-Test. Web nutzt die Ausnahme-API nicht.
Geprüft wird das in T7 per `sync-from-web.sh --check`.

## Externe Integrationen

Keine neuen. Zeitzonen der Fenster laufen über `zoneinfo` (Server) und `Intl` (Desktop), wie bei den Wartungsfenstern.

## Trade-offs & Alternativen

- **Tags im Monitoring ablegen oder je Auswertung beim Hub fragen.** Je Auswertung zu fragen, macht jede
  Bewertung vom Hub abhängig. Abgelegte Tags sind bis zu 15 min alt (Tag-Sync-Takt), und Vorlagen-Zuordnungen per
  Tag haben dieselbe Latenz. Empfehlung: ablegen.
- **Bedingung als Spalten oder JSON.** Spalten lassen sich prüfen und filtern, die Bedingung hat genau drei Felder.
  Empfehlung: Spalten.
- **Bindung prüfen.** Vor dem Bewerten gibt es keinen neuen Wert, deshalb nach dem Bewerten. Weicht der Wert ab,
  endet die Ausnahme, und der Lauf bewertet ohne sie neu. Das kostet einen zweiten `evaluate`-Aufruf nur in diesem
  Fall.
- **Regel ausnehmen: Regel gar nicht auswerten oder auswerten und das Ergebnis verwerfen.** Gar nicht auswerten ist
  einfacher und spart Werte-Historie. Die Schublade zeigt „ausgenommen“ statt „feuert/ruht“. Empfehlung: gar nicht
  auswerten.
- **Wirkungs-Matrix ganz oder teilweise in P2b**: entschieden, eigene Zeile R-1903 (Offene Fragen, 1).

## Risiken & Rollback

- **Listen-Rundreise**: Eine neue Ausnahme mit Dauer oder Bedingung darf nicht in die Listen-Felder gelangen. Sonst
  beendet ein alter Desktop sie beim nächsten Speichern. Getestet in T3 (Test: alter Desktop speichert, die
  zeitliche Ausnahme bleibt).
- **Bewertung im Push-Pfad**: Die Bedingung liest die Objektzustände eines anderen Checks im selben Request. Das ist
  eine Abfrage je Check mit bedingter Ausnahme, keine je Check ohne. Den SAVEPOINT (`agent.py:478`) ändert das
  nicht.
- **Ende durch Bindung**: Es schreibt `ended_*` im Push-Request, den Nachmeldungs-Pfad nimmt der Alerter.
- **Migration**: Der Upgrade fügt nur hinzu. Rollback ist der Downgrade; er löscht die Ausnahmen, die die Fassung davor
  falsch bewerten, stummschalten oder listen würde (Geltung `rule`/`tag`, Bindung, Bedingung, zeitliche `no_rating`),
  die übrigen bleiben unverändert (`docs/developer/monitoring.html`, Abschnitt zur Migration `a2c4e6f8b0d2`).
- **R-1892**: reines CSS, einzeln zurücknehmbar.

## Doku-Impact

- `docs/admin/monitoring.html` (+ `docs/en/…`): Abschnitt Ausnahmen um Dialog, „Ausgeblendet“, Regel/Tag,
  Bindung, Bedingung, Dauern und „nur für mich“.
- `docs/developer/monitoring.html` (+ en): Geltungsrang, Zustand, die zwei Leser.
- `docs/developer/api-reference.html` (+ en): neue Felder und `review`.
- `changelog.d/arch-monitoring-neu-p2b.md`, umlautfrei.

## Offene Fragen

1. **Wirkungs-Matrix vervollständigen (T5, Kevins Bereich: Umfang und sichtbares Verhalten).** Das Mockup bietet
   jede Wirkung auf jeder Geltung an (nur Regel ohne „nicht prüfen“). Der Server kann heute „nicht prüfen“ nur
   dauerhaft am Check und „nicht bewerten“ nur am Objekt. Drei Erweiterungen:
   - „nicht prüfen“ mit Dauer und auf Objekt, Check-Typ, Server und Tag (Scheduler- und Push-Gating zeitabhängig);
   - „nicht bewerten“ für ganze Checks, Check-Typen, Server und Tags (ganzer Check grau);
   - „nicht melden“ auf Objekt und Regel (Alerter je Objekt).

   Das sind drei eigene Engine-Pfade, zusammen etwa drei Tasks. **Empfehlung:** eine eigene Zeile direkt hinter
   P2b. So bleibt dieser PR prüfbar, und der Dialog bekommt die neuen Kombinationen später additiv. Alternative:
   in P2b mitnehmen (Ledger wächst auf 14 Tasks).

   **Entschieden (Kevin 2026-11-30):** eigene Zeile R-1903 direkt hinter P2b; T5 ist `[~]`.
