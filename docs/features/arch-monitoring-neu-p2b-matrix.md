# Monitoring-Neuordnung P2b+ — Wirkungs-Matrix der Ausnahmen vervollständigen (R-1903)

Stand `origin/main@91e4c38b3`, Alembic-Kopf des Monitorings `e7a9c1d3f5b8`. Grundlage: ADR 0004
(`docs/adr/0004-monitoring-neuordnung.md`, §6.4, §6.5, §7, §14), `docs/features/arch-monitoring-neu-p2b.md` (Matrix
und offene Frage 1, Kevin 2026-11-30: eigene Zeile direkt hinter P2b) und das abgenommene Mockup
`apps/desktop/ui/src/mockups/monitoring-neu/`.

## Problem / Motivation

Das Mockup bietet jede Wirkung auf jeder Geltung an, nur die Regel ohne „nicht prüfen“. Der Server nimmt heute
weniger an (`apps/monitoring/app/schemas.py:396`, `EFFECT_SCOPES`) und antwortet sonst mit 422:

- „Nicht prüfen“ gibt es nur dauerhaft und nur am Check. Ein Server, der nachts abgeschaltet wird, lässt sich nicht
  für ein Zeitfenster aus der Prüfung nehmen.
- „Nicht bewerten“ gibt es nur für Objekt, Regel und Cluster-Gast. Wer einen ganzen Check, einen Check-Typ oder einen
  Server grau stellen will, muss ihn stummschalten (er bleibt rot) oder ausschalten (er misst nicht mehr).
- „Nicht melden“ gibt es erst ab dem Check. Wer eine Platte rot sehen, aber nicht gemeldet haben will, schaltet den
  ganzen SMART-Check stumm und verpasst die nächste Platte.

## Ziel

| Wirkung | Geltungen heute | Neu | Dauern | Bindung | Bedingung |
|---|---|---|---|---|---|
| `skip` nicht prüfen | check | object, check_type(+tag), server, tag | alle (heute nur dauerhaft) | — | — |
| `no_rating` nicht bewerten | object, rule, cluster | check, check_type(+tag), server, tag | alle | nur object | object, rule, check, server |
| `no_notify` nicht melden | check, check_type(+tag), server, tag, all | object, rule | alle | — | object, rule, check, server |

1. **Nicht prüfen mit Dauer und auf Check-Typ, Server, Tag.** Solange die Ausnahme gilt, läuft der Check nicht: Der
   Scheduler führt ihn nicht aus, der Push-Pfad bewertet ihn nicht, der Agent bekommt seine Proben nicht in den Plan.
   Beginn und Ende wirken wie der Schalter: Zeigt die Glocke ein Problem, kommt die Entwarnung; danach beginnt der
   Check neu mit `unknown`.
2. **Nicht prüfen auf einem Objekt.** Das Objekt ist „nicht erhoben“, ohne Werte; der Check läuft für die übrigen
   Objekte weiter.
3. **Nicht bewerten auf Check, Check-Typ, Server, Tag.** Der Check läuft und zeigt seine Werte, zählt aber nicht: Er
   erscheint als `ok`, alle seine Objekte stehen grau mit der Marke der Ausnahme, gemeldet wird nichts. Mit dem Ende
   steht sofort der echte Stand da, die nächste Bewertung meldet ihn.
4. **Nicht melden auf Objekt und Regel.** Objekt und Check behalten ihre Farbe. Gemeldet wird, was der Check ohne das
   Objekt oder die Regel zeigen würde: Eine zweite kritische Platte meldet sich weiter.
5. **Der Beginn einer Ausnahme meldet nie „wieder OK“.** Heute tut er es doch, wenn das Fenster einer
   Objekt-Ausnahme während des Betriebs aufgeht (Beleg unten).
6. **Dialog additiv.** Er bietet die neuen Kombinationen an; alles Bestehende bleibt, wo es ist.

