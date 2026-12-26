# Monitoring-Neuordnung P2c — Objekte, Querschnitte, Detailblöcke; die alte Server-Ansicht fällt (R-1886, R-1534, R-1535, R-1536, R-1537, R-1538, R-1544)

Stand `origin/main@f7e54e4a5`, Alembic-Kopf des Monitorings `d5f7a9c1e3b6`. Grundlage: ADR 0004
(`docs/adr/0004-monitoring-neuordnung.md`, §3, §3.1, §4, §7, §13, §15), der P2-Zuschnitt in
`docs/features/arch-monitoring-neu-p2.md` (Kevin 2026-11-30), P2b (`docs/features/arch-monitoring-neu-p2b.md`) und
das abgenommene Mockup `apps/desktop/ui/src/mockups/monitoring-neu/` (`views/ObjectsView.svelte`,
`views/CrossView.svelte`, `views/sorting.ts`). Das Mockup wird nicht importiert (`isolation.test.ts`), seine
Bausteine werden neu geschrieben.

## Problem / Motivation

**R-1886 (FEAT).** Seit P2a gibt es zwei Server-Ansichten nebeneinander: die neue Seite mit Objekten und Schublade
und die bisherige mit Karten (`MonServerDashboard.svelte`, Schalter „Bisherige Ansicht“). Die neue Seite deckt noch
nicht alles ab: Verlauf je Server, Dienste-Liste, Zugangsdaten der Module, SMART-Attribute, Pool-Aufbau,
Backup-Auftrag, Prozesse und einige Aktionen am Check gibt es nur in der alten. Über alle Server hinweg gibt es nur
drei eigene Tabellen (Zertifikate, Backups, Updates), die je ihre eigene Darstellung haben. Wer wissen will, welche
Platte im ganzen Bestand die schlechteste ist, öffnet Server für Server.

**R-1534, R-1535, R-1536 (FEAT, Backups).** Eine ausgenommene oder gestoppte VM verschwindet aus der Backups-Ansicht.
Eine VM lässt sich nur im Check-Dialog über VMIDs ausnehmen, und zwar je Server; ein Proxmox-Knoten meldet aber alle
Gäste seines Clusters, dieselbe VM steht also in mehreren Checks. Die Tabelle sagt „innerhalb 26 h“, nennt aber nicht,
wann das letzte Backup lief.

**R-1537 (FEAT, SMART).** Der Checker liefert je Platte mehr, als die Oberfläche zeigt: nicht korrigierbare Fehler,
CRC-Fehler, Media-Errors, das SMART-Urteil des Laufwerks. Der Grund der Einstufung steht nicht an der Platte.

**R-1538 (FEAT).** Eine Ausnahme beginnt heute immer in der Schublade. In Listen fehlt der kurze Weg, und ausgenommene
Objekte sind dort nicht zurückzuholen.

**R-1544 (FEAT).** Von der Serverseite im Monitoring führt kein Weg zur Verbindung dieses Servers.

## Ziel

1. **Reiter „Objekte“**: alle Objekte aller Server in einer Tabelle, schlechteste zuerst, Ausgeblendete am Ende mit
   Grund. Filter Art, Zustand (mit „Nur Probleme“), Server; Suche; Schalter „Ausgeblendete zeigen“; je 200 Zeilen,
   dann „N weitere anzeigen“. Ein Klick auf die Zeile öffnet die Schublade.
2. **Reiter „Querschnitte“** mit neun Sichten: Platten, Backups, Pools, Container, Zertifikate, Domains, Updates,
   Mounts, Dienste. Jede Zeile folgt derselben Grammatik (ADR §3): Hauptzustand mit Grund und „seit“, dann höchstens
   vier Kennzahlen mit Schwelle, der Rest in der Schublade. Je 150 Zeilen. Die bisherigen Reiter Zertifikate, Backups
   und Updates gehen darin auf.
3. **Detailblöcke der Schublade** je Objektart: SMART-Werte, Pool mit vdevs und Scrub, Backup (letztes Backup, Größe,
   Ziel, Prüfung, Auftrag, letzter Fehler), Container (Compose, Ports, Neustarts), Prozesse zu CPU und Speicher,
   ausstehende Pakete, Prognose je Mount, Regelwerte eines Modul-Checks, Diagramm des Checks. Nur, was Agent und
   Checker heute liefern; Fehlendes heißt „nicht erhoben“ (ADR, Invariante 2).
