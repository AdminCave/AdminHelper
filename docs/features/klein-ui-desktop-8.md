# Desktop-UI: Aufraeumen, Zug 8

## Problem
- R-0734: `vite.config.ts` setzt die Optionen der Dev-WebSocket unter `server.hmr`; Vite 8 kennt dafuer `server.ws`
  und uebernimmt die alten Namen nur noch per Kompatibilitaetsweg.
- R-2203: Der Mockup-Baum `src/mockups/` wird nie ausgeliefert, laeuft aber in `svelte-check`, ESLint und vitest mit.
  Das Redesign ist umgesetzt; Kevin 2026-12-29: jetzt loeschen.

## Ziel und Nicht-Ziele
Beides ohne sichtbare Aenderung am Produkt. Kein Umbau an Produktkomponenten.

## Doku-Impact
DEVELOPMENT.md, die Monitoring-Entwicklerseite (DE+EN) und ADR 0004 verweisen auf das Mockup und werden nachgezogen.

## Risiken
Nutzt Produktcode etwas aus dem Mockup-Baum, faellt das in `svelte-check` und im Build auf. `server.ws` wirkt nur mit
`TAURI_DEV_HOST` (mobile Entwicklung) und ist zur Laufzeit hier nicht pruefbar.