**Beleg zu 5** (`origin/main@91e4c38b3`, `_evaluate_push_check` mit einem Mount auf 97 %, Ausnahme „nicht bewerten“ mit
`starts_at` nach drei Minuten): Zwei Berichte nach Beginn geht `[AdminHelper Monitor] RECOVERY` an die Glocke, die Platte
steht weiter auf 97 %. `quiet` setzt nur der Weg über die API (`rerate_push_check`), nicht der reguläre Bericht.

**Vorrang.** Treffen mehrere Ausnahmen auf ein Objekt, gilt zuerst die stärkere Wirkung (nicht prüfen vor nicht
bewerten vor nicht melden), innerhalb einer Wirkung die engste Geltung (ADR §7). So verhält sich der Server heute schon
(`_exception` in `routers/objects.py`: erst der Skip, dann die Marke der Bewertung, dann die engste stumme Ausnahme). Der
ADR-Satz „gewinnt die engste“ bleibt damit für den Grund am Objekt richtig. Wörtlich über Wirkungen hinweg gelesen, hieße
er: Ein dauerhaft stummer Check liefe weiter, obwohl sein Server gerade „nicht prüfen“ trägt. Die ADR bekommt dazu einen
Nachtrag.

## Nicht-Ziele

- „Nicht prüfen“ mit Bedingung: bleibt 422. Der Skip eines Servers hielte auch den Check an, dessen Objekt die
  Bedingung liest; die Ausnahme schaltete sich selbst ein und aus.
- „Nicht prüfen“ auf einer Regel (ADR §7: ein Check läuft ganz oder gar nicht) und auf allen Servern (`all`).
- Neue Wirkungen für die Geltung Cluster (R-1535: ein Gast, nur „nicht bewerten“); die Roadmap-Zeile nennt sie nicht.
- Weniger erheben auf dem Host bei „nicht prüfen“ eines Objekts: Der Agent sammelt weiter, der Dienst verwirft.
- Meldung je Objekt (ADR P3) und eine Entwarnungs-Haltezeit je Objekt.

## Betroffene Komponenten & Dateien

**Monitoring** (`apps/monitoring/`):
- `alembic/versions/<neu>_exception_matrix.py`; `app/models.py` (`MonitorCheck`, `MonitorState`).
- `app/exception_scope.py`: `runs`, `skipped`, `check_runs`, `load_skips` (geteilt); Leser für Objekt-Skip, Check-weites
  „nicht bewerten“ und Objekt-/Regel-„nicht melden“.
- `app/exception_sync.py` (neu): führt zeitliche und breite Ausnahmen nach. `app/scheduler.py`, `app/main.py`: Job und
  Start.
- `app/check_engine.py`, `app/routers/agent.py`, `app/alerter.py`, `app/alert_bundle.py`: kein Ergebnis und keine
  Meldung eines Checks, der nicht mehr läuft; Meldestand.
- `app/bell_catch_up.py`: Meldestand und der Text „von einer Ausnahme geschlossen“.
- `app/routers/exceptions.py`, `app/schemas.py`: Matrix. `app/routers/checks.py`, `app/check_switch.py`: Schalter unter
  einer fremden Ausnahme, Anzeige. `app/routers/objects.py`: Marke und Anzeige.
- `app/discovery.py`, `app/module_sync.py` (`sync_catalog`): nur der eigene dauerhafte Skip zählt als ausgeschaltet.

**Desktop-UI** (`apps/desktop/ui/src/`): `lib/models/monitorExceptions.ts`, `lib/models/monitorObjects.ts`,
`components/monitoring/ExceptionDialog.svelte`, `components/monitoring/objects/ObjectDrawer.svelte`,
`components/monitoring/objects/CheckActions.svelte`, `lib/i18n/dictionaries.ts`.

**Desktop-E2E**: `apps/desktop/e2e/test/specs/monitoring-exceptions.live.js`.

**Hub, Web, Agent**: keine Änderung. Der Proxy lässt `exceptions` durch und verlangt Admin; der Agent liest seinen
Plan wie bisher.

## Datenmodell / API / Migrationen

**Migration** (additiv, eine Datei auf `e7a9c1d3f5b8`), alle Spalten `nullable`, Bestand `NULL`:

| Spalte | Bedeutung |
|---|---|
| `monitor_checks.skipped_by` | Id der zeitlichen oder breiten Skip-Ausnahme, die den Check gerade anhält |
| `monitor_states.reporting` | JSON: der Meldestand, wenn Objekte oder Regeln nicht gemeldet werden, sonst `NULL` |

Der Downgrade löscht zuerst, was die Fassung davor nicht kennt (`skip` außer dauerhaft am Check, `no_rating` auf
check/check_type/server/tag, `no_notify` auf object/rule), dann die Spalten.

### Nicht prüfen: Marke am Check

Der dauerhafte Skip am Check bleibt, wie er ist (`_SKIP`, Schalter, R-2137). Zeitliche und breite Skips kann eine
SQL-Bedingung nicht auswerten (Wochenfenster in einer Zeitzone, Tags), rund zwanzig Leser fragen `runs` aber in SQL.
Deshalb gibt es zwei Antworten auf „läuft der Check?“:

- **`runs` (SQL) und `check_runs` (ein Check):** Spalte `enabled` an, kein `_SKIP`, `skipped_by` leer. Danach richten sich
  Listen und Scheduler. Die Marke ist ein Zwischenspeicher, höchstens eine Minute alt.
- **`running_now` (live):** wertet die aktiven Skips jetzt aus. Vier Stellen fragen es und verwerfen sonst: vor dem
  Lauf (`_load_run`), beim Schreiben seines Ergebnisses unter der Sperre (`_apply_locked`), bei der Auswahl der Checks
  eines Berichts (`_push_checks`) und vor der Meldung (`_claim_transition`, Sammelmeldung). Ein Server geht genau zum
  Fensterbeginn aus; ein Lauf, der da noch unterwegs ist, setzte sonst jede Nacht einen Alarm. Beim Schalter gibt es
  dieselbe Lücke heute schon.

`exception_sync.settle(db, now)` vergleicht je Check die engste aktive Skip-Ausnahme mit der Marke und führt sie nach:

- **Beginn:** Marke setzen, `notified_status = ok`, Job aus dem Scheduler. Die Entwarnung der Glocke schickt der
  vorhandene Nachhol-Job binnen einer Minute; `settle` sendet selbst nichts, damit ein hängender Hub kein Fenster offen hält.
- **Ende:** Marke leeren, Status `unknown`. Die Fehlerzähler bleiben, anders als beim Schalter: Ein 24-h-Check mit drei
  Fehlversuchen und einem nächtlichen Fenster käme sonst nie auf drei. Der Job kommt mit dem letzten Lauf zurück
  (`add_check(last_run=…)`, ohne einen: Anlage des Checks): Ein überfälliger Check läuft binnen einer Minute, sonst
  begänne seine Periode jede Nacht neu und er liefe nie. Nur `agent_ping` wartet eine volle Periode, bis der Agent
  wieder berichten konnte.

Aufgerufen wird es vom System-Job `system:exceptions` (alle 60 s), einmal beim Start vor `load_all_checks` und nach jeder
Änderung einer Ausnahme (dort höchstens 200 Checks, den Rest übernimmt der sofort angestoßene Job). Je Check eine
Transaktion, erst die Check-Zeile (`FOR NO KEY UPDATE`), dann der Zustand (`lock_state`), dann Soll und Marke neu lesen;
ein Fehler an einem Check hält die übrigen nicht auf. Ein Lock im Prozess verhindert, dass der Job mit einer alten
Liste eine gerade beendete Marke wieder setzt. Neue Checks und geänderte Tags fängt der nächste Lauf.

**Schalter unter einer fremden Ausnahme:** Er beendet nur den eigenen dauerhaften Skip. Hält eine zeitliche oder breite
Ausnahme den Check an, antworten `POST /checks/{id}/toggle` und ein `PUT` mit `enabled: true` mit 409 und nennen sie. Ein
`PUT`, das den gelesenen Wert `false` zurückschickt, ändert nichts.

**Modul-Erkennung und Katalog-Abgleich:** Ein Check unter einer zeitlichen oder breiten Ausnahme gilt weiter als
beobachtet. Sonst meldete jedes Fenster Funde, und ein Katalog-Update, das in ein Fenster fällt, ginge verloren
(`sync_catalog` merkt sich die Version in jedem Fall).