4. **Backups** (R-1534, R-1535, R-1536): ausgenommene und gestoppte Gäste grau sichtbar („Ausnahme“ bzw. „gestoppt,
   nicht bewertet“); echte Zeit des letzten Backups; Zusammenfassung oben (ok, veraltet, fehlt, ausgenommen,
   gestoppt), die zugleich filtert; Gruppen nach Cluster bzw. Server; je Zeile „Ausnahme hinzufügen“ und „aufheben“.
   Die Ausnahme gilt für den ganzen Cluster, auch für später hinzukommende Knoten.
5. **Ausnahme-Knopf** (R-1538) in jeder Zeile von Platten, Backups, Container, Mounts, Dienste und Reiter Objekte: nur
   für Admins, über den vorhandenen Dialog mit Rückfrage, Grund und Audit; an einer ausgenommenen Zeile hebt er auf.
   Eine Ausnahme aus einer Einstellung des Checks oder seiner Vorlage wird erklärt und verlinkt, nicht aufgehoben. Der
   Dialog nennt weiter das Wartungsfenster als den Weg für „vorübergehend nicht melden“. An einem Dienst wirkt die
   Ausnahme vorerst nur im Modus `auto`; der Modus `list` (T17) folgt in `kern-monitoring-70`.
6. **SMART** (R-1537): je Platte Zustand mit Grund, Temperatur gegen Schwellen, Laufzeit und Verschleiß bzw. defekte
   Sektoren; alle übrigen Werte in der Schublade.
7. **„Verbinden“** (R-1544) im Kopf der Serverseite: startet die zuletzt benutzte Verbindung des Servers, der Pfeil
   öffnet alle. Ohne Verbindung sehen Admins „Verbindung anlegen“ mit vorbelegtem Server, andere nichts.
8. **Parität** (Liste unten), danach fällt die alte Ansicht samt Schalter.

## Nicht-Ziele

- Matrix im Alarm-Dialog (R-1903), Regel-Editor (P2d, R-1887), Sensoren und Kennzahlen zentraler Checks (P2e, R-1888),
  VM-Reihen je Objekt (P2f, R-1889), „Alle Server“, Lagekarte und Kacheln (P3; `MonServerGrid` bleibt), Abdeckung (P4).
- Keine Fernaktionen (ADR §15): kein Neustart eines Dienstes, kein Scrub, kein Backup-Start.
- Der Agent bleibt unverändert: keine Kapazität der Platten, kein Knoten je Gast, keine Gesamtzahl aller Updates.
- Das Laden der Objekte im Ausnahme-Dialog (R-2083) wartet auf Kevin und bleibt, wie es ist.
- Der Mockup-Baum bleibt stehen; seinen Wegfall entscheidet Kevin (R-2203).

## Paritätsliste

| Bisher | Künftig | Task |
|---|---|---|
| Kopf: Name, Status, Scan, Wartung, Check neu | Kopf der Serverseite (seit P2a) | — |
| Problemzeile, Totmann-Leiste, Übernahme-Hinweis, Funde | Serverseite (seit P2a) | — |
| Karte System: Verlauf (`HistoryPanel`) | Abschnitt „Verlauf“ der Serverseite | T11 |
| System: Heartbeat (`SecHeartbeat`) | Totmann-Leiste und Objekt des Checks (seit P2a) | — |
| System: Live-Werte, Top-Prozesse (`SecLive`) | Kacheln, Objekte CPU/Speicher/Mount, Block „Prozesse“ | T9 |
| System: Netzwerk (`SecNetwork`) | Objekt des Checks, Diagramm in der Schublade, Latenz im Verlauf | T9, T11 |
| System: Updates, Neustart, Zeit, Logs (`SecSystem`) | Objekte (seit P2a), Block „Pakete“, Regelwerte | T9 |
| Meldung eines Checks, die keines seiner Objekte trägt (OOM, Quelle nicht erreichbar) | Objekt des Checks, vom Dienst geliefert; beendete Prozesse in der Schublade | T16, T11 |
| System: ZFS (`SecZfs`) | Objekt Pool, Block „Pool“; Querschnitt Pools | T5, T8 |
| System: SMART (`SecSmart`) | Objekt Platte, Block „SMART“; Querschnitt Platten | T5, T8 |
| System: Prognose (`SecForecast`) | Block „Prognose“ am Mount; Kennzahl im Querschnitt Mounts | T5, T9 |
| Karte Dienste (`SecServices`) mit „Ignorieren“ | Objekte Dienst mit Ausnahme-Knopf, wirksam im Modus `auto` (`list`: `kern-monitoring-70`); Querschnitt Dienste | T4, T5 |
| Alle Dienste eines Servers (`ServiceList`) | Aktion „Alle Dienste“ der Serverseite | T11 |
| Karte Docker (`SecDocker`) | Objekte Container, Block „Container“; Querschnitt Container | T5, T9 |
| Karte Backups (`SecBackups`) | Objekte Backup, Block „Backup“; Querschnitt Backups | T6, T8 |
| Modul-Karten mit Regelwerten (`ModuleCard`) | Objekt des Checks, Block „Regeln“ | T9 |
| Zugangsdaten eines Moduls (`CredentialDialog`) | Aktion der Schublade | T10 |
| Check ein- und ausschalten, bearbeiten, jetzt prüfen | Aktionen der Schublade | T10 |
| Auf Vorlage zurücksetzen, abweichende Felder | Aktionen und Hinweis der Schublade | T10 |
| Diagramm eines Checks (`ExpandChart`) | Block „Diagramm“ | T9 |
| Kosten der Überwachung (`MonCosts`) | Serverseite (seit P2a) | — |
| Checks ohne Server | Serverseite „Ohne Server“ mit denselben Bausteinen | T13 |
| Reiter Backups | Querschnitt Backups | T6 |
| Reiter Zertifikate (mit Domains) | Querschnitte Zertifikate und Domains | T7 |
| Reiter Updates | Querschnitt Updates | T7 |

