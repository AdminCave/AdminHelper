# klein-nachlese-52

## Problem
- R-2669: Der Quelltext-Test in `context.rs` erlaubt `thread_local!` in `credman.rs` als ganze Datei; ein zweiter
  Zustand je Thread dort bliebe unbemerkt.
- R-2677: Neun Nits aus `kern-desktop-22` (Doku zur Portkarte, Reste der Datei-Aufteilung in Kommentaren,
  Sichtbarkeiten und Leerzeilen, ein falscher Grund im Parity-Test).

## Ziel & Nicht-Ziele
Test genauer, Kommentare und Doku richtig. Keine Verhaltensänderung: die festen Temp-Dateien älterer Versionen
werden nicht gelöscht.

## Betroffene Komponenten
desktop-rs, desktop-ui (ein Test), Doku DE+EN.

## Doku-Impact
`docs/{,en/}admin/frp-tunnel.html` und `docs/{,en/}developer/desktop.html`.

## Risiken & Rollback
Keine; je Task ein Commit.
