<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-nachlese-33 — Nachlese kern-web-6 und kern-server-22 (R-2509, R-2559)

## Problem
- **R-2559:** `client.ts` (Zeile 94) und `auth.ts` (Zeile 34) sagen „A request to an /auth/ path never calls
  tryRefresh“. `refreshesOn401` (`client.ts:164`) nimmt `/api/auth/password` aus: dessen 401 erneuert (R-2112).
- **R-2509 (kern-web-6):**
  - `modal.guard.secret` sagt „Schlüssel“ / „key“, gilt aber auch für den Registrierungs- und den Webhook-Token
    (`EnrollTokenModal`, `WebhookTokenModal`, `KeyRevealModal`).
  - `.data-table` macht unter 768 px die Tabelle selbst zu `display: block` (`global.css:349`); das löst die
    Tabellensemantik auf. Ein Wrapper mit `overflow-x: auto` scrollt, ohne die Tabelle anzufassen.
  - **Abgespalten:** die Desktop-UI soll die abgedunkelten Werte `--text-subtle` und `--warning` übernehmen. Das ist
    eine sichtbare Farbänderung der Desktop-UI (Kevins Bereich) und wird eine eigene Roadmap-Zeile mit Frage.

## Ziel & Nicht-Ziele
Beide Nits beheben, ohne Wirkung auf API oder Schema. Sichtbar ändert sich nur der Satz im Schließen-Dialog (neutraler
Wortlaut „Wert“ statt „Schlüssel“); die Tabellen sehen gleich aus und scrollen weiter in eigener Box. Nicht Teil:
die übrigen Zeilen von `klein-nachlese-33` (R-2074 Display, R-2190 IPC-Vertrag, R-2437 Nit-Texte verloren, R-2550
Paketskript, R-2555 Datenformat, R-2560/R-2565 warten auf `feature/ci-33`) wandern in `klein-nachlese-34`.

## Betroffene Komponenten & Dateien
`apps/web`: `src/lib/api/client.ts`, `src/lib/api/auth.ts` (Kommentare); `src/lib/i18n/dictionaries.ts` und die
drei Modal-Tests (Satz); `src/styles/global.css`, `src/styles/tokens.test.ts` und sechs Seiten/Modale mit
`<table class="data-table">` (Wrapper).

## Datenmodell / API / Migrationen
Keine.

## Externe Integrationen
Keine.

## Trade-offs & Alternativen
- Wortlaut: „Wert“ trifft Schlüssel und Token gleichermaßen; „Schlüssel bzw. Token“ ist genauer, aber lang. Empfehlung:
  „Wert“.
- Tabellen: ein Wrapper `div.table-scroll` je Tabelle (sieben Stellen) statt `display: block`. Die Alternative, alles
  in `LoadState` zu legen, trifft Seiten ohne Tabelle.

## Risiken & Rollback
Gering; Tabellenlayout wird in den Seitentests nicht geprüft, `tokens.test.ts` prüft die neue Regel. Je Task
zurücknehmbar.

## Doku-Impact
Keine (Kommentare, ein Dialogsatz, Layout-Markup); Changelog-Fragment `changelog.d/klein-nachlese-33.md`.

## Offene Fragen
Keine für diesen Zug; die Desktop-Farben stehen in der abgespaltenen Zeile.