### Nicht prüfen und nicht bewerten auf einem Objekt: stiller Beginn

Der Skip nutzt den Ausschluss von „nicht bewerten“ und steht davor. `disk_forecast` liest denselben Leser. Nimmt ein
Bericht ein Objekt oder eine Regel neu aus, gilt eine Besserung in diesem Lauf als quittiert: keine Haltezeit, keine
Entwarnung, die Glocke räumt der Nachhol-Job auf. Erkannt wird es an den Marken des letzten Laufs
(`monitor_object_state.excluded`, `details.excepted`). Das behebt den Beleg oben auch für bestehende Ausnahmen. Bessert
sich im selben Lauf ein anderes Objekt wirklich, entfällt dessen Mail; die Glocke stimmt.

### Nicht bewerten auf Check, Check-Typ, Server, Tag: Anzeige statt Zustand

Der Zustand wird immer echt bewertet und gespeichert. Die Ausnahme wirkt an zwei Stellen:

- **Anzeige:** `GET /checks`, `/checks/{id}`, `/status/summary` und `/objects` zeigen `ok` bzw. `not_collected` mit Marke,
  Werte ohne Bewertung, wie `/objects` es für einen Skip schon tut.
- **Meldung:** Der Alerter und die Sammelmeldung behandeln sie wie „nicht melden“. Beim Beginn quittiert `settle` ein
  gemeldetes Problem, und der Nachhol-Job schließt den Alarm der Glocke.

Bedingungen, Host-down und die Diagnose der zentralen Checks lesen weiter den echten Stand. Ein Server mit „nicht
bewerten, solange Objekt X kritisch ist“ schaltet sich so nicht selbst ab.

### Nicht melden auf Objekt und Regel: zweite Bewertung

Der Alerter meldet je Check, nicht je Objekt. Der Push-Pfad bewertet deshalb bei einer solchen aktiven Ausnahme ein
zweites Mal, mit den stummen Objekten (`NO_RATING`) und Regeln (`EXCEPTED_RULES`) ausgenommen, aus demselben Bericht und
gegen dieselben Details; das ist reine Rechenarbeit. Objekte und Details der zweiten Runde verfallen. Ihr Ergebnis läuft
durch dieselbe Dämpfung mit eigenen Zählern in `reporting`: `{status, message, fail_count, ok_count, stage_count,
last_raw_status, muted}`; `muted` nennt die stummen Objekte und Regeln. Die Zähler starten mit denen des Checks, sonst
gälte eine zweite, längst kritische Platte zuerst als gebessert.

Den **Meldestand** (`reporting`, wenn gesetzt, sonst der Zustand des Checks) lesen `apply_result` für seine
Entscheidung, `_claim_transition`, `build_message` und `lag_target`. Farbe, Verlauf, Host-down und Sammelmeldung
bleiben beim Zustand. Kommt eine Ausnahme hinzu, gilt der stille Beginn oben, nur für den Meldestand. Endet die letzte,
wird `reporting` leer, und der Alerter sieht den Unterschied zum gemeldeten Stand.

`disk_forecast` ist ein eigener Check und meldet einen stummen Mount weiter; ihn schaltet eine Ausnahme auf dem Check
stumm.

### Text der Glocke

Schließt eine Ausnahme den Alarm, sagt die Glocke das („closed by an exception“) statt „The check is OK again“ oder
„disabled“. Das gilt auch für die bestehende Objekt-Ausnahme „nicht bewerten“: Dort ist der Satz heute falsch.

### API

Keine neuen Felder. `POST`/`PUT /exceptions` nehmen die Matrix oben; der Rest bleibt 422. `GET /objects` nennt in
`exception` auch einen Objekt-Skip, eine Check-weite „nicht bewerten“- und eine Objekt-„nicht melden“-Ausnahme. Die
Details einer Probe nennen stumme Regeln in `muted`, wie heute die ausgenommenen in `excepted`.

## Externe Integrationen

