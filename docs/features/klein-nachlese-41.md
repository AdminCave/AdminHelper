# klein-nachlese-41 — Diagnosebericht: Bindestrich hinter dem Home-Pfad (Roadmap R-2626)

## Problem
Steht direkt hinter dem Home-Verzeichnis ein Bindestrich, dem kein Name folgt (`/home/al->x`, `/home/al- `), ersetzt
der Diagnosebericht den Pfad nicht durch `~`; der Benutzername bleibt im Bericht für öffentliche Issues stehen.

## Ziel & Nicht-Ziele
Der Pfad wird ersetzt, wenn hinter den Bindestrichen kein Namenszeichen folgt. `/home/al-2` bleibt, das ist ein
anderes Verzeichnis. Andere Schreibweisen eines Windows-Pfads sind nicht Teil dieses Zugs.

## Doku
keine (eine Kante des Anonymisierens).

## Risiken & Rollback
Ein Commit, einzeln zurücknehmbar.
