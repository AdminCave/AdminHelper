<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktopui-1 — Monitoring im Desktop-UI: Daten bleiben stehen, Bedienung sicher

Roadmap: R-1974, R-1975, R-1976, R-1977, R-2075, R-2076, R-2077, R-2078, R-2079, R-2080, R-2081, R-2082
(Projekt-Audit 2026-12-09, Kevin 2026-12-09: angenommen).

## Problem

Die Monitoring-Ansichten des Desktop-UI verlieren mit jedem 30-s-Poll Zustand oder zeigen Falsches:

- **R-1974:** Die Vorlagen-Zuweisung im Server-Reiter Monitoring wird mit einem Klick auf ein kleines `×` ohne
  Rückfrage entfernt; der Server löscht dabei alle Checks und Alarmregeln der Vorlage für den Server.
- **R-1975:** Ein einzelner gescheiterter `/status`-Poll leert `checks` im Store; die Übersicht baut sich ab, offene
  Schublade und Dialoge samt Eingaben gehen verloren, die Reiter Zertifikate/Backups/Updates melden „kein Check“.
- **R-1976:** Die Kosten-Karte der Server-Seite leert sich, lädt neu und klappt zu, sooft der Objekt-Store emittiert.
- **R-1977:** Heartbeat-Leisten, Sparklines und die offene Detailgrafik leeren sich und laden mit jedem Poll neu
  (Kachelansicht: ein Metrik-Abruf je Kachel und Poll für Daten im 15-min-Raster); die Heartbeat-Leiste hat keinen
  Generationszähler, eine späte Antwort überschreibt eine neuere.
- **R-2075:** Alerts, Log und Vorlagen zeigen „Keine …“ während des Ladens und nach einem Ladefehler.
- **R-2076:** Das Alert-Log nennt weder Check noch Server noch Regel; die Regelliste zeigt den Server-Bezug nicht.
- **R-2077:** Compose-Gruppen (`<details open={…}>`) springen mit jedem Poll auf den Ausgangszustand zurück.
- **R-2078:** Umschalter auf dem nicht idempotenten `/toggle` haben keine Sperre: ein Doppelklick hebt sich auf.
- **R-2079:** Einheit und Achse hängen am Check-Typ statt an der Reihe: Temperaturreihen erscheinen als „%“ auf
  fester 0–100-Achse.
- **R-2080:** Eine fehlende SMART-Temperatur erscheint als „0°C“ und „0 °C max“.
- **R-2081:** Die Statusleiste gibt jeder Stichprobe dieselbe Breite (Lücken verschwinden) und zeigt Zustände nur als
  Farbe, ohne Textersatz.
- **R-2082:** Die Check-Zeile ist ein `role="button"` mit verschachtelten Knöpfen, reagiert nur auf Enter, hat kein
  `aria-expanded`, ihr Statuspunkt keinen Namen.

## Ziel & Nicht-Ziele

Ziel: Polls aktualisieren Daten, ohne Bedienzustand (offen/zu, Eingaben, Auswahl) und schon geladene Grafiken zu
verwerfen; Laden, Fehler und „leer“ sind unterscheidbar; zerstörerische und nicht idempotente Aktionen sind gesichert;
Einheiten stimmen; die Check-Zeile ist per Tastatur und Screenreader bedienbar.

Nicht-Ziele: keine neue Ansicht und kein Umbau auf die Monitoring-Neuordnung (P2c ff.), keine API-Änderung (das
Alert-Log löst Check, Server und Regel im Client über die schon geladenen Listen auf), kein Server- oder Agent-Code.

## Betroffene Komponenten & Dateien

Nur `apps/desktop/ui/src/` (Komponente `desktop-ui`): `components/infra/tabs/MonitoringTab.svelte`,
`lib/stores/monitoring.ts`, `components/monitoring/MonitoringOverview.svelte`, `pages/Monitoring.svelte`,
`components/monitoring/objects/ServerObjectsPage.svelte`, `components/monitoring/card/MonCosts.svelte`,
`components/monitoring/MonHeartbeatBar.svelte`, `MonServerGrid.svelte`, `MonServerDashboard.svelte`,
`MonSparkline.svelte`, `section/ExpandChart.svelte`, `MonitoringAlerts.svelte`, `MonitoringLog.svelte`,
`MonitoringTemplates.svelte`, `section/SecDocker.svelte`, `section/MonCheckLine.svelte`, `MonCurrentValues.svelte`,
`MonChart.svelte`, `section/SecSmart.svelte`, `MonStatusTimeline.svelte`, dazu die i18n-Dateien für neue Texte.

## Datenmodell / API / Migrationen

Keine. Die Desktop-Typen (`lib/api/types.ts`) bleiben unverändert; kein Gleichlauf mit `apps/web` nötig.

## Externe Integrationen

Keine.

## Trade-offs & Alternativen

- R-1975: Der Store behält nach einem gescheiterten Poll die letzten Checks und setzt nur `error`; die Übersicht zeigt
  den Fehler als Hinweis über den alten Daten. Alternative „alles leeren“ (heute) verwirft Eingaben; Alternative
  „Fehler still schlucken“ verschweigt veraltete Daten. Empfehlung: behalten plus Hinweis.
- R-1977: Grafiken laden nur neu, wenn sich Check-ID oder Zeitraum ändern oder die Daten älter als ihr Raster sind,
  und behalten bis zur Antwort die alten Punkte. Generationszähler je Komponente gegen späte Antworten.
- R-2081: Breite je Abschnitt nach Zeitanteil; Lücken ohne Stichprobe als eigener, neutraler Abschnitt; jeder
  Abschnitt mit Text (`title`/`aria-label`: Zustand, Zeitraum).

## Risiken & Rollback

Nur UI, hermetisch getestet (jsdom). Jede Task ist ein eigener Commit und einzeln per `git revert` zurücknehmbar.
Risiko: geänderte Poll-Logik lädt zu selten nach; Gegenmittel sind Tests, die nach Ablauf des Rasters neu laden.

## Doku-Impact

`docs/admin/monitoring.html` (DE+EN), Abschnitt „Übersicht: Server-Seite, Kacheln &amp; Heartbeat“, wo sich das
sichtbare Verhalten ändert (Rückfrage beim Entfernen einer Vorlage, Statusleiste nach Zeit, Fehlerhinweis statt
leerer Übersicht); Changelog-Fragment `changelog.d/kern-desktopui-1.md`.

## Offene Fragen

Keine aus Kevins Bereich: alle Zeilen sind angenommene Fehler; die Abhilfe folgt dem gewollten Verhalten.
