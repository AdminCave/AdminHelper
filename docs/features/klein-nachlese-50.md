# Nachlese 50: Changelog, diagnostics_test, Reste und feste Strings der Desktop-UI

Roadmap R-2645, R-2664, R-2660, R-0719.

## Problem je Zeile
- R-2645: `changelog.d/kern-provision-3.md` beschreibt unter "Changed" eine Route, die noch in keinem Release ist.
- R-2664: `scripts/tests/diagnostics_test.sh` erkennt `environment: NAME` in Compose nur ohne Anfuehrungszeichen.
- R-2660: Reste aus `kern-desktopui-8`: CSS-Regel `.panel-actions` und `DiscardGuard.busy` ohne Nutzer, zwei
  Zoom-Zweige des Verlaufs ohne Test, der Workspace-Editor ist eine unbenannte Ausnahme vom Spec-Ziel, und nach einer
  ersetzten Passwort-Abfrage geht der Fokus auf `body`.
- R-0719: einige Texte und Datumsangaben der Desktop-UI folgen der eingestellten Sprache nicht.

## Ziel und Nicht-Ziele
Die vier Punkte beheben. Der Workspace-Editor bleibt wie er ist und wird als Ausnahme benannt. Die in R-0719
genannten SMART-Werte aus `SecSmart.svelte` gibt es nicht mehr.

## Doku-Impact
Nur das Changelog-Fragment und ein Satz in `docs/features/kern-desktopui-8.md`; kein dokumentiertes Verhalten.

## Risiken
`Modal.svelte` liegt unter jedem Dialog: die Fokus-Rueckgabe aendert sich nur, wenn das gemerkte Element nicht mehr
im Dokument ist.
