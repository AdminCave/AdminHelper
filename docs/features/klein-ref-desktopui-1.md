<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-ref-desktopui-1 — Kleines im Desktop-UI, Teil 1 (R-2065, R-2083, R-2084, R-2187, R-2188, R-2189, R-2191, R-2193, R-2194, R-2195, R-2197)

Quelle: Projekt-Audit 2026-12-09 (UIL-12..24, UIM-13, UIM-15; `.ah-out/audit/AUDIT-2026-12-09.md`, lokal). Nur
`apps/desktop/ui/`; keine API, keine Migration, kein Rust.

## Problem
- **R-2065:** Die Normalisierung eines Zeitstempels ohne Zone steht sechsmal im Code, in zwei Formen (`endsWith('Z')`
  und Regex); `+00:00` wird von der kurzen Form falsch behandelt.
- **R-2191:** `timeAgo` zeigt einen Zeitstempel in der Zukunft (Uhrenabweichung) als „nie“.
- **R-2187 / R-2188:** `apiRequest` castet die Antwort ungeprüft auf `T`; der 90-s-Timeout lässt die Anfrage laufen,
  ein späteres Ergebnis geht verloren und bei Schreibaufrufen bleibt der Ausgang unklar.
- **R-2189 / R-2083:** `fetchObjects` kappt still bei 10 000 Objekten; der Ausnahme-Dialog lädt immer die Objekte aller
  Server, auch für enge Geltungen.
- **R-2193 / R-2195:** Der 30-s-Refresh läuft bei verborgenem Fenster weiter, `runCheck` setzt den Nachlade-Timer auch
  nach Verlassen der Seite; eine späte `loadDiscovery`-Antwort überschreibt die frischere von `requestScan`.
- **R-2194:** Die Benachrichtigungsseite berechnet Mitgliedschaften quadratisch (`includes` in Schleifen).
- **R-2197:** Massenaktionen in den Verbindungen schreiben im Server-Modus je Element und laden danach je Element neu.
- **R-2084:** Die Fehlerklasse „Poll erzeugt neue Objekte“ ist nicht getestet; Komponenten ohne Testdatei.

## Ziel & Nicht-Ziele
Ziel: je Zeile die im Audit beschriebene Änderung, mit einem Test, der ohne sie rot wird (Gegenprobe je Task).
Nicht-Ziele (YAGNI):
- Virtualisierung großer Listen (Teil von R-2194, R-2206): ändert die Tastaturnavigation → Frage an Kevin, siehe unten.
- Der Timeout bricht die Tauri-Anfrage nicht ab (`invoke` ist nicht abbrechbar): R-2188 macht den Ausgang sichtbar
  (Schreibaufruf: „Ergebnis unbekannt“) und verwirft die späte Antwort, mehr geht ohne Rust nicht.
- Alle 13 Komponenten ohne Test (R-2084): drei Komponenten plus die Fehlerklasse, der Rest bleibt Zeile.

## Betroffene Komponenten & Dateien
Alles unter `apps/desktop/ui/` (`desktop-ui`): `src/lib/utils/` (neuer Zeit-Helfer, `timeAgo`), `src/lib/models/{monitoring,
maintenance,monitorExceptions,monitoringText}.ts`, `src/components/infra/tabs/MonitoringTab.svelte`,
`src/components/monitoring/{MaintenanceModal,ExceptionDialog,MonitoringHidden}.svelte`, `src/lib/api/{request,monitoring}.ts`,
`src/lib/stores/{monitoring,monitorObjects,connections}.ts`, `src/pages/{Notifications,Connections}.svelte`.

## Trade-offs & Alternativen
- R-2187: nur eine Laufzeitprüfung der Form (Array/Objekt) an den Stellen, an denen Listen erwartet werden, kein Schema je
  Endpunkt (YAGNI; `types.contract.test.ts` deckt die Formen).
- R-2189: `fetchObjects` meldet die Kappung als Flag am Ergebnis statt zu werfen; die Aufrufer zeigen einen Hinweis.
- R-2197: ein `upsertMany`/`removeMany` im Store, das schreibt und genau einmal neu lädt; die Server-API bekommt keinen
  Bulk-Endpunkt (API-Vertrag wäre Kevins Bereich).

## Risiken & Rollback
Reine UI-Logik, je Task ein Commit, einzeln zurücknehmbar. Optik wird nicht berührt.

## Doku-Impact
Keine dokumentierte Funktion ändert sich sichtbar; nur ein Changelog-Fragment.

## Zurückgestellt (nächster Zug)
- **R-2206** (Virtualisierung, Serverfilter): offene Frage an Kevin (Tastaturnavigation, evtl. API) → `klein-tests-skripte-2`
  als Parkplatz, Frage im Gate-Bericht.
- **R-2190** (Terminal-Bytes als JSON-Zahlenfeld): die Änderung reicht in das Tauri-Command (`terminal_write`) und damit in
  den IPC-Vertrag → Kevins Bereich.
- **R-2074** (E2E-Wartezeiten, `jsClick`): läuft nur mit Display und Desktop-Binary, hier nicht belegbar → eigener Zug
  mit Display-Box.

## Offene Fragen
1. R-2206: Virtualisierung ändert Pfeiltasten-Navigation; Serverfilter braucht evtl. einen API-Parameter. Empfehlung:
   eigenes Vorhaben mit Kevins Entscheidung.
