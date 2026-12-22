# kern-rdp-16 — Zwischenablage je RDP-Verbindung abschaltbar

Roadmap: R-2184 (Projekt-Audit 2026-12-09, DSR-13; Kevin 2026-12-09 angenommen, Kevin 2026-12-22: Server-Feld).

## Problem / Motivation
Die Zwischenablage einer RDP-Sitzung ist immer an: eingebettet (`rdp_embedded/session.rs`, `ClipboardType::Enable`),
mit FreeRDP (`+clipboard` fest in `connection/rdp.rs`) und mit mstsc (`redirectclipboard:i:1`). Ein Admin kann sie
für einen sensiblen Server nicht abschalten.

## Ziel & Nicht-Ziele
Ziel: Feld `clipboard` in `options.rdp` der Verbindung (Server-API, gespeichert wie `drives`/`printers` im
Options-JSON, keine Migration). Ungesetzt oder `true`: wie heute an; `false`: aus, in allen drei Wegen. Der Desktop
bietet es im Verbindungs-Editor an (drei Zustände wie Laufwerke/Drucker).
Nicht-Ziel: globale Einstellung im Desktop, Richtung (nur Server→Client), Dateien über die Zwischenablage.

## Betroffene Komponenten & Dateien
- server: `apps/server/app/modules/connections/schemas.py` (`RdpOptions.clipboard`), `router.py` (API-Key-Sperre).
- desktop: `src-tauri/src/models.rs`, `validation.rs`, `connection/rdp.rs`, `rdp_embedded/session.rs`.
- desktop-ui: `lib/api/types.ts`, `lib/bridge/types.ts`, `lib/models/connection.ts`, `components/ConnectionEditor.svelte`, `lib/i18n/dictionaries.ts`.
- Doku: `docs/developer/api-reference.html`, `docs/developer/desktop.html` (DE+EN), Changelog.

## Datenmodell / API / Migrationen
Additiv: `options.rdp.clipboard: bool | null`. Keine Migration (Options-JSON). OpenAPI wächst, kein Breaking.
API-Key-Sperre: wie bei `nla` ist nur eine Richtung gesperrt — ein API-Key darf die Zwischenablage abschalten, aber
nicht wieder einschalten (`false` → `true`/ungesetzt), weil das einen Datenkanal öffnet (Entscheidung der Session,
nach dem Muster von R-1140).

## Externe Integrationen
FreeRDP: `-clipboard` schaltet ab (Boolean-Schalter `+/-clipboard`). mstsc: `redirectclipboard:i:0`. IronRDP:
`ClipboardType::Disable` des gepinnten Forks (`ironrdp-client/src/config.rs`, setzt auch `redirect_clipboard` aus).

## Trade-offs & Alternativen
Server-Feld statt nur lokal (Kevin 2026-12-22): gilt für alle Desktops eines Teams. Drei Zustände statt bool im
Editor, damit „ungesetzt“ (an) erkennbar bleibt wie bei den übrigen RDP-Optionen.

## Risiken & Rollback
Ein alter Desktop ignoriert das Feld (Zwischenablage bleibt an); ein neuer Desktop mit altem Server bekommt das Feld
nie. Rollback: Revert, gespeicherte Werte bleiben im JSON und stören alte Clients nicht (`_Options` erlaubt keine
unbekannten Felder beim Schreiben; Lesen ist tolerant — in T1 geprüft).

## Doku-Impact
API-Referenz (Feldliste `rdp`, API-Key-Regel) und Entwickler-Doku Desktop (Kanäle, FreeRDP-/mstsc-Schalter), DE+EN;
Changelog.

## Offene Fragen
keine
