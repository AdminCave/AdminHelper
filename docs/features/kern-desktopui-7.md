<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktopui-7: Nachlese des Monitorings, Farben der Texte

Zug `tasks/kern-desktopui-7.md`: R-2488 und R-2567, beide unter `apps/desktop/ui`. Der Branch steht auf
`feature/arch-monitoring-neu-p2c`, der dieselben Dateien ändert; der PR folgt nach dessen Merge.

## Problem / Motivation

**R-2488** sammelt die Nits aus der Prüfung von kern-desktopui-1:
- Scheitert das Nachladen der Detailgrafik, ersetzt „Fehler beim Laden“ die Grafik, obwohl ihre Daten noch gelten.
  Sparkline und Heartbeat behalten ihre Punkte.
- Alarmregeln und Log melden einen Ladefehler doppelt: als Toast und im Hinweis mit „Erneut versuchen“.
- `MonCurrentValues` nimmt `checkType` entgegen und liest es nicht.
- Tests lassen Lücken: leere Vorlagenliste, Einheiten je Messreihe, Vorlagen nicht erneut laden, ein unbekannter
  Server im Log. Der i18n-Test sieht die Schlüssel nicht, die `models/notifications.ts` mit `tr(…)` holt.

**R-2567:** `--text-subtle` und das helle `--warning` erreichen im Desktop nicht den Kontrast 4,5:1, den WCAG AA für
Text verlangt. Das Web-Frontend hat seine Werte mit kern-web-6 schon geändert.

## Ziel & Nicht-Ziele

- Die Grafik bleibt nach einem gescheiterten Nachladen stehen. Ohne Daten für den gewählten Check und Zeitraum steht
  weiter der Fehler da: Eine Grafik des alten Zeitraums unter dem neuen Knopf wäre falsch.
- Das Log zeigt einen Ladefehler nur noch in der Liste. Alarmregeln und Vorlagen behalten den Toast: Das Log und die
  Übersicht laden sie mit und haben dort keinen eigenen Hinweis.
- Der Desktop nimmt die Werte des Web-Frontends; ein Test rechnet den Kontrast nach.
- Nicht Teil: die Farbpalette des Terminals (`lib/terminal/themes.ts`), eine eigene Palette mit eigenen Regeln.
- Entfallen: der Nit an `ModuleCard.svelte` (die Datei gibt es nicht mehr), die an `changelog.d` und Ledger von
  kern-desktopui-1 (veröffentlicht) und zwei an `MonitoringTab`, deren Wortlaut nicht erhalten ist; an den
  genannten Stellen war kein Mangel zu finden.

## Betroffene Komponenten & Dateien

`components/monitoring/section/ExpandChart.svelte`, `components/monitoring/MonCurrentValues.svelte`,
`lib/stores/monitoring.ts`, `styles/app.css`, dazu die Tests.

## Datenmodell / API / Migrationen

Keine.

## Trade-offs & Alternativen

Den Toast ganz zu streichen, auch bei Alarmregeln und Vorlagen, hieße, dass Log und Sammelzuweisung einen Fehler
verschweigen.

## Risiken & Rollback

Die Farben ändern sich sichtbar, von Kevin angenommen. Jede Task ist einzeln zurücknehmbar.

## Doku-Impact

Keine Seite unter `docs/` beschreibt diese Stellen; Changelog je Zeile mit Nutzerwirkung.

## Offene Fragen

Keine.
