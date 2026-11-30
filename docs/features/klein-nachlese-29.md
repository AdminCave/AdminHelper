<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-nachlese-29 — Doku-Nachlese

Zwei Doku-Nits aus Reviews, keine Verhaltensaenderung.

## Problem
- **R-1884:** `docs/developer/cicd.html` (DE) und `docs/en/developer/cicd.html` nennen im oasdiff-Absatz "zehn" (ten) Monitoring-Ausnahmen. Die Liste in `scripts/dev/oasdiff-err-ignore.txt` hat zwoelf (9x R-1792, 1x R-1827, 2x R-1852); die Summe des Absatzes (13+4+12+22+1+10 = 62) passt so nicht zu den 64 Zeilen der Datei. Richtig: zwoelf / twelve.
- **R-1890:** ADR 0001 §3.3, Absatz "Intermediate-Anker", Punkt "Kosten": der Satz vermischt zwei Faelle. Ohne zweite Phase sperrt jede `rotate-intermediates` jedes Geraet aus, das nach dem Umschalten erneuert; mit ihr nur Geraete, die lange offline waren.

## Doku-Impact
Nur diese Seiten (cicd.html DE+EN, ADR 0001, deutsch). Kein CHANGELOG-Fragment noetig (reine Doku-Korrektur ohne Nutzerwirkung).

## Risiken
Keine; Zahlwort und ein Satz.