Die Abschlussprüfung geht die Liste Zeile für Zeile am gebauten Stand durch; T14 belegt sie mit Screenshots echter
Zustände, hell und dunkel, die Kevin vor dem nächsten Release bekommt (Abnahme von P2 als Ganzes, P2a-Spec).

## Betroffene Komponenten & Dateien

- **Monitoring:** `app/checkers/plugins.py` (`ProxmoxBackupChecker`, `_backup_details`), `app/exception_scope.py`,
  `app/models.py`, `app/schemas.py`, `app/routers/exceptions.py`, `app/routers/agent.py`, `app/routers/objects.py`,
  eine Alembic-Migration.
- **Server:** keine Änderung; der Proxy reicht `objects` und `exceptions` schon durch, verlangt für Schreiben einen
  Admin und schreibt das Audit.
- **Desktop-UI:** neu `lib/stores/monitorFleet.ts`, `lib/models/monitorCross.ts`, `components/monitoring/fleet/`
  (Reiter und Tabelle), `components/monitoring/objects/detail/` (Blöcke), `objects/ExceptionButton.svelte`,
  `objects/ServerConnect.svelte`; geändert `lib/api/types.ts`, `lib/models/{monitorExceptions,checkDetails}.ts`,
  `lib/stores/{monitoring,monitorObjects}.ts`, `pages/Monitoring.svelte`,
  `components/monitoring/{ExceptionDialog,MonitoringHidden,MonitoringOverview}.svelte`,
  `objects/{ObjectDrawer,ServerObjectsPage}.svelte`, `lib/i18n/dictionaries.ts`; entfallen `MonServerDashboard`, die
  `Sec*`-Abschnitte, `MonCheckLine`, `ModuleCard`, `cross/{CertsView,BackupsView,UpdatesView}`.
- **Desktop-E2E:** die Monitoring-Specs, `lib/monitoring-live.js`, `scripts/tests/desktop_e2e_monitoring.sh`.

## Datenmodell / API / Migrationen

**Ergebnis `proxmox_backup`** (additiv):
- `_details.vms[]` trägt zusätzlich `lastBackupTs` (Unix-Sekunden oder `null`).
- `_details.unrated[]`: die nicht bewerteten Gäste mit denselben Feldern, dazu `reason` (`excluded`, `stopped`). Eine
  eigene Liste, weil ein Desktop bis 0.48.x einen unbekannten `backupStatus` in `vms` als „ok“ liest.
- Metriken `proxmox_backup_excluded` und `proxmox_backup_stopped`. Beides alarmiert nie.

**Geltung Cluster** (`monitor_exceptions`):
- Neue Spalte `cluster` (`String(255)`, nullable, ohne Default); `scope_kind = "cluster"` mit `scope_value` =
  Cluster-Name, `object_kind = "guest-backup"`, `object_pattern` = VMID. Migration auf `d5f7a9c1e3b6`, Downgrade löscht
  die Zeilen dieser Geltung und dann die Spalte.
- Nur Wirkung `no_rating`, mit allen Dauern; keine Wertbindung und keine Bedingung, denn beide lesen Objekte eines
  einzigen Servers.
- Rang wie in ADR §7: nach Tag, vor „alle“ (`SCOPE_RANK`); die engste gewinnt weiter.
- Bewertung: der Push-Pfad kennt den Cluster aus dem Report (`proxmox.cluster_name`) und lädt zu den Ausnahmen des
  Checks die des Clusters. Ein neuer Knoten ist damit ohne Zutun erfasst.
