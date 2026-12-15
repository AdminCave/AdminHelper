<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktopui-3 — Desktop-UI: Eingabe, Ladezustände, Fehlerbehandlung

Zug aus dem Projekt-Audit 2026-12-09 (UIL-01, -02, -05, -06, -08, -09, -10), Roadmap R-1972, R-1973, R-2060,
R-2061, R-2062, R-2063, R-2064. R-2058, R-2059 und R-2354 fahren in kern-desktopui-4 (Überlappung mit
feature/kern-desktop-11, bei R-2059 eine Frage an Kevin).

## Problem je Zeile
- **R-1972:** `validateConnection` (`lib/models/connection.ts`) liest `host:8080` mit `new URL` als Schema `host:`
  und lehnt die Web-URL ab; Rust (`validate_web_url`) stellt ohne `://` `https://` voran und nimmt sie an.
- **R-1973:** `pages/Dashboard.svelte` lädt den Monitoring-Stand nur in `onMount`; Problemzahl und Liste veralten.
- **R-2060:** `loadServers` (`lib/stores/infra.ts`) leert bei einem Fehler die Liste, die Seite Infrastruktur zeigt
  während des Ladens und nach einem Fehler „Keine Server“.
- **R-2061:** `loadCenter` (`lib/stores/notifications.ts`) schluckt Fehler; die Zentrale zeigt eine unvollständige
  oder leere Liste als vollständig.
- **R-2062:** `wheelOf` (`lib/rdp/input.ts`) macht aus jedem Wheel-Ereignis eine volle Raste (120); Touchpads und
  hochauflösende Räder scrollen im RDP um ein Vielfaches zu weit.
- **R-2063:** `translate` (`lib/i18n/index.ts`) fällt still auf den Schlüsselnamen zurück; ein benutzter, fehlender
  Schlüssel (`page.connections`) fällt keinem Test auf.
- **R-2064:** Keine globale Fehlerbehandlung: kein `svelte:boundary`, kein `unhandledrejection`; ein Fehler in
  `hydrate` (`lib/stores/session.ts`) landet nur in der Konsole.

## Ziel und Nicht-Ziele
Ziel: die sieben Befunde schließen, je mit Test, der den Fund zeigt. Nicht-Ziel: neue Lade-Muster für andere Seiten,
Typisierung aller i18n-Schlüssel (ein Test reicht), Änderungen an der Rust-Seite (sie klemmt die Wheel-Einheiten schon).

## Betroffene Komponenten
Nur `apps/desktop/ui` (desktop-ui): die genannten Dateien, ihre Tests, `lib/i18n/dictionaries.ts` für neue Texte.
Keine API, keine Migration, kein Tauri-Command.

## Trade-offs
- R-1972: Normalisierung wie in Rust (ohne `://` → `https://`), statt eigener Schema-Erkennung: eine Regel auf beiden
  Seiten.
- R-1973: eigener 30-s-Timer der Startseite (wie `activateMonitoring`, mit `document.hidden`), beendet in
  `onDestroy`; kein Umbau des Monitoring-Stores.
- R-2060/R-2061: alte Liste bei Fehler behalten, Fehlerzeile mit „Erneut versuchen“ (Muster `monitoringError`).
- R-2062: Betrag proportional senden, Reste aufsummieren (Zeilen- und Seitenmodus in Pixel umgerechnet).
- R-2063: Test sammelt literale `t('…')`/`$t('…')`/`tNow('…')`-Schlüssel unter `src/` und hält sie gegen die
  Tabelle beider Sprachen; dynamische Präfixe als Ausnahme-Liste.
- R-2064: `error`/`unhandledrejection` an `reportError`, `AppShell` in `<svelte:boundary>` mit Fehleransicht und
  „Neu laden“, `hydrate`-Fehler als eigener Zustand mit Meldung statt stillem Weiterlaufen.

## Risiken und Rollback
Jede Task ist ein eigener Commit und einzeln zurücknehmbar. R-2064 ändert den Start: ein Fehler beim Laden der
Einstellungen zeigt künftig eine Meldung mit „Neu laden“ statt des Login- oder Hauptbildschirms.

## Doku-Impact
`changelog.d/kern-desktopui-3.md` je Task; R-2064 dazu `docs/developer/desktop.html` DE+EN (Fehlerbehandlung).