Keine neuen. APScheduler (Job vorziehen über `modify_job(next_run_time=…)`) ist schon im Einsatz.

## Trade-offs & Alternativen

- **Marke am Check oder Auswertung je Leser.** Je Leser auszuwerten, hieße rund zwanzig SQL-Filter in Python-Filter
  umzubauen; Entwarnung und Neustart bräuchten trotzdem einen gespeicherten Vorzustand. Empfehlung: Marke für die
  SQL-Leser, Live-Prüfung dort, wo ein Fehler einen Alarm setzt.
- **Alle Skips über die Marke oder nur die neuen.** Alle hieße den Schalter, die Datenübernahme (R-1637) und ihre Tests
  umzubauen, ohne dass sich etwas verbessert. Empfehlung: nur die neuen.
- **„Nicht bewerten“ als Anzeige oder als umgeschriebener Zustand.** Umschreiben setzt den Fehlerzähler zurück (nach dem
  Ende drei Läufe bis zur Meldung, bei 24 h drei Tage), braucht nach dem Ende einen Lauf und lässt Bedingungen auf
  sich selbst wirken. Preis der Anzeige: vier Leser kennen sie, und Verlauf wie Statusreihe zeigen während der Ausnahme
  den echten Status. Empfehlung: Anzeige.
- **Meldestand aus den Objektzuständen ableiten oder zweimal bewerten.** Ableiten spart die zweite Bewertung, trifft
  aber nicht immer den Status des Checks (Rest ohne Objekt, gehaltene Stufe, Regeln haben kein Objekt) und hat keine
  Haltezeit. Empfehlung: zweimal bewerten.
- **Unbewertet als `ok` oder als neuer Status.** Ein neuer Status bräche ältere Desktops und die Zählung. Empfehlung:
  `ok`, grau über die Marke am Objekt.

## Risiken & Rollback

- **Falsche Stille** ist das schwerste Risiko. Gegenmittel: `settle` ist ein Vergleich, kein Ereignis; Zähler und letzter
  Lauf überstehen ein Fenster; Bedingung ohne Daten ruht (wie heute). Tests: 24-h-Check mit nächtlichem Fenster über
  mehrere Tage, Neustart mitten im Fenster, zweites kritisches Objekt neben einem stummen.
- **Bestehende Ausnahmen** wirken wie heute, mit zwei gewollten Korrekturen: der stille Beginn eines Fensters und der
  Text der Glocke. Ohne neue Kombination bleiben beide Spalten leer.
- **Sperren:** Die Reihenfolge ist aus Code und Postgres-Sperrregeln hergeleitet, nicht unter Last nachgestellt; T3 fährt
  Push und `settle` gegeneinander auf der Test-DB.
- **Ein Check, der das Fenster über fehlerhaft war,** meldet beim ersten fehlgeschlagenen Lauf danach, ohne neue
  Dämpfung. Wer einen Server morgens hochfährt, legt das Ende des Fensters hinter den Start.
- **Rollback:** Downgrade (oben), sonst das Backup.

## Doku-Impact

- `docs/admin/monitoring.html` (+ en): Wirkungen, Matrix, Vorrang, Schalter unter einer fremden Ausnahme.
- `docs/developer/monitoring.html` (+ en): Marke, `settle`, Anzeige „nicht bewerten“, Meldestand, Migration.
- `docs/developer/api-reference.html` (+ en): Matrix, 409 des Schalters.
- `docs/adr/0004-monitoring-neuordnung.md` §7: Nachtrag R-1903 zum Vorrang.
- `changelog.d/arch-monitoring-neu-p2b-matrix.md`, umlautfrei.

## Offene Fragen

Keine, die den Bau aufhält. Vier Festlegungen, die Kevin umdrehen kann:
1. Vorrang der stärkeren Wirkung (oben, heutiges Verhalten).
2. Cluster-Ausnahmen bleiben bei „nicht bewerten“.
3. Der Verlauf zeigt unter einem Check-weiten „nicht bewerten“ den echten Status.
4. Der neue Text der Glocke gilt auch für bestehende Objekt-Ausnahmen.