- Zählung, „kein Objekt mehr“ und Prüfhinweis lesen das Attribut `cluster` der vorhandenen Objekte.
- Anlegen, Ändern und Beenden bewerten jeden betroffenen `proxmox_backup`-Check sofort neu (`_rerate`, je Check).
- Ein Gast ohne Cluster-Namen (Einzelknoten) bekommt wie bisher eine Objekt-Ausnahme.

`GET /objects` und `GET /exceptions` behalten ihre Form; `scopeKind` kennt den Wert `cluster`. Ein älterer Desktop
zeigt eine solche Ausnahme ohne übersetzte Geltung, bearbeitet sie aber nicht falsch: der Server prüft jede Eingabe.

**Desktop:** Der Flotten-Bestand lädt `GET /objects` ohne `server_id` seitenweise (1000, höchstens zehn Seiten wie die
Serverseite, danach ein sichtbarer Hinweis), nur solange einer der beiden Reiter offen ist.

## Externe Integrationen

Keine neuen. VictoriaMetrics bekommt zwei weitere Reihen über den vorhandenen Schreibweg. Die Proxmox-Daten stammen
aus dem bestehenden Agent-Report.

## Trade-offs & Alternativen

- **Cluster als eigene Geltung statt einer Zeile je Check.** Mehrere Objekt-Ausnahmen in einer Transaktion kämen ohne
  Migration aus. Dann stünde dieselbe VM aber mehrfach in „Ausgeblendet“, ein neuer Knoten würde wieder alarmieren,
  und Aufheben müsste die Geschwister suchen. Die Spalte ist nullable und rein additiv. Gewählt: eigene Geltung.
- **Gleichnamige Cluster.** Der Cluster-Name ist nicht weltweit eindeutig. Der Dialog nennt deshalb vor dem Speichern
  die betroffenen Server.
- **Ein Bestand für beide Reiter statt einer Route je Querschnitt.** Weniger Server-Code und dieselben Zustände überall;
  Kosten: bis zu zehn Seiten beim Öffnen. Eine serverseitige Filterung lohnt erst, wenn die Grenze real erreicht wird.
- **Zertifikate und Domains.** Zentrale Checks haben noch kein eigenes Objekt mit Kennzahlen (P2e). Die Sichten nehmen
  den Zustand vom Objekt des Checks und Ablauf, Aussteller und Namen aus dessen Details. Die Oberfläche bewertet nicht.
- **Alte Ansicht sofort entfernen statt eine Version lang behalten.** Kevin hat den Wegfall mit P2c diktiert; zwei
  Ansichten hießen doppelte Pflege jeder Änderung.

## Risiken & Rollback

- **Vergessene Funktion der alten Ansicht:** Paritätsliste, Abschlussprüfung, Screenshots. Die alte Ansicht fällt in
  einem eigenen Commit (T13), der sich einzeln zurücknehmen lässt.
- **Falsch stumm:** Eine Cluster-Ausnahme trifft mehr als eine Objekt-Ausnahme. Sie gilt nur für eine Art, eine VMID
  und einen Cluster, steht in „Ausgeblendet“ und wird nach 90 Tagen zur Prüfung vorgelegt. Tests: anderer Cluster,
  andere VMID, fehlender Cluster-Name im Report.
- **Große Bestände:** Tabellen zeigen 200 bzw. 150 Zeilen; Sortieren und Filtern laufen auf dem geladenen Bestand.
- **Rollback:** Ein älterer Dienst liest die neue Spalte nicht; das Downgrade entfernt Zeilen und Spalte. Die Details
  sind additiv.
- **Überschneidung:** `feature/klein-nachlese-35` ändert dieselben E2E-Specs; T14 steht deshalb am Ende und beginnt mit
  einem Merge von `origin/main`.

## Doku-Impact

`docs/admin/monitoring.html` (Server-Seite, Bisherige Ansicht, Querschnitte, Ausnahmen, SMART, Verlauf) und
`docs/developer/monitoring.html` (Ausnahmen, Objekte), je DE und EN; ADR 0004 (§7 Geltung Cluster umgesetzt, §13 P2c);
`changelog.d/arch-monitoring-neu-p2c.md`.

## Offene Fragen

Keine, die den Bau aufhalten. Die Geltung „ganzer Cluster“ (Kevin 2026-11-17), der Wegfall der alten Ansicht (Kevin
2026-11-30) und die Oberfläche (ADR §3.1) sind entschieden. Kevins Abnahme von P2 steht vor dem nächsten Release aus.
