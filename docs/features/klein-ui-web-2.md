# Web: unuebersetzte Meldungen und Feldnamen (R-0720)

## Problem
- Die Web-Oberflaeche zeigt einige Texte fest auf Englisch: „Session expired“ und „Invalid response body“
  (`apps/web/src/lib/api/client.ts`), im frps-Status „Traffic In/Out“ und „Online/Offline“
  (`apps/web/src/modals/FrpStatusModal.svelte`).
- Eine 422-Antwort zeigt nur die `msg`-Texte; welches Feld gemeint ist, verwirft `errorDetail` mit `loc`.
- Ein Browser in einer dritten Sprache landet auf Deutsch; Referenzsprache ist Englisch.

## Ziel & Nicht-Ziele
Die genannten Texte laufen ueber die Woerterbuecher, 422 nennt das Feld, ohne gespeicherte Wahl gilt: deutscher
Browser → Deutsch, jeder andere → Englisch. Nicht-Ziel: deutsche `detail`-Texte des Servers und englische
Pydantic-Meldungen uebersetzen (braucht Fehlercodes, eigener Umfang), die Desktop-UI, eine bereits gespeicherte
Sprache aendern.

## Betroffene Dateien
`apps/web/src/lib/api/client.ts`, `lib/i18n/index.ts`, `lib/i18n/dictionaries.ts`,
`modals/FrpStatusModal.svelte` und ihre Tests. Kein API- oder Schema-Wechsel.

## Risiken & Rollback
Die Sprache wird beim ersten Besuch gespeichert; wer schon Deutsch gespeichert hat, behaelt es. Rollback: Revert.

## Doku-Impact
Keine Seite beschreibt die Spracherkennung; nur `changelog.d/klein-ui-web-2.md`.

## Offene Fragen
Keine (Kevin 2026-12-29: angenommen; andere Browsersprachen bekommen Englisch).
